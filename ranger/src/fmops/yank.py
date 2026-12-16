"""String selection and transforms for copy-to-clipboard commands."""

from __future__ import annotations

import re

ALIASES = {
    "dot": r"regex=\..*",
    "dash": "glob='-*'",
    "under": "glob='_*'",
    "head": r"regex='[/／⁄].*'",
    "tail": r"regex='.*[/／⁄]'",
    "d0": "split='-',0",
    "d1": "split='-',1",
    "d2": "split='-',2",
    "dl": "split='-',-1",
}
SOURCES = frozenset({"path", "dir", "name", "sel"})


def unquote(text: str) -> str:
    """Remove one matching pair of single or double quotes; preserve backslashes."""
    return (
        text[1:-1]
        if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\""
        else text
    )


def glob_regex(pattern: str) -> str:
    """Translate only ``*`` and ``?``; all other characters stay literal."""
    return re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".")


def split_piece(spec: str, name: str) -> str:
    separator, _, index = spec.rpartition(",")
    separator = unquote(separator)
    parts = name.split(separator)
    if ":" in index:
        section = slice(*(int(value) if value else None for value in index.split(":")))
        return separator.join(parts[section])
    return parts[int(index)]


def transform(name: str, specification: str) -> str:
    """Apply ``glob=``, ``regex=`` or ``split=`` transformation to one name."""
    kind, separator, argument = specification.partition("=")
    if not separator:
        raise ValueError(f"missing transform in {specification!r}")
    if kind == "split":
        return split_piece(argument, name)
    if kind in ("glob", "regex"):
        pattern = unquote(argument)
        return re.sub(
            glob_regex(pattern) if kind == "glob" else pattern, "", name, count=1
        )
    raise ValueError(f"unknown transform {kind!r}")
