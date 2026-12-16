"""Selection and comparison-command helpers for file-manager diff frontends."""

from __future__ import annotations


def is_cmp_list(command: list[str]) -> bool:
    return command[0] == "cmp" and any(
        argument == "--verbose"
        or (argument[:1] == "-" and argument[1:2] != "-" and "l" in argument)
        for argument in command[1:]
    )


def pick_selection(
    current_marked,
    current_file,
    target_marked,
    target_file,
    cross: bool,
):
    """Choose cursor or marked files according to same-tab/cross-tab rules."""
    if cross and not current_marked and not target_marked:
        return [current_file, target_file]
    if not cross or not target_marked:
        match current_marked:
            case [one]:
                return [one, current_file]
            case [_, _]:
                return list(current_marked)
        raise ValueError("curr_tab: select one or two files")
    if not current_marked and len(target_marked) == 1:
        return [current_file, target_marked[0]]
    if len(current_marked) == 1 and len(target_marked) == 1:
        return [current_marked[0], target_marked[0]]
    raise ValueError("incompatible selection")


__all__ = ("is_cmp_list", "pick_selection")
