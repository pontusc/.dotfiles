"""Grow and prune the session the user is currently in."""

import os
import re
import shutil
import string
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import archive
import compose
import config
import layout
import persist
import repo
import ticket
import tmux
import ui
import worktree
from errors import WorkspaceError

_CACHE_DIRS = ("__pycache__", ".ruff_cache")
_SUBPLAN_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")


def _read_ticket(session: str, settings: config.Settings) -> ticket.Ticket | None:
    return ticket.from_session(
        session,
        tmux.session_option(session, "@ticket_key") or None,
        tmux.session_option(session, "@ticket_slug") or None,
        settings.ticket_pattern,
        settings.ticket_prefix,
        scratch=tmux.is_scratch(session),
        subplan=tmux.session_option(session, "@subplan") or None,
    )


def _session_ticket(session: str, settings: config.Settings) -> ticket.Ticket | None:
    """The session's ticket, asking for the slug a hand-made ticket session lacks."""
    if (
        not tmux.session_option(session, "@ticket_slug")
        and not tmux.is_scratch(session)
        and settings.ticket_pattern.fullmatch(session)
    ):
        slug = ui.prompt_line(f"Slug for {session} ❯ ").strip()
        if slug:
            tmux.set_session_option(session, "@ticket_slug", slug)
    return _read_ticket(session, settings)


def add_repo() -> None:
    session = tmux.current_session()
    if session is None:
        raise WorkspaceError("not inside a tmux session")
    workspace_config = config.load()
    work_root = workspace_config.settings.work_root
    discovered = repo.discover(work_root)
    present: set[str] = set()
    for window in tmux.session_windows(session):
        owner = repo.owner_of(window.path, work_root, discovered)
        if owner is not None:
            present.add(owner)
    available = compose.prioritized(
        [name for name in discovered if name not in present], workspace_config.repos
    )
    if not available:
        raise WorkspaceError("every discovered repo is already open in this session")
    choice = ui.pick(
        compose.repo_lines(available, workspace_config.repos), "Add repo ❯ "
    )
    if choice is None:
        return
    session_ticket = _session_ticket(session, workspace_config.settings)
    if session_ticket is None:
        raise WorkspaceError(f"session {session} has no branch to add a worktree on")
    root = worktree.ticket_dir(work_root, session_ticket.directory)
    specs, failures, warnings = compose.prepare_windows(
        [compose.row_name(choice)], workspace_config, session_ticket.branch, root
    )
    if failures:
        raise WorkspaceError("\n".join(failures))
    skipped = compose.ensure_windows(
        session, specs, root, ticket_config=not tmux.is_scratch(session)
    )
    persist.save_state()
    if skipped or warnings:
        ui.notice("\n".join(skipped + warnings))


def _subplan_letter(key: str, name: str) -> str:
    """The letter of the subplan's live session, or the first one the ticket has free."""
    taken = {
        info.subplan: info.ticket_slug
        for info in tmux.snapshot().sessions
        if info.ticket_key == key and info.subplan
    }
    for letter, slug in taken.items():
        if slug == name:
            return letter
    free = sorted(set(string.ascii_uppercase) - set(taken))
    if not free:
        raise WorkspaceError(f"{key} has no subplan letter left")
    return free[0]


def open_subplan(name: str, repos: list[str]) -> None:
    """Give a subplan its worktrees and its own session, from the ticket root."""
    ticket_root = Path.cwd()
    workspace_config = config.load()
    settings = workspace_config.settings
    key = ticket_root.name
    if (
        not layout.is_ticket_root(ticket_root)
        or not settings.ticket_pattern.fullmatch(key)
        or worktree.ticket_dir(settings.work_root, key).resolve() != ticket_root
    ):
        raise WorkspaceError("subplan: run from a ticket root")
    discovered = repo.discover(settings.work_root)
    branch = f"{key}/{name}"
    if (
        not _SUBPLAN_NAME.fullmatch(name)
        or name in discovered
        or any(
            worktree.branch_at(ticket_root / repo_name) == branch
            for repo_name in discovered
            if worktree.is_checkout(ticket_root / repo_name)
        )
    ):
        raise WorkspaceError(
            f"'{name}' cannot be a subplan name: lowercase letters, digits and"
            " hyphens, never a repo name or the ticket's own branch slug"
        )
    if (ticket_root / layout.ARCHIVES_DIR / name).exists():
        raise WorkspaceError(f"subplan {name} of {key} is already closed")
    unknown = sorted(set(repos) - set(discovered))
    if unknown:
        raise WorkspaceError(f"not a discovered repo: {', '.join(unknown)}")
    letter = _subplan_letter(key, name)
    session = ticket.Ticket(key=key, slug=name, subplan=letter).session_name(
        settings.ticket_prefix
    )
    if tmux.session_exists(session) and (
        tmux.session_option(session, "@ticket_key") != key
        or tmux.session_option(session, "@ticket_slug") != name
    ):
        raise WorkspaceError(f"session {session} is already open as something else")
    subplan_root = ticket_root / name
    layout.link_agent_config(subplan_root)
    specs, failures, warnings = compose.prepare_windows(
        repos, workspace_config, branch, subplan_root
    )
    if failures:
        raise WorkspaceError("\n".join(failures))
    skipped = compose.ensure_windows(session, specs, subplan_root, ticket_config=True)
    tmux.set_session_option(session, "@ticket_key", key)
    tmux.set_session_option(session, "@ticket_slug", name)
    tmux.set_session_option(session, "@subplan", letter)
    persist.save_state()
    print(f"{name}: session {session} open on {', '.join(spec.repo for spec in specs)}")
    for line in [*warnings, *skipped]:
        print(line)


