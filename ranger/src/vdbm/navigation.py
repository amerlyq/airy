"""Search-result navigation state, independent of Ranger's file and UI objects."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TypedDict


class RotationState(TypedDict):
    members: set[str]
    locations: list[str]
    index: dict[str, int]
    origin: str
    complete: bool


def choose_jump_target(
    current: str,
    matches: Sequence[str],
    state: RotationState | None,
    *,
    normalize: Callable[[str], str],
    position: int | None = None,
    rotate: bool = False,
    reverse: bool = False,
    fallback: Callable[[], str] | None = None,
) -> tuple[str, int, int, RotationState]:
    """Choose a result, preserving wraparound state for repeated forward/backward jumps."""
    current_normalized = normalize(current)
    members = {normalize(path) for path in (current, *matches)}
    if (
        state is None
        or state["members"] != members
        or current_normalized not in state["index"]
    ):
        locations = [current]
        seen = {current_normalized}
        for match in matches:
            normalized = normalize(match)
            if normalized not in seen:
                seen.add(normalized)
                locations.append(match)
        state = {
            "members": members,
            "locations": locations,
            "index": {normalize(path): index for index, path in enumerate(locations)},
            "origin": current_normalized,
            "complete": False,
        }

    locations = state["locations"]
    alternatives = len(locations) - 1
    if position is not None:
        target_index = min(max(1, position), alternatives)
        target = locations[target_index]
    elif rotate:
        if state.get("complete", False):
            state["origin"] = current_normalized
            state["complete"] = False
        current_index = state["index"][current_normalized]
        direction = -1 if reverse else 1
        target_index = current_index + direction
        if not 0 <= target_index < len(locations):
            target_index %= len(locations)
        target = locations[target_index]
        if normalize(target) == state["origin"]:
            # One full pass is done; stop here until the next keypress.
            state["complete"] = True
    else:
        target = fallback() if fallback is not None else matches[0]
        target_index = state["index"].get(normalize(target), 0)
    return target, target_index, alternatives, state


__all__ = ("RotationState", "choose_jump_target")
