"""Grow and prune the session the user is currently in."""

import os
import re
import shutil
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


def _session_ticket(
    session: str, pattern: re.Pattern[str], *, scratch: bool
) -> ticket.Ticket | None:
    key = tmux.session_option(session, "@ticket_key")
    slug = tmux.session_option(session, "@ticket_slug")
    if not slug and not scratch and pattern.fullmatch(session):
        slug = ui.prompt_line(f"Slug for {session} ❯ ").strip()
        if slug:
            tmux.set_session_option(session, "@ticket_slug", slug)
    return ticket.from_session(
        session, key or None, slug or None, pattern, scratch=scratch
    )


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
    scratch = tmux.is_scratch(session)
    session_ticket = _session_ticket(
        session, workspace_config.settings.ticket_pattern, scratch=scratch
    )
    if session_ticket is None:
        raise WorkspaceError(f"session {session} has no branch to add a worktree on")
    specs, failures, warnings = compose.prepare_windows(
        [compose.row_name(choice)], workspace_config, session_ticket, session
    )
    if failures:
        raise WorkspaceError("\n".join(failures))
    skipped = compose.ensure_windows(
        session,
        specs,
        worktree.ticket_dir(work_root, session),
        ticket_config=not scratch,
    )
    persist.save_state()
    if skipped or warnings:
        ui.notice("\n".join(skipped + warnings))


def open_subplan(name: str, repos: list[str]) -> None:
    """Give a subplan its worktrees and its agent window, from the ticket root."""
    ticket_root = Path.cwd()
    workspace_config = config.load()
    settings = workspace_config.settings
    session = ticket_root.name
    if (
        not layout.is_ticket_root(ticket_root)
        or worktree.ticket_dir(settings.work_root, session).resolve() != ticket_root
    ):
        raise WorkspaceError("subplan: run from a ticket root")
    if not tmux.session_exists(session):
        raise WorkspaceError(f"no tmux session {session}")
    key = tmux.session_option(session, "@ticket_key") or session
    if not settings.ticket_pattern.fullmatch(key):
        raise WorkspaceError(f"session {session} is not a ticket session")
    discovered = repo.discover(settings.work_root)
    reserved = {layout.AGENT_WINDOW, tmux.session_option(session, "@ticket_slug")}
    if not _SUBPLAN_NAME.fullmatch(name) or name in discovered or name in reserved:
        raise WorkspaceError(
            f"'{name}' cannot be a subplan name: lowercase letters, digits and"
            f" hyphens, never a repo name, '{layout.AGENT_WINDOW}' or the ticket's"
            " own branch slug"
        )
    unknown = sorted(set(repos) - set(discovered))
    if unknown:
        raise WorkspaceError(f"not a discovered repo: {', '.join(unknown)}")
    subplan_root = ticket_root / name
    agents = _agent_windows(session, ticket_root)
    if not agents:
        raise WorkspaceError(
            f"session {session} has no agent window to place {name} after"
        )
    # Linked before any worktree exists: the link is what makes cleanup see a
    # subplan's worktrees, so a half-made subplan must already carry it.
    layout.link_agent_config(subplan_root)
    specs, failures, warnings = compose.prepare_windows(
        repos,
        workspace_config,
        ticket.Ticket(key=key, slug=name),
        session,
        subplan=name,
    )
    if failures:
        raise WorkspaceError("\n".join(failures))
    if all(window.name != name for window in agents):
        layout.start_agent(
            tmux.insert_window(agents[-1].window_id, name, subplan_root),
            layout.agent_name(subplan_root),
            subplan_root,
            ticket_plugin=True,
        )
    print(f"{name}: agent window open on {', '.join(spec.repo for spec in specs)}")
    for warning in warnings:
        print(warning)


def _agent_windows(session: str, ticket_root: Path) -> list[tmux.SessionWindow]:
    """The agent window and the subplan agent windows, in window order."""
    names = {layout.AGENT_WINDOW, *layout.subplans(ticket_root)}
    return [
        window
        for window in tmux.session_windows(session)
        if not window.tagged and window.name in names
    ]


class _Candidate(NamedTuple):
    label: str
    path: Path
    window_id: str | None


def _candidates(session: str, ticket_root: Path) -> list[_Candidate]:
    """What the session may close: its tagged windows, then the subplan worktrees.

    Only @worktree-tagged windows are the tool's to close, a hand-made window
    that happens to sit in a repo is not. A subplan worktree has no window.
    """
    found = [
        _Candidate(window.name, window.path, window.window_id)
        for window in tmux.session_windows(session)
        if window.tagged
    ]
    for name in layout.subplans(ticket_root):
        found += [
            _Candidate(f"{name}/{entry.name}", entry, None)
            for entry in sorted((ticket_root / name).iterdir())
            if not entry.is_symlink() and worktree.is_checkout(entry)
        ]
    return found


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


