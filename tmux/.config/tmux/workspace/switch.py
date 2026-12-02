"""Pick another session by number or fuzzy name."""

from collections.abc import Sequence
from typing import NamedTuple

import persist
import tmux
import ui

_SLOT_OPTION = "@slot"
_MAX_BOUND_DIGIT = 9
# Key order is precedence: a session with both flags shows "ask".
_FLAG_MARKERS = {"ask": "?", "done": "✓"}
_LABEL_WIDTH = 20
_MAIN_DIGIT = 1


class Group(NamedTuple):
    """The sessions of one ticket, or a single session that has no ticket."""

    main: tmux.SessionInfo | None
    subplans: list[tmux.SessionInfo]

    @property
    def owner(self) -> tmux.SessionInfo:
        """The session that carries the group's slot."""
        if self.main is not None:
            return self.main
        return min(self.subplans, key=lambda info: info.created)

    @property
    def members(self) -> list[tmux.SessionInfo]:
        return [*([self.main] if self.main is not None else []), *self.subplans]


class Row(NamedTuple):
    digit: int
    name: str
    current: bool
    claude_flag: str
    label: str


def group_sessions(sessions: Sequence[tmux.SessionInfo]) -> list[Group]:
    """One group per ticket key, its subplans in letter order, and one per other session."""
    tickets: dict[str, list[tmux.SessionInfo]] = {}
    groups: list[Group] = []
    for info in sessions:
        if info.ticket_key:
            tickets.setdefault(info.ticket_key, []).append(info)
        else:
            groups.append(Group(main=info, subplans=[]))
    for members in tickets.values():
        mains = [info for info in members if not info.subplan]
        groups.append(
            Group(
                main=mains[0] if mains else None,
                subplans=sorted(
                    (info for info in members if info.subplan),
                    key=lambda info: info.subplan,
                ),
            )
        )
        groups += [Group(main=extra, subplans=[]) for extra in mains[1:]]
    return groups


def assign_slots(groups: Sequence[Group]) -> dict[str, int]:
    """A slot per group by its owner's name: the one a member already holds, else the
    lowest free one, oldest owner first.
    """
    slots: dict[str, int] = {}
    unslotted: list[Group] = []
    for group in groups:
        held = [info.slot for info in group.members if info.slot is not None]
        if held and held[0] not in slots.values():
            slots[group.owner.name] = held[0]
        else:
            unslotted.append(group)
    candidate = 1
    for group in sorted(unslotted, key=lambda group: group.owner.created):
        while candidate in slots.values():
            candidate += 1
        slots[group.owner.name] = candidate
    return slots


def _slot_updates(
    groups: Sequence[Group], slots: dict[str, int]
) -> list[tmux.SessionOptionUpdate]:
    updates: list[tmux.SessionOptionUpdate] = []
    for group in groups:
        for info in group.members:
            wanted = slots[info.name] if info is group.owner else None
            if info.slot != wanted:
                updates.append(
                    tmux.SessionOptionUpdate(
                        info.name, _SLOT_OPTION, None if wanted is None else str(wanted)
                    )
                )
    return updates


def _claude_flag(windows: Sequence[tmux.SessionWindow]) -> str:
    flags = {window.claude_flag for window in windows}
    return next((flag for flag in _FLAG_MARKERS if flag in flags), "")


def _digit_binds(rows: Sequence[Row]) -> list[str]:
    # pos() addresses the input list by position, not the digit, so the gaps
    # between digits have to be mapped away here.
    positions = {row.digit: position for position, row in enumerate(rows, start=1)}
    binds: list[str] = []
    for digit in range(1, _MAX_BOUND_DIGIT + 1):
        position = positions.get(digit)
        if position is None:
            continue
        binds.append(
            f'{digit}:transform:[ -z "$FZF_QUERY" ] && echo "pos({position})+accept"'
            f' || echo "put({digit})"'
        )
    return binds


def _slug_label(info: tmux.SessionInfo) -> str:
    slug = info.ticket_slug
    if not slug or slug == info.name:
        return ""
    if len(slug) > _LABEL_WIDTH:
        return f"{slug[: _LABEL_WIDTH - 1]}…"
    return slug


def _group_label(group: Group) -> str:
    if not group.subplans:
        return _slug_label(group.owner)
    return f"+{len(group.subplans)} {_slug_label(group.owner)}".rstrip()


def _pick(rows: Sequence[Row], prompt: str) -> str | None:
    name_width = max(len(row.name) for row in rows)
    lines = [
        (
            f"{row.name}\t{row.digit:>2}  {row.name:<{name_width}}"
            f" {'*' if row.current else ' '}"
            f"{_FLAG_MARKERS.get(row.claude_flag, ' ')}"
            f"  {row.label}"
        ).rstrip()
        for row in rows
    ]
    choice = ui.pick(lines, prompt, binds=_digit_binds(rows), delimiter="\t")
    if choice is None:
        return None
    return choice.split("\t", 1)[0]


def _subplan_digit(info: tmux.SessionInfo) -> int:
    return ord(info.subplan[0]) - ord("A") + _MAIN_DIGIT + 1


def switch_session() -> None:
    snapshot = tmux.snapshot()
    groups = group_sessions(snapshot.sessions)
    slots = assign_slots(groups)
    updates = _slot_updates(groups, slots)
    if updates:
        tmux.set_options(updates)
        persist.save_state()

    def flag(members: Sequence[tmux.SessionInfo]) -> str:
        return _claude_flag(
            [window for info in members for window in snapshot.windows[info.name]]
        )

    groups = sorted(groups, key=lambda group: slots[group.owner.name])
    picked = _pick(
        [
            Row(
                digit=slots[group.owner.name],
                name=group.owner.name,
                current=any(info.name == snapshot.current for info in group.members),
                claude_flag=flag(group.members),
                label=_group_label(group),
            )
            for group in groups
        ],
        "Switch ❯ ",
    )
    if picked is None:
        return
    group = next(group for group in groups if group.owner.name == picked)
    if group.subplans:
        picked = _pick(
            [
                Row(
                    digit=_subplan_digit(info) if info.subplan else _MAIN_DIGIT,
                    name=info.name,
                    current=info.name == snapshot.current,
                    claude_flag=flag([info]),
                    label=_slug_label(info),
                )
                for info in group.members
            ],
            f"{picked} ❯ ",
        )
        if picked is None:
            return
    tmux.focus_session(picked)