class _Candidate(NamedTuple):
    label: str
    path: Path
    window_id: str


def _candidates(session: str) -> list[_Candidate]:
    """What the session may close: its tagged windows.

    Only @worktree-tagged windows are the tool's to close, a hand-made window
    that happens to sit in a repo is not.
    """
    return [
        _Candidate(window.name, window.path, window.window_id)
        for window in tmux.session_windows(session)
        if window.tagged
    ]


def _stray_checkouts(entries: list[Path], known: set[str]) -> list[str]:
    """Checkouts among the entries or at any depth below them that are not known."""
    found: list[str] = []
    for entry in entries:
        if worktree.is_checkout(entry):
            found.append(entry.name)
        elif entry.is_dir() and not entry.is_symlink():
            for current, directories, _ in os.walk(entry):
                path = Path(current)
                if worktree.is_checkout(path):
                    directories.clear()
                    if str(path) not in known:
                        found.append(str(path.relative_to(entry.parent)))
    return sorted(found)


def _loose(ticket_root: Path) -> list[Path]:
    """What a ticket root holds besides the tool's own link and caches."""
    return [
        entry
        for entry in ticket_root.iterdir()
        if entry.name not in (layout.AGENT_CONFIG_LINK, *_CACHE_DIRS)
    ]


def _delete_branch(repo_root: Path, branch: str) -> str:
    error = worktree.delete_branch(repo_root, branch)
    if error and ui.confirm(f"{error}\ndelete {branch} anyway?"):
        error = worktree.delete_branch(repo_root, branch, force=True)
    if error:
        return f"branch {branch} kept ({error})"
    return f"deleted branch {branch}"


def _remove_ticket_root(ticket_root: Path) -> str:
    """Delete the ticket root once nothing but the tool's link and loose files remain.

    A checkout is never deleted here, it may be a worktree whose window is
    already gone.
    """
    leftovers = _loose(ticket_root)
    names = ", ".join(sorted(entry.name for entry in leftovers))
    if _stray_checkouts(leftovers, set()):
        return f"{ticket_root.name}: kept, {names} still present"
    if leftovers and not ui.confirm(f"{ticket_root.name}: delete {names}?"):
        return f"{ticket_root.name}: kept {names}"
    shutil.rmtree(ticket_root)
    return f"{ticket_root.name}: ticket directory removed"


def _archive_subplan(session: str, subplan_root: Path) -> str:
    """Move a subplan whose worktrees are gone into the ticket root's archives.

    Its branches stay, the close of the ticket reports and deletes them.
    """
    name = subplan_root.name
    if not subplan_root.is_dir():
        return f"{name}: already closed"
    strays = _stray_checkouts([subplan_root], set())
    if strays:
        return f"{name}: kept, {', '.join(strays)} is a worktree without a window"
    target = subplan_root.parent / layout.ARCHIVES_DIR / name
    if target.exists():
        return f"{name}: kept, {target} is taken"
    _close_agent_windows(session)
    (subplan_root / layout.AGENT_CONFIG_LINK).unlink(missing_ok=True)
    target.parent.mkdir(exist_ok=True)
    shutil.move(subplan_root, target)
    return f"{name}: moved to {layout.ARCHIVES_DIR}/{name}, branches kept"


