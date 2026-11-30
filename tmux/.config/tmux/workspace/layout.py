"""The window layouts the tool works in and the programs it starts there."""

import shlex
from collections.abc import Sequence
from pathlib import Path

import tmux
from errors import WorkspaceError

AGENT_WINDOW = "agent"
AGENT_CONFIG_DIR = Path.home() / ".config" / "claude-ticket"
AGENT_CONFIG_LINK = ".claude"


def link_agent_config(ticket_root: Path) -> None:
    """Expose the ticket agent config to claude through a .claude symlink."""
    link = ticket_root / AGENT_CONFIG_LINK
    if not link.exists() and not link.is_symlink():
        ticket_root.mkdir(parents=True, exist_ok=True)
        link.symlink_to(AGENT_CONFIG_DIR)


def is_ticket_root(path: Path) -> bool:
    link = path / AGENT_CONFIG_LINK
    return link.is_symlink() and link.resolve() == AGENT_CONFIG_DIR.resolve()


def subplans(ticket_root: Path) -> list[str]:
    """The subplan directories of a ticket root, each carries the agent config link."""
    if not ticket_root.is_dir():
        return []
    return sorted(
        entry.name
        for entry in ticket_root.iterdir()
        if entry.is_dir() and not entry.is_symlink() and is_ticket_root(entry)
    )


def agent_name(directory: Path) -> str:
    """The claude session name of a ticket root or of a subplan directory in one."""
    if is_ticket_root(directory.parent):
        return f"{directory.parent.name}-{directory.name}"
    return directory.name


def claude_command(
    session_name: str, *, ticket_plugin: bool = False, resume: bool = False
) -> list[str]:
    args = ["claude"]
    if resume:
        args.append("--continue")
    if ticket_plugin:
        args += ["--plugin-dir", str(AGENT_CONFIG_DIR / "plugin")]
    args += ["-n", session_name]
    return args


def arrange(window_id: str, cwd: Path, agent: Sequence[str]) -> None:
    """Three panes: nvim top-left, a terminal below it, the agent on the right."""
    tmux.split_window(window_id, cwd, horizontal=True, size="34%")
    tmux.select_pane(window_id, "left")
    tmux.split_window(window_id, cwd, horizontal=False, size="30%")
    tmux.select_pane(window_id, "up")
    tmux.send_keys(window_id, "nvim")
    tmux.select_pane(window_id, "right")
    tmux.send_keys(window_id, shlex.join(agent))
    tmux.select_pane(window_id, "left")
    tmux.select_pane(window_id, "up")


def arrange_side(window_id: str, cwd: Path, command: str) -> None:
    """Two panes: the command on the left, a terminal taking 40 percent on the right."""
    tmux.split_window(window_id, cwd, horizontal=True, size="40%")
    tmux.select_pane(window_id, "left")
    tmux.send_keys(window_id, command)


def start_agent(
    window_id: str, session: str, cwd: Path, *, ticket_plugin: bool
) -> None:
    """An agent beside a terminal, in the ticket directory or a subplan's."""
    arrange_side(
        window_id, cwd, shlex.join(claude_command(session, ticket_plugin=ticket_plugin))
    )


def arrange_current_window() -> None:
    """Apply the dev layout to the current window; it must hold a single pane."""
    window = tmux.current_window()
    if window.panes != 1:
        raise WorkspaceError("dev layout needs a single pane")
    arrange(
        window.window_id,
        window.cwd,
        claude_command(f"{window.session}-{window.cwd.name}"),
    )
