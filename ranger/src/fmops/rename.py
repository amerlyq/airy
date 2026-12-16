"""Pure filename transforms for rename commands."""

from __future__ import annotations

import re

PROGRESS_PATTERN = re.compile(r"(.*)\{(\d+)([^}]+?)(\d+)\}$")


def progress_name(name: str, change: int, total_mode: bool = False) -> str | None:
    """Apply nrenum's counter transition; return None for names without a marker."""
    match = PROGRESS_PATTERN.match(name)
    if not match:
        return None

    prefix, state = match.group(1), match.group(3)
    total, ready = int(match.group(2)), int(match.group(4))
    if ready == total:
        if state.startswith("@"):
            ready += change if not total_mode else 0
            total += max(0, change)
    elif ready > total:
        if state.startswith("@"):
            total = ready if change > 0 else total
    elif total_mode:
        total += change
    else:
        ready += change

    ready = max(ready, 0)
    total = max(total, 0)
    if state.endswith("#") and ready == total:
        state = state[:-1] + "$"
    elif state.endswith("$") and ready < total:
        state = state[:-1] + "#"
    return f"{prefix:s}{{{total:d}{state:s}{ready:d}}}"
