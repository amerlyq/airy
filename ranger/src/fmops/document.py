"""Metafile names and filesystem lookup order for document-opening adapters."""

from __future__ import annotations

from collections.abc import Callable
from os import path as fs

NAMES = {
    "a": "ARCH",
    "b": "DEBUG",
    "c": "CHGLOG",
    "d": "DEV",
    "e": "EXAMPLES",
    "f": "FUTURE",
    "g": "LEGEND",
    "h": "HACK",
    "i": "INFO",
    "k": "WKLOG",  # OR: WORKLOG
    "l": "LIOR",
    "m": "MAINT",
    "n": "NOTE",
    "o": "comment",
    "r": "README",
    "s": "SYNERGY",
    "t": "TODO",
    "u": "USAGE",
    "w": "HOWTO",
    "z": "SEIZE",
    ".": ".",
}
EXTENSIONS = [".nou", ".rst", ".otl", ".md", ".txt", ""]
LOCATIONS = ["doc", "docs", "_doc", "todo", ""]


def nearest(
    pwd: str,
    name: str,
    validate: Callable[[str], bool],
    locations=LOCATIONS,
    extensions=EXTENSIONS,
) -> str | None:
    """Return first matching document in configured directory/extension order."""
    for directory in locations:
        for extension in extensions:
            path = fs.join(pwd, directory, name + extension)
            if validate(path):
                return path
    return None


def resolve(
    pwd: str, name: str, is_file=fs.isfile, is_dir=fs.isdir
) -> tuple[str, bool]:
    """Return ``(path, exists)`` for opening an existing doc or creating in an existing dir."""
    existing = nearest(pwd, name, is_file)
    if existing is not None:
        return existing, True
    return nearest(pwd, name, lambda path: is_dir(fs.dirname(path))), False