def _prune_subplans(ticket_root: Path, names: list[str]) -> None:
    """Drop the subplan directories that hold nothing but the agent config link."""
    for name in names:
        subplan_root = ticket_root / name
        link = subplan_root / layout.AGENT_CONFIG_LINK
        if all(entry == link for entry in subplan_root.iterdir()):
            link.unlink(missing_ok=True)
            subplan_root.rmdir()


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
    leftovers = [
        entry
        for entry in ticket_root.iterdir()
        if entry.name not in (layout.AGENT_CONFIG_LINK, *_CACHE_DIRS)
    ]
    names = ", ".join(sorted(entry.name for entry in leftovers))
    if _stray_checkouts(leftovers, set()):
        return f"{ticket_root.name}: kept, {names} still present"
    if leftovers and not ui.confirm(f"{ticket_root.name}: delete {names}?"):
        return f"{ticket_root.name}: kept {names}"
    shutil.rmtree(ticket_root)
    return f"{ticket_root.name}: ticket directory removed"


def _archive_target(session: str, settings: config.Settings) -> tuple[str, Path] | None:
    """The ticket key and archive repo when this session's close is archived."""
    if settings.archive_root is None or tmux.is_scratch(session):
        return None
    key = tmux.session_option(session, "@ticket_key") or session
    if not settings.ticket_pattern.fullmatch(key):
        return None
    if not worktree.ticket_dir(settings.work_root, session).is_dir():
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
    work_root: Path,
    planned: list[archive.Worktree],
    windows: list[str | None],
    blocked: bool,
) -> str | None:
    """Schedule the archive and close the windows, or say why not.

    None when the ticket root is empty, there is nothing to archive.
    """
    if blocked:
        return f"{key}: archive needs every worktree clean and known, nothing removed"
    ticket_root = worktree.ticket_dir(work_root, session)
    planned_paths = {entry.path for entry in planned}
    leftovers = [
        entry
        for entry in ticket_root.iterdir()
        if entry.name not in (layout.AGENT_CONFIG_LINK, *_CACHE_DIRS)
        and str(entry) not in planned_paths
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
    subplans = layout.subplans(ticket_root)
    _close_agent_windows(session, ticket_root)
    job = archive.queue(key, ticket_root, archive_root, tmux.current_client(), planned)
    lines: list[str] = []
    for entry, window_id in zip(planned, windows, strict=True):
        error = worktree.remove(Path(entry.repo_root), Path(entry.path))
        if error:
            lines.append(f"{entry.repo}: {error}, worktree kept")
            continue
        if window_id is not None:
            tmux.kill_window(window_id)
    archive.schedule(job)
    _prune_subplans(ticket_root, subplans)
    if not any(
        entry.name != layout.AGENT_CONFIG_LINK for entry in ticket_root.iterdir()
    ):
        shutil.rmtree(ticket_root)
    if moved:
        lines.insert(0, f"{key}: moved {', '.join(moved)} into the archive notes")
    lines.insert(0, f"{key}: archiving {job.name} in the background")
    return "\n".join(lines)


def _close_agent_windows(session: str, ticket_root: Path) -> list[str]:
    closed: list[str] = []
    for agent in _agent_windows(session, ticket_root):
        tmux.kill_window(agent.window_id)
        closed.append(f"{agent.name}: agent window closed")
    return closed


def _close_without_archive(
    session: str,
    key: str,
    ticket_root: Path,
    planned: list[archive.Worktree],
    windows: list[str | None],
) -> str:
    lines = [f"{key}: nothing to archive"]
    for entry, window_id in zip(planned, windows, strict=True):
        error = worktree.remove(Path(entry.repo_root), Path(entry.path))
        if error:
            lines.append(f"{entry.repo}: {error}, kept")
            continue
        if window_id is not None:
            tmux.kill_window(window_id)
        result = "removed worktree"
        if entry.branch:
            result += f", {_delete_branch(Path(entry.repo_root), entry.branch)}"
        lines.append(f"{entry.repo}: {result}")
    _close_agent_windows(session, ticket_root)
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
    work_root = workspace_config.settings.work_root
    discovered = repo.discover(work_root)
    repo_roots = {work_root / name for name in discovered}
    archive_target = _archive_target(session, workspace_config.settings)
    planned: list[archive.Worktree] = []
    planned_windows: list[str | None] = []
    removed: list[str] = []
    kept: list[str] = []
    ticket_root = worktree.ticket_dir(work_root, session)
    candidates = _candidates(session, ticket_root)
    statuses = _statuses(candidates, repo_roots)
    for candidate in candidates:
        label, path, window_id = candidate
        if path in repo_roots:
            if not ui.confirm(f"{label}: close repo root window?"):
                kept.append(f"{label}: declined, kept")
                continue
            if window_id is not None:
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
        if window_id is not None:
            tmux.kill_window(window_id)
        result = "removed worktree"
        if branch and branch != "HEAD":
            result += f", {_delete_branch(work_root / owner, branch)}"
        removed.append(f"{label}: {result}")
    outcome = None
    if archive_target is not None:
        blocked = len(planned) != sum(
            candidate.path not in repo_roots for candidate in candidates
        )
        outcome = _start_archive(
            session,
            *archive_target,
            work_root,
            planned,
            planned_windows,
            blocked,
        )
        if outcome is not None:
            removed.append(outcome)
    if outcome is None and not _candidates(session, ticket_root):
        removed += _close_agent_windows(session, ticket_root)
        if ticket_root.is_dir():
            removed.append(_remove_ticket_root(ticket_root))
    persist.save_state()
    if removed or kept:
        ui.notice("\n".join(removed + kept))
