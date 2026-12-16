"""Command-independent parsing and name matching for the VD symlink search."""

from __future__ import annotations

import os
import re
import shlex
from collections.abc import Callable, Iterable, Sequence

NUMERIC_PATTERN = re.compile(r"(\d+)-0*(\d+)")

LONG_FLAGS = {
    "autojump1": "a",
    "basename": "b",
    "clipboard": "c",
    "dashboard": "d",
    "glob": "g",
    "ignore-case": "i",
    "jump": "j",
    "links-only": "l",
    "multiple": "m",
    "numeric": "n",
    "open": "o",
    "print": "p",
    "replace": "R",
    "refresh": "q",
    "rescan": "Q",
    "selection": "s",
    "view": "v",
    "norefresh": "N",
    "xclip": "x",
    "yanked": "y",
}

GROUPS = {
    "action": {
        "dashboard": "d",
        "jump": "j",
        "autojump1": "a",
        "open": "o",
        "print": "p",
        "replace": "R",
        "rotate": "r",
        "rotate-back": "B",
        "xclip": "x",
        "refresh": "q",
        "rescan": "Q",
    },
    "source": {"basename": "b", "clipboard": "c", "selection": "s", "yanked": "y"},
    "target": {"clipboard": "c", "yanked": "y", "selection": "s"},
    "modifiers": {
        "glob": "g",
        "numeric": "n",
        "ignore-case": "i",
        "links-only": "l",
        "view": "v",
        "norefresh": "N",
    },
}


def parse_args(text: str) -> tuple[set[str], list[str], str | None]:
    """Parse grouped flags, positional names, and an optional dashboard root."""
    tokens = shlex.split(text)
    filtered: list[str] = []
    equals_root: str | None = None
    separate_root: str | None = None
    skip = False
    for index, token in enumerate(tokens):
        if skip:
            skip = False
            continue
        if token.startswith("--dashboard="):
            if equals_root is None:
                equals_root = token.split("=", 1)[1]
            filtered.append(token)
            continue
        if (
            token in ("-d", "--dashboard")
            and index + 1 < len(tokens)
            and not tokens[index + 1].startswith("-")
        ):
            if separate_root is None:
                separate_root = tokens[index + 1]
            skip = True
        filtered.append(token)

    flags: set[str] = set()
    names: list[str] = []
    separator = False
    for token in filtered:
        if not separator and token == "--":
            separator = True
        elif not separator and token.startswith("--"):
            option, equals, value = token[2:].partition("=")
            try:
                if option in GROUPS and equals:
                    for item in value.split(","):
                        flags.add(GROUPS[option][item])
                else:
                    flags.add(LONG_FLAGS[option])
            except KeyError as error:
                raise ValueError(f"unknown option {token!r}") from error
        elif not separator and token.startswith("-"):
            flags.update(token[1:])
        else:
            names.append(token)
            separator = True
    root = equals_root if equals_root is not None else separate_root
    return flags, names, root


def normalize_name(
    name: str, flags: set[str], picture_extensions: Sequence[str]
) -> str:
    if "n" not in flags:
        return name
    extensions = "|".join(("html", *picture_extensions))
    stripped = re.sub(rf"\.(?:{extensions})$", "", name)
    if match := NUMERIC_PATTERN.fullmatch(stripped):
        return f"{match[1]}-{match[2]}"
    return re.sub(r"\.html$", "", name)


def cache_mode(flags: set[str], configured: str) -> str:
    """Resolve query refresh flags to the symlink-index cache mode."""
    if "Q" in flags:
        return "rescan"
    if "N" in flags:
        return "none"
    if "q" in flags:
        return "validate"
    return configured if configured in ("validate", "visited", "none") else "validate"


def source_paths(
    flags: set[str],
    explicit_arguments: Sequence[str],
    selection: Sequence[str],
    cursor: str | None,
    yanked: Sequence[str],
    normalize: Callable[[str], str],
) -> set[str]:
    """Return normalized paths used as implicit query needles, if any."""
    if explicit_arguments or "c" in flags:
        return set()
    if "s" in flags:
        paths = selection
    elif "b" in flags:
        paths = (cursor,) if cursor else ()
    elif "y" in flags:
        paths = yanked
    else:
        paths = ()
    return {normalize(path) for path in paths}


