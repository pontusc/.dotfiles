"""Archive a closed ticket's knowledge from a queued job.

The popup moves the ticket notes and copies its transcripts into a job directory and
removes the worktrees, which frees the ticket key at once. A detached run of
this module digests the job, has an agent write the archive entry, commits
it, and only then deletes the branches and the job.
"""

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import layout
import persist
import tmux
import worktree
from errors import WorkspaceError

STATE_DIR = persist.STATE_DIR / "archive"
PROJECTS_DIR = Path.home() / ".claude" / "projects"
PROMPT_PATH = layout.AGENT_CONFIG_DIR / "archive.md"
ENTRIES_DIR = "tickets"
TAGS_FILE = "tags.md"
INDEX_FILE = "INDEX.md"
_AGENT_TIMEOUT_SECONDS = 1800
_DIGEST_BLOCK_CHARS = 2000
_FALLBACK_COMMITS = 50
_GH_TIMEOUT_SECONDS = 60
_PATCH_CHARS = 300_000
_LINEAR_MCP = {
    "mcpServers": {
        "linear": {"type": "http", "url": "https://mcp.linear.app/mcp/readonly"}
    }
}


@dataclass(frozen=True)
class Worktree:
    repo: str
    repo_root: str
    path: str
    branch: str | None
    head: str | None


@dataclass(frozen=True)
class Plan:
    key: str
    job: str
    archive_root: str
    client: str
    worktrees: list[Worktree]


def log_path(job: Path) -> Path:
    return STATE_DIR / f"{job.name}.log"


def _plan_path(job: Path) -> Path:
    return job / "plan.json"


def _notes_dir(job: Path) -> Path:
    return job / "ticket"


def _transcripts_dir(job: Path) -> Path:
    return job / "transcripts"


def queue(
    key: str,
    ticket_root: Path,
    archive_root: Path,
    client: str,
    worktrees: list[Worktree],
) -> Path:
    """Move the ticket notes and copy its transcripts into a new job, recording its plan.

    Must run after every claude session in the ticket root has exited.
    """
    job = STATE_DIR / f"{key}-{time.strftime('%Y%m%d-%H%M%S')}"
    job.mkdir(parents=True)
    plan = Plan(
        key=key,
        job=str(job),
        archive_root=str(archive_root),
        client=client,
        worktrees=worktrees,
    )
    _plan_path(job).write_text(json.dumps(asdict(plan)))
    _move_notes(ticket_root, _notes_dir(job))
    _transcripts_dir(job).mkdir()
    for project in _project_dirs(ticket_root):
        shutil.copytree(project, _transcripts_dir(job) / project.name, symlinks=True)
    return job


def _move_notes(source: Path, target: Path) -> None:
    """Move everything but checkouts, a subplan directory keeps its own in place."""
    target.mkdir()
    subplans = layout.subplans(source)
    for entry in source.iterdir():
        if entry.name == layout.AGENT_CONFIG_LINK or worktree.is_checkout(entry):
            continue
        if entry.name in subplans:
            _move_notes(entry, target / entry.name)
        else:
            shutil.move(entry, target / entry.name)


def schedule(job: Path) -> None:
    """Hand the job to a detached run that outlives the popup."""
    env = {name: value for name, value in os.environ.items() if name != "TMUX_PANE"}
    with log_path(job).open("w") as log:
        subprocess.Popen(
            [sys.argv[0], "archive", str(_plan_path(job))],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            cwd=job,
            env=env,
        )


def _load(path: Path) -> Plan:
    raw = json.loads(path.read_text())
    raw["worktrees"] = [Worktree(**entry) for entry in raw["worktrees"]]
    return Plan(**raw)