def _archived_worktrees(
    key: str, ticket_root: Path, work_root: Path, discovered: list[str]
) -> list[archive.Worktree]:
    """The branches of the ticket's closed subplans, as worktrees that are gone."""
    archives = ticket_root / layout.ARCHIVES_DIR
    if not archives.is_dir():
        return []
    found: list[archive.Worktree] = []
    for subplan in sorted(entry.name for entry in archives.iterdir()):
        branch = f"{key}/{subplan}"
        for name in discovered:
            head = worktree.branch_head(work_root / name, branch)
            if head is not None:
                found.append(
                    archive.Worktree(
                        repo=name,
                        repo_root=str(work_root / name),
                        path=str(ticket_root / subplan / name),
                        branch=branch,
                        head=head,
                    )
                )
    return found


def _archive_target(
    key: str | None, settings: config.Settings, ticket_root: Path
) -> tuple[str, Path] | None:
    """The ticket key and archive repo when this session's close is archived."""
    if settings.archive_root is None or key is None or not ticket_root.is_dir():
        return None
    if not (settings.archive_root / ".git").exists():
        raise WorkspaceError(
            f"archive_root {settings.archive_root} is not a git repo, create it or"
            " unset it in workspaces.toml"
        )
    return key, settings.archive_root


def _start_archive(
    session: str,
    key: str,
    archive_root: Path,
    ticket_root: Path,
    planned: list[archive.Worktree],
    windows: list[str],
    archived: list[archive.Worktree],
    blocked: bool,
) -> str | None:
    """Schedule the archive and close the windows, or say why not.

    None when the ticket root is empty, there is nothing to archive.
    """
    if blocked:
        return f"{key}: archive needs every worktree clean and known, nothing removed"
    planned_paths = {entry.path for entry in planned}
    leftovers = [
        entry for entry in _loose(ticket_root) if str(entry) not in planned_paths
    ]
    if not planned and not leftovers:
        return None
    checkouts = _stray_checkouts(leftovers, planned_paths)
    if checkouts:
        return f"{key}: {', '.join(checkouts)} is not a live worktree window, nothing removed"
    for name in _CACHE_DIRS:
        cache = ticket_root / name
        if cache.is_symlink():
            cache.unlink()
        elif cache.is_dir():
            shutil.rmtree(cache)
    moved = sorted(entry.name for entry in leftovers if entry.is_dir())
    if not leftovers and not any(
        worktree.has_work(Path(entry.repo_root), Path(entry.path), entry.branch)
        for entry in planned
    ):
        return _close_without_archive(session, key, ticket_root, planned, windows)
    _close_agent_windows(session)
    job = archive.queue(
        key, ticket_root, archive_root, tmux.current_client(), [*planned, *archived]
    )
    lines: list[str] = []
    for entry, window_id in zip(planned, windows, strict=True):
        error = worktree.remove(Path(entry.repo_root), Path(entry.path))
        if error:
            lines.append(f"{entry.repo}: {error}, worktree kept")
            continue
        tmux.kill_window(window_id)
    archive.schedule(job)
    if not any(
        entry.name != layout.AGENT_CONFIG_LINK for entry in ticket_root.iterdir()
    ):
        shutil.rmtree(ticket_root)
    if moved:
        lines.insert(0, f"{key}: moved {', '.join(moved)} into the archive notes")
    lines.insert(0, f"{key}: archiving {job.name} in the background")
    return "\n".join(lines)


def _close_agent_windows(session: str) -> list[str]:
    closed: list[str] = []
    for window in tmux.session_windows(session):
        if not window.tagged and window.name == layout.AGENT_WINDOW:
            tmux.kill_window(window.window_id)
            closed.append(f"{window.name}: agent window closed")
    return closed


def _close_without_archive(
    session: str,
    key: str,
    ticket_root: Path,
    planned: list[archive.Worktree],
    windows: list[str],
) -> str:
    lines = [f"{key}: nothing to archive"]
    for entry, window_id in zip(planned, windows, strict=True):
        error = worktree.remove(Path(entry.repo_root), Path(entry.path))
        if error:
            lines.append(f"{entry.repo}: {error}, kept")
            continue
        tmux.kill_window(window_id)
        result = "removed worktree"
        if entry.branch:
            result += f", {_delete_branch(Path(entry.repo_root), entry.branch)}"
        lines.append(f"{entry.repo}: {result}")
    _close_agent_windows(session)
    lines.append(_remove_ticket_root(ticket_root))
    return "\n".join(lines)


