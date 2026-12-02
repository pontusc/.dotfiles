"""The ticket a workspace can be materialized under."""

import re
from dataclasses import dataclass

from errors import WorkspaceError


@dataclass(frozen=True)
class Ticket:
    key: str | None
    slug: str
    subplan: str | None = None

    @property
    def branch(self) -> str:
        return self.slug if self.key is None else f"{self.key}/{self.slug}"

    @property
    def directory(self) -> str:
        """Where the session's agent and worktrees live, below the tickets directory."""
        if self.key is None:
            return self.slug
        return self.branch if self.subplan else self.key

    def session_name(self, prefix: str | None) -> str:
        if self.key is None:
            return self.slug
        short = self.key.removeprefix(f"{prefix}-") if prefix else self.key
        return f"{short}-{self.subplan}" if self.subplan else short


def parse_key(raw: str, pattern: re.Pattern[str], prefix: str | None) -> str:
    """Expand a bare ticket number and check the result against the pattern."""
    if raw.isdigit():
        if prefix is None:
            raise WorkspaceError(
                f"'{raw}' is a bare ticket number but no ticket_prefix is configured"
            )
        key = f"{prefix}-{raw}"
    else:
        key = raw
    if not pattern.fullmatch(key):
        raise WorkspaceError(f"'{key}' does not match ticket pattern {pattern.pattern}")
    return key


def _renamed(name: str, expected: str) -> WorkspaceError:
    return WorkspaceError(
        f"session '{name}' does not carry the name of its ticket, rename it to"
        f" '{expected}'"
    )


def from_session(
    name: str,
    key: str | None,
    slug: str | None,
    pattern: re.Pattern[str],
    prefix: str | None,
    *,
    scratch: bool,
    subplan: str | None,
) -> Ticket | None:
    """Read the ticket a live session stands for, given its resolved tags."""
    if key:
        if not slug:
            raise WorkspaceError("ticket session needs a slug")
        found = Ticket(key=key, slug=slug, subplan=subplan)
        if name != found.session_name(prefix):
            raise _renamed(name, found.session_name(prefix))
        return found
    if not slug:
        return None
    # Sessions materialized before @ticket_key existed carry the key in the name.
    if not scratch and pattern.fullmatch(name):
        return Ticket(key=name, slug=slug)
    if name != slug:
        raise _renamed(name, slug)
    return Ticket(key=None, slug=slug)
