"""Persistent path lists for fixed directory scaffolds."""

from __future__ import annotations

import os
from collections.abc import Iterable


def load_path_lists(*paths: str) -> tuple[list[str], ...]:
    """Create missing list files and return each file's newline-delimited paths."""
    values = []
    for path in paths:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8"):
                pass
        with open(path, encoding="utf-8") as handle:
            values.append([line.rstrip("\n") for line in handle.readlines()])
    return tuple(values)


def add_paths(path: str, additions: Iterable[str]) -> bool:
    """Append paths missing from one scaffold list; return whether the file changed."""
    with open(path, encoding="utf-8") as handle:
        current = handle.read().rstrip("\n").split("\n")
    fresh = [value for value in additions if value not in current]
    if not fresh:
        return False
    with open(path, "a", encoding="utf-8") as handle:
        for value in fresh:
            handle.write(value + "\n")
    return True


def remove_paths(paths: Iterable[str], removals: Iterable[str]) -> bool:
    """Remove every selected occurrence from each list, rewriting changed files."""
    changed = False
    removals = tuple(removals)
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            current = handle.read().rstrip("\n").split("\n")
        remaining = list(current)
        for value in removals:
            while value in remaining:
                remaining.remove(value)
        if len(remaining) == len(current):
            continue
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(remaining) + "\n")
        changed = True
    return changed


__all__ = ("add_paths", "load_path_lists", "remove_paths")