def _status_of(
    candidate: _Candidate, progress: ui.Progress
) -> tuple[Path, worktree.Status | None]:
    progress.update(candidate.label, "checking status")
    status = worktree.status(candidate.path)
    if status is None:
        progress.finish(candidate.label, "git status failed", ok=False)
    elif status.changes:
        progress.finish(candidate.label, "uncommitted changes", ok=False)
    elif status.ignored:
        progress.finish(candidate.label, "ignored files only", ok=True)
    else:
        progress.finish(candidate.label, "clean", ok=True)
    return candidate.path, status


def _statuses(
    candidates: list[_Candidate], repo_roots: set[Path]
) -> dict[Path, worktree.Status | None]:
    """Git status per worktree, gathered concurrently under a progress block."""
    checkouts = [
        candidate
        for candidate in candidates
        if candidate.path not in repo_roots and candidate.path.is_dir()
    ]
    if not checkouts:
        return {}
    names = [candidate.label for candidate in checkouts]
    with ui.Progress(names) as progress, ThreadPoolExecutor() as pool:
        return dict(
            pool.map(lambda candidate: _status_of(candidate, progress), checkouts)
        )


def cleanup_session() -> None:
    session = tmux.current_session()
    if session is None:
        raise WorkspaceError("not inside a tmux session")
    workspace_config = config.load()
    settings = workspace_config.settings
    work_root = settings.work_root
    discovered = repo.discover(work_root)
    repo_roots = {work_root / name for name in discovered}
    session_ticket = _read_ticket(session, settings)
    subplan = session_ticket is not None and session_ticket.subplan is not None
    agent_root = worktree.ticket_dir(
        work_root, session_ticket.directory if session_ticket else session
    )
    if not subplan and layout.subplans(agent_root):
        raise WorkspaceError(
            f"{session} still has open subplans, close each from its own session"
            f" first: {', '.join(layout.subplans(agent_root))}"
        )
    if session_ticket is not None:
        key = None if subplan else session_ticket.key
    else:
        # A hand-made ticket session carries its key in the name and no tags.
        untagged = not tmux.is_scratch(session) and settings.ticket_pattern.fullmatch(
            session
        )
        key = session if untagged else None
    archive_target = _archive_target(key, settings, agent_root)
    planned: list[archive.Worktree] = []
    planned_windows: list[str] = []
    removed: list[str] = []
    kept: list[str] = []
    candidates = _candidates(session)
    statuses = _statuses(candidates, repo_roots)
    for candidate in candidates:
        label, path, window_id = candidate
        if path in repo_roots:
            if not ui.confirm(f"{label}: close repo root window?"):
                kept.append(f"{label}: declined, kept")
                continue
            tmux.kill_window(window_id)
            removed.append(f"{label}: repo root window closed")
            continue
        if not path.is_dir():
            kept.append(f"{label}: {path} not found, kept")
            continue
        owner = repo.owner_of(path, work_root, discovered)
        if owner is None:
            kept.append(f"{label}: no discovered repo owns {path}, kept")
            continue
        status = statuses.get(path)
        if status is None:
            kept.append(f"{label}: git status failed, kept")
            continue
        if status.changes:
            kept.append(f"{label}: uncommitted changes, kept")
            continue
        branch = worktree.branch_at(path)
        if archive_target is not None:
            planned.append(
                archive.Worktree(
                    repo=owner,
                    repo_root=str(work_root / owner),
                    path=str(path),
                    branch=None if branch == "HEAD" else branch,
                    head=worktree.head_at(path),
                )
            )
            planned_windows.append(window_id)
            continue
        error = worktree.remove(work_root / owner, path)
        if error:
            kept.append(f"{label}: {error}, kept")
            continue
        tmux.kill_window(window_id)
        result = "removed worktree"
        if branch and branch != "HEAD" and not subplan:
            result += f", {_delete_branch(work_root / owner, branch)}"
        removed.append(f"{label}: {result}")
    outcome = None
    if archive_target is not None:
        archive_key, archive_root = archive_target
        blocked = len(planned) != sum(
            candidate.path not in repo_roots for candidate in candidates
        )
        outcome = _start_archive(
            session,
            archive_key,
            archive_root,
            agent_root,
            planned,
            planned_windows,
            _archived_worktrees(archive_key, agent_root, work_root, discovered),
            blocked,
        )
        if outcome is not None:
            removed.append(outcome)
    if outcome is None and not _candidates(session):
        if subplan:
            removed.append(_archive_subplan(session, agent_root))
        else:
            removed += _close_agent_windows(session)
            if agent_root.is_dir():
                removed.append(_remove_ticket_root(agent_root))
    persist.save_state()
    if removed or kept:
        ui.notice("\n".join(removed + kept))
