"""Flashed-entry history and `:select_flashing` rules, independent of Ranger.

WHY: flash_changes tints changed/pasted rows for < 1 s; this keeps WHAT flashed so the same set can
  be selected (to tag/cut right after a paste), filtered to, or stepped through afterwards.
ALG: one history entry per directory burst: `record()` within MERGE seconds of the previous entry
  of the same directory UNIONS into it (a big paste lands over several scan ticks, and should stay
  ONE set); consecutive identical sets are not duplicated. `get(dir, back)`: 0 = newest.
EXT: raise MAX_ENTRIES / tune MERGE below; per-dir limit would be a dict[str, list] instead.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

MERGE = 1.0  # seconds: flashes of one directory closer than this form ONE set
MAX_ENTRIES = 16  # total history kept (all directories)


@dataclass
class _Entry:
    directory: str
    paths: set[str]
    stamp: float


@dataclass
class FlashHistory:
    entries: list[_Entry] = field(default_factory=list)  # oldest first

    def record(self, directory: str, paths: Iterable[str], now: float) -> None:
        new = set(paths)
        if not new:
            return
        last = next(
            (e for e in reversed(self.entries) if e.directory == directory), None
        )
        if last is not None and now - last.stamp <= MERGE:
            last.paths |= new
            last.stamp = now
            return
        if last is not None and last.paths == new:
            last.stamp = now  # same set flashed again: refresh, keep history meaningful
            return
        self.entries.append(_Entry(directory, new, now))
        del self.entries[:-MAX_ENTRIES]

    def get(self, directory: str, back: int = 0) -> set[str] | None:
        """Flashed set of `directory`, `back` sets ago (0 = last); None when there is none."""
        own = [e for e in reversed(self.entries) if e.directory == directory]
        return set(own[back].paths) if 0 <= back < len(own) else None


@dataclass(frozen=True)
class SelectSpec:
    """action: select|filter|unfilter|next; back: history depth (0 = last flashed set)."""

    action: str = "select"
    back: int = 0


def parse_select(tokens: Sequence[str], quantifier: int | None = None) -> SelectSpec:
    """Parse -s -f -F -n -h<0..9> (also glued `-nh1`, `-h 2`). ValueError on misuse.

    A `<count>` before the DEFAULT action (no -f/-F/-n) selects the count-th older set, same as
    -h<count>; with -n the count is the target index instead (see `pick_next`).
    """
    actions: set[str] = set()
    back: int | None = None
    items = list(tokens)
    while items:
        token = items.pop(0)
        if not token.startswith("-") or token == "-":
            raise ValueError(f"unexpected argument {token!r}")
        chars = token[1:]
        while chars:
            char, chars = chars[0], chars[1:]
            if char in "sfFn":
                actions.add(
                    {"s": "select", "f": "filter", "F": "unfilter", "n": "next"}[char]
                )
            elif char == "h":
                value = chars or (items.pop(0) if items else "")
                chars = ""
                if not (value.isdigit() and int(value) <= 9):
                    raise ValueError("-h needs a history level 0..9")
                back = int(value)
            else:
                raise ValueError(f"unknown flag -{char}")
    if len(actions) > 1:
        raise ValueError("-s/-f/-F/-n are mutually exclusive")
    action = next(iter(actions), "select")
    if back is None:
        back = max(0, quantifier) if action == "select" and quantifier else 0
    return SelectSpec(action, back)


def pick_next(
    order: Sequence[str],
    flashed: set[str],
    cursor: str | None,
    count: int | None = None,
) -> str | None:
    """Next flashed path after `cursor` in view `order` (wraps); with `count`: the count-th (1-based,
    clamped) flashed path in view order instead. None if nothing of the set is in the view."""
    hits = [path for path in order if path in flashed]
    if not hits:
        return None
    if count:
        return hits[min(count, len(hits)) - 1]
    try:
        position = order.index(cursor) if cursor is not None else -1
    except ValueError:
        position = -1
    after = [path for path in order[position + 1 :] if path in flashed]
    return after[0] if after else hits[0]


__all__ = ("FlashHistory", "MERGE", "SelectSpec", "parse_select", "pick_next")
