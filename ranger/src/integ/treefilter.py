"""Search argument planning and tree-preserving filter rules, independent of Ranger."""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

ARG_BYTES = 128 * 1024

RULES = {
    "fd": dict(
        deny={
            "-x",
            "--exec",
            "-X",
            "--exec-batch",
            "-l",
            "--list-details",
            "-q",
            "--quiet",
            "-h",
            "--help",
            "-V",
            "--version",
            "-c",
            "--color",
            "--gen-completions",
            "--search-path",
            "--base-directory",
            "--format",
            "--path-separator",
            "--strip-cwd-prefix",
            "-0",
            "--print0",
        },
        short_deny="xXlqhVc0",
        short_val="dteESjoc",
        depth=re.compile(r"^--(max|min|exact)-?depth"),
    ),
    "rg": dict(
        deny={
            "-h",
            "--help",
            "-V",
            "--version",
            "--type-list",
            "--pcre2-version",
            "--generate",
            "--files",
            "--json",
        },
        short_deny="hV",
        short_val="ABCEMTefgjmrtd",
        depth=re.compile(r"^--max-?depth"),
    ),
}


@dataclass(frozen=True)
class SearchEntry:
    path: str
    basename: str
    is_directory: bool


class FilterSession:
    """One treefilter layer; callable with any entry exposing a `path` attribute."""

    def __init__(self, root, allowed, full, label):
        self.root, self.allowed, self.full, self.label = root, allowed, full, label
        self.released = set()

    def __call__(self, entry):
        return entry.path in self.allowed

    def __str__(self):
        return "tfilter: " + self.label


def within(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def live(session: FilterSession, path: str) -> bool:
    """Does a filter layer apply to this directory?"""
    if not within(path, session.root) or path in session.released:
        return False
    current = path
    while current not in session.full:
        if current == session.root:
            return True
        current = os.path.dirname(current)
    return False


def applicable(sessions: Iterable[FilterSession], path: str) -> list[FilterSession]:
    return [session for session in sessions if live(session, path)]


def scan_flags(tool: str, tokens: Sequence[str]) -> bool:
    """Reject flags incompatible with NUL-result parsing; report depth constraints."""
    rules, depth = RULES[tool], False
    for token in tokens:
        if token == "--":
            break
        if token.startswith("--"):
            name = token.split("=", 1)[0]
            if name in rules["deny"]:
                raise ValueError(f"flag {name} not supported")
            depth = depth or bool(rules["depth"].match(name))
        elif token.startswith("-") and len(token) > 1:
            for char in token[1:]:
                if char in rules["short_deny"]:
                    raise ValueError(f"flag -{char} not supported")
                depth = depth or char == "d"
                if char in rules["short_val"]:
                    break
    return depth


def plan_search(
    tool: str,
    tokens: Sequence[str],
    marked: Sequence[SearchEntry],
    visible: Sequence[SearchEntry],
    all_count: int,
    *,
    executable: str | None = None,
    arg_bytes: int = ARG_BYTES,
) -> tuple[list[tuple[list[str], set[str] | None]], set[str] | None]:
    """Build fd/rg jobs and optional top-level result restriction from visible scope."""
    depth = scan_flags(tool, tokens)
    chosen = list(marked) or list(visible)
    if not chosen:
        raise ValueError("nothing visible to search")
    paths = [entry.path for entry in chosen]
    unrestricted = not marked and len(chosen) == all_count
    names = None if unrestricted else {entry.basename for entry in chosen}
    use_args = (
        not unrestricted
        and not depth
        and sum(len(path) + 1 for path in paths) <= arg_bytes
    )
    exe = executable or shutil.which(tool)
    if exe is None:
        raise RuntimeError(f"{tool} not found in PATH")

    if tool == "rg":
        tail = ["--null", "--no-messages", "--color=never"]
        if "--files-without-match" not in tokens:
            tail.append("--files-with-matches")
        cmd = [exe, *tokens, *tail, "--", *(paths if use_args else ["."])]
        return [(cmd, None)], (None if use_args else names)

    tail = ["--print0", "--color=never"]
    if not use_args:
        return [([exe, *tokens, *tail], None)], names
    jobs = [
        (
            [exe, *tokens, "--max-depth", "1", *tail],
            {os.path.normpath(path) for path in paths},
        )
    ]
    directories = [entry.path for entry in chosen if entry.is_directory]
    if directories:
        search_paths = [arg for path in directories for arg in ("--search-path", path)]
        jobs.append(([exe, *tokens, *tail, *search_paths], None))
    return jobs, None


def result_allowed(
    path: str,
    root: str,
    names: set[str] | None,
    sessions: Sequence[FilterSession],
) -> bool:
    """Check top-level scope and every older treefilter layer along a result path."""
    parts = os.path.relpath(path, root).split(os.sep)
    if names is not None and parts[0] not in names:
        return False
    directory = root
    for part in parts:
        child = os.path.join(directory, part)
        if any(
            child not in session.allowed for session in applicable(sessions, directory)
        ):
            return False
        directory = child
    return True


def tree_paths(root: str, matches: Iterable[str]) -> set[str]:
    """Allow every match and its ancestors; matched directories show all descendants."""
    allowed: set[str] = set()
    for match in matches:
        allowed.add(match)
        parent = os.path.dirname(match)
        while parent != root and parent not in allowed:
            allowed.add(parent)
            parent = os.path.dirname(parent)
    return allowed


__all__ = (
    "ARG_BYTES",
    "FilterSession",
    "RULES",
    "SearchEntry",
    "applicable",
    "live",
    "plan_search",
    "result_allowed",
    "scan_flags",
    "tree_paths",
    "within",
)