def without_sources(
    matches: Sequence[str], sources: set[str], normalize: Callable[[str], str]
) -> list[str]:
    """Remove implicit source paths from result matches."""
    return (
        [match for match in matches if normalize(match) not in sources]
        if sources
        else list(matches)
    )


def lookup(sources: Iterable, needles: Sequence[str], flags: set[str]) -> list[str]:
    """Search indexes with exact/glob, case-folding, and symlink-only modifiers."""
    icase, glob, links_only = "i" in flags, "g" in flags, "l" in flags
    matches: list[str] = []
    seen: set[str] = set()
    for needle in needles:
        needle = needle.casefold() if icase else needle
        for index in sources:
            for path in index.find(needle, glob, icase):
                if links_only and path not in index.links:
                    continue
                if path not in seen:
                    seen.add(path)
                    matches.append(path)
    return matches


def numeric_queries(needles: Iterable[str]) -> tuple[tuple[str, str], ...]:
    return tuple(
        sorted(
            {
                (match[1], match[2])
                for needle in needles
                if (match := NUMERIC_PATTERN.fullmatch(needle))
            }
        )
    )


def format_matches(
    matches: Sequence[str],
    needles: Sequence[str],
    *,
    ignore_case: bool = False,
    highlight_rest: bool = False,
) -> str:
    """Format query results for ``printf %b`` while escaping path backslashes."""
    if not matches:
        return "\\033[31;40;1mnotfound\\033[m "
    pattern = re.compile(
        "|".join(re.escape(needle) for needle in needles if needle) or "(?!)",
        re.IGNORECASE if ignore_case else 0,
    )
    yellow = "\\033[33;1m"

    def escaped(value: str) -> str:
        return value.replace("\\", "\\\\")

    def color(value: str) -> str:
        return f"{yellow}{escaped(value)}\\033[m"

    def highlight_needle(value: str) -> str:
        output, last = [], 0
        for match in pattern.finditer(value):
            output.append(escaped(value[last : match.start()]))
            output.append(color(match[0]))
            last = match.end()
        output.append(escaped(value[last:]))
        return "".join(output)

    def highlight_rest_of_basename(value: str) -> str:
        basename = os.path.basename(value)
        found = tuple(pattern.finditer(basename))
        if not found:
            return escaped(value)
        prefix = value[: len(value) - len(basename)]
        output, last = [escaped(prefix)], 0
        for match in found:
            output.append(color(basename[last : match.start()]))
            output.append(escaped(match[0]))
            last = match.end()
        output.append(color(basename[last:]))
        return "".join(output)

    highlight = highlight_rest_of_basename if highlight_rest else highlight_needle
    lines = []
    for path in matches:
        line = highlight(path)
        if os.path.islink(path):
            line += f"  ->  {highlight(os.readlink(path))}"
        lines.append(line)
    return "\\n".join(lines)


def print_dismiss_spec(specification: object) -> tuple[str, tuple[str, ...], bool]:
    """Parse configured print-dismiss keys into a prompt label and shell key set."""
    if specification == "any":
        return " [any key]", (), False
    if not isinstance(specification, str) or not specification:
        return " [any key]", (), True
    keys = {"" if key in "\n\r" else key for key in specification}
    labels = (["Enter"] if "" in keys else []) + (["space"] if " " in keys else [])
    labels += sorted((key for key in keys if key not in ("", " ")), key=str.casefold)
    return " [" + "/".join(labels) + "]", tuple(sorted(keys)), False


__all__ = (
    "GROUPS",
    "LONG_FLAGS",
    "NUMERIC_PATTERN",
    "cache_mode",
    "format_matches",
    "lookup",
    "normalize_name",
    "numeric_queries",
    "parse_args",
    "print_dismiss_spec",
    "source_paths",
    "without_sources",
)