def _log(message: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {message}", flush=True)


def _project_dirs(ticket_root: Path) -> list[Path]:
    encoded = re.sub(r"[^A-Za-z0-9]", "-", str(ticket_root))
    if not PROJECTS_DIR.is_dir():
        return []
    return sorted(
        entry
        for entry in PROJECTS_DIR.iterdir()
        if entry.name == encoded or entry.name.startswith(f"{encoded}-")
    )


def _tool_label(block: dict[str, object]) -> str:
    name = block.get("name", "")
    raw = block.get("input")
    detail = ""
    if isinstance(raw, dict):
        for field in ("description", "file_path", "skill", "command"):
            value = raw.get(field)
            if isinstance(value, str) and value:
                detail = value.splitlines()[0][:120]
                break
    return f"[tool {name}] {detail}".rstrip()


def _digest_line(record: dict[str, object]) -> list[str]:
    if record.get("isSidechain"):
        return []
    kind = record.get("type")
    if kind not in ("user", "assistant"):
        return []
    message = record.get("message")
    if not isinstance(message, dict):
        return []
    content = message.get("content")
    lines: list[str] = []
    if isinstance(content, str):
        if not content.startswith("<"):
            lines.append(f"## {kind}\n\n{content[:_DIGEST_BLOCK_CHARS]}")
        return lines
    if not isinstance(content, list):
        return []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            text = str(block.get("text", ""))
            if text and not text.startswith("<"):
                lines.append(f"## {kind}\n\n{text[:_DIGEST_BLOCK_CHARS]}")
        elif block.get("type") == "tool_use":
            lines.append(_tool_label(block))
    return lines


def _digest_transcripts(job: Path, inputs: Path) -> int:
    target = inputs / "transcripts"
    target.mkdir(parents=True, exist_ok=True)
    count = 0
    for project in sorted(_transcripts_dir(job).iterdir()):
        for transcript in sorted(
            project.glob("*.jsonl"), key=lambda p: p.stat().st_mtime
        ):
            lines: list[str] = []
            for raw in transcript.read_text(errors="replace").splitlines():
                try:
                    record = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(record, dict):
                    lines.extend(_digest_line(record))
            if not lines:
                continue
            count += 1
            active = time.strftime(
                "%Y-%m-%d", time.localtime(transcript.stat().st_mtime)
            )
            (target / f"{count:02d}-{project.name}.md").write_text(
                f"# Session {transcript.stem} ({project.name}, last active {active})\n\n"
                + "\n\n".join(lines)
                + "\n"
            )
    return count


def _git(cwd: str, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", cwd, *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise WorkspaceError(f"git {args[0]} in {cwd}: {result.stderr.strip()}")
    return result.stdout


def _fork_point(entry: Worktree, head: str) -> str | None:
    base = worktree.base_ref(Path(entry.repo_root))
    if base == "HEAD":
        return None
    try:
        fork = _git(entry.repo_root, "merge-base", head, base).strip()
        if fork != head:
            return fork or None
        # The branch is merged into base, so its commits sit on both sides of
        # the merge base. The oldest reflog entry is where it was created.
        if entry.branch is None:
            return None
        reflog = _git(entry.repo_root, "reflog", "show", "--format=%H", entry.branch)
        return reflog.split()[-1] if reflog.split() else None
    except WorkspaceError:
        return None


def _pull_requests(entry: Worktree, key: str) -> str:
    """Pull requests from the current branch and any mentioning the key, as JSON."""
    found: dict[str, dict[str, object]] = {}
    filters = [["--search", f"{key} in:title,body"]]
    if entry.branch:
        filters.append(["--head", entry.branch])
    for selector in filters:
        try:
            result = subprocess.run(
                [
                    "gh",
                    "pr",
                    "list",
                    "--state",
                    "all",
                    "--json",
                    "url,state,title,mergedAt",
                    *selector,
                ],
                cwd=entry.repo_root,
                capture_output=True,
                text=True,
                check=False,
                timeout=_GH_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            return f"gh timed out after {_GH_TIMEOUT_SECONDS}s"
        if result.returncode != 0:
            return f"gh failed: {result.stderr.strip()}"
        for pull in json.loads(result.stdout or "[]"):
            found[str(pull["url"])] = pull
    return json.dumps(list(found.values()), indent=1)


def _git_report(entry: Worktree, key: str) -> tuple[str, str]:
    """The commit log with pull requests, and the patch, both since the branch forked."""
    header = f"# {entry.repo} on {entry.branch or 'detached HEAD'}\n\nWorktree: {entry.path}\n\n"
    pulls = f"## Pull requests\n\n{_pull_requests(entry, key)}\n\n"
    if entry.head is None:
        return (
            f"{header}{pulls}## Commits\n\nnone, HEAD is unborn\n",
            f"{header}## Patch\n\nnone\n",
        )
    fork = _fork_point(entry, entry.head)
    scope = (
        [f"{fork}..{entry.head}"]
        if fork
        else ["-n", str(_FALLBACK_COMMITS), entry.head]
    )
    log_format = "--format=%n%h %ad %an%n%s%n%n%b"
    log = _git(
        entry.repo_root,
        "log",
        "--no-merges",
        "--stat",
        "--date=short",
        log_format,
        *scope,
    )
    patch = _git(
        entry.repo_root, "log", "--no-merges", "-p", "--date=short", log_format, *scope
    )
    if len(patch) > _PATCH_CHARS:
        patch = patch[:_PATCH_CHARS] + "\n\n[patch truncated]\n"
    since = f"since the fork at {fork[:10]}" if fork else f"last {_FALLBACK_COMMITS}"
    report = f"{header}{pulls}## Commits, {since}\n\n{log}"
    return report, f"{header}## Patch, {since}\n\n{patch}"


def _prepare_inputs(plan: Plan, inputs: Path) -> None:
    if inputs.exists():
        shutil.rmtree(inputs)
    git_dir = inputs / "git"
    git_dir.mkdir(parents=True)
    for index, entry in enumerate(plan.worktrees, start=1):
        report, patch = _git_report(entry, plan.key)
        (git_dir / f"{index:02d}-{entry.repo}.md").write_text(report)
        (git_dir / f"{index:02d}-{entry.repo}.patch").write_text(patch)
    (inputs / "mcp.json").write_text(json.dumps(_LINEAR_MCP))
    _log(f"git reports for {len(plan.worktrees)} worktrees")
    count = _digest_transcripts(Path(plan.job), inputs)
    _log(f"digested {count} transcripts")
    _write_index(inputs, _notes_dir(Path(plan.job)))


def _write_index(inputs: Path, notes: Path) -> None:
    files = sorted(
        path
        for root in (notes, inputs)
        for path in root.rglob("*")
        if path.is_file() and path != inputs / "mcp.json"
    )
    (inputs / INDEX_FILE).write_text("".join(f"{path}\n" for path in files))


def _run_agent(plan: Plan, inputs: Path) -> Path:
    notes = str(_notes_dir(Path(plan.job)))
    prompt = (
        PROMPT_PATH.read_text()
        .replace("{key}", plan.key)
        .replace("{archive_root}", plan.archive_root)
        .replace("{inputs}", str(inputs))
        .replace("{ticket_root}", notes)
    )
    # Read rules also govern Grep and Glob. Scoping them keeps an injected
    # instruction in a transcript or comment from copying anything else in.
    command = [
        "claude",
        "-p",
        "--model",
        "opus",
        "--tools",
        "Read,Grep,Glob,Edit,Write",
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--mcp-config",
        str(inputs / "mcp.json"),
        "--permission-mode",
        "dontAsk",
        "--allowedTools",
        "Glob",
        "Grep",
        f"Read(/{inputs}/**)",
        f"Read(/{notes}/**)",
        f"Read(/{plan.archive_root}/**)",
        f"Edit(/{plan.archive_root}/{ENTRIES_DIR}/**)",
        f"Edit(/{plan.archive_root}/{TAGS_FILE})",
        "mcp__linear__get_issue",
        "mcp__linear__list_comments",
        "--add-dir",
        plan.archive_root,
        notes,
    ]
    _log("agent started")
    try:
        result = subprocess.run(
            command,
            cwd=inputs,
            input=prompt,
            capture_output=True,
            text=True,
            check=False,
            timeout=_AGENT_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as error:
        print(error.stdout or "", flush=True)
        raise WorkspaceError(
            f"agent timed out after {_AGENT_TIMEOUT_SECONDS}s"
        ) from error
    print(result.stdout, flush=True)
    if result.returncode != 0:
        raise WorkspaceError(
            f"agent exited {result.returncode}: {result.stderr.strip()}"
        )
    entry = Path(plan.archive_root) / ENTRIES_DIR / f"{plan.key}.md"
    if not entry.is_file():
        raise WorkspaceError(f"agent finished without writing {entry}")
    _log(f"entry written: {entry}")
    return entry


def _commit(plan: Plan, entry: Path) -> None:
    """Commit the entry and tags, or fail so nothing is cleaned.

    An unchanged entry means the agent wrote nothing for this close, and the
    ticket files may hold what it missed.
    """
    root = Path(plan.archive_root)
    paths = [str(entry.relative_to(root))]
    if (root / TAGS_FILE).exists():
        paths.append(TAGS_FILE)
    with (STATE_DIR / "commit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _git(plan.archive_root, "add", "--", *paths)
        if not _git(plan.archive_root, "status", "--porcelain", "--", *paths).strip():
            raise WorkspaceError(f"{entry} is unchanged, nothing archived")
        _git(
            plan.archive_root, "commit", "-q", "-m", f"Archive {plan.key}", "--", *paths
        )
    _log("archive committed")


def _clean(plan: Plan) -> list[str]:
    outcomes: list[str] = []
    for entry in plan.worktrees:
        if entry.branch is None:
            continue
        error = worktree.delete_branch(Path(entry.repo_root), entry.branch)
        outcomes.append(
            f"{entry.repo}: branch {entry.branch} kept ({error})"
            if error
            else f"{entry.repo}: deleted branch {entry.branch}"
        )
    shutil.rmtree(plan.job)
    outcomes.append(f"{Path(plan.job).name}: job removed")
    return outcomes


def run(path: Path) -> None:
    plan = _load(path)
    # Runs of one key extend one entry and a rerun shares its job, so they never overlap.
    with (STATE_DIR / f"{plan.key}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.is_file():
            _run(plan)


def _run(plan: Plan) -> None:
    inputs = Path(plan.job) / "inputs"
    cleaning = False
    try:
        _prepare_inputs(plan, inputs)
        entry = _run_agent(plan, inputs)
        _commit(plan, entry)
        cleaning = True
        outcomes = _clean(plan)
        for line in outcomes:
            _log(line)
        kept = sum("kept" in line for line in outcomes)
        state = f"archived, {kept} kept, see log" if kept else "archived"
        tmux.message(plan.client, f"{plan.key} {state}")
    except Exception as error:
        _log(f"failed: {error!r}")
        state = (
            "cleanup failed after archiving"
            if cleaning
            else f"archive failed, job {plan.job} kept"
        )
        tmux.message(plan.client, f"{plan.key} {state}, see log")
        raise SystemExit(1) from error
    finally:
        shutil.rmtree(inputs, ignore_errors=True)
