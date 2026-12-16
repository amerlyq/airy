"""Filesystem path selection used by directory-jump commands."""

from __future__ import annotations

import glob
import os
import re
import stat
from os import path as fs


def strip_editor_location(path: str) -> str:
    """Remove one or two trailing ``:line[:column]`` fields from an editor path."""
    return re.sub(r"(?::\d+){1,2}:?$", "", path)


def rotate_from(items: list[str], current: str) -> list[str]:
    """Return a directory listing rotated so ``current`` is first."""
    index = items.index(current)
    return items[index:] + items[:index]


def parse_path_aliases(text: str) -> list[tuple[str, str]]:
    """Parse ``alias path`` rows, ignoring blank and comment-only lines."""
    entries = []
    for line in text.splitlines():
        fields = line.split("#", 1)[0].strip().split(None, 1)
        if len(fields) > 1:
            entries.append((fields[0], fields[1]))
    return sorted(entries, key=lambda entry: entry[0])


def newest_entry(directory: str) -> list[str]:
    """Return non-``.pyc`` leaf paths below a tree, retaining empty leaf directories.

    An explicit stack avoids recursion limits on deep source trees. Directory entries are
    inspected without following symlinks, matching the command's previous traversal policy.
    """
    candidates: list[str] = []
    pending = [(directory, True)]
    while pending:
        current, is_root = pending.pop()
        try:
            with os.scandir(current) as entries:
                children = list(entries)
        except OSError:
            if not is_root:
                candidates.append(current)
            continue
        found_child = False
        for entry in children:
            if entry.name.endswith(".pyc"):
                continue
            try:
                mode = os.lstat(entry.path).st_mode
            except OSError:
                continue
            found_child = True
            if stat.S_ISDIR(mode):
                pending.append((entry.path, False))
            else:
                candidates.append(entry.path)
        if not found_child and not is_root:
            candidates.append(current)
    return candidates


def _newest(paths: list[str]) -> str | None:
    dated: list[tuple[float, str]] = []
    for path in paths:
        try:
            info = os.lstat(path)
        except OSError:
            continue
        dated.append((max(info.st_mtime, info.st_ctime), path))
    return max(dated)[1] if dated else None


def newest_today(path: str, date_prefix: str, recursive: bool = False) -> str:
    """Select newest dated entry, or newest descendant file for recursive mode.

    For date mode, search ``path/<date_prefix>*`` and recurse into each result. If no dated
    entry exists, choose the lexicographically latest match, as the original command did.
    Recursive mode ignores ``.pyc`` files and falls back to the latest immediate child when
    the tree contains no non-directory files.
    """
    if recursive:
        files = [
            candidate
            for candidate in glob.glob(fs.join(path, "**"), recursive=True)
            if not candidate.endswith(".pyc")
        ]
        regular = []
        for candidate in files:
            try:
                if not stat.S_ISDIR(os.lstat(candidate).st_mode):
                    regular.append(candidate)
            except OSError:
                continue
        selected = _newest(regular)
        if selected:
            return selected
        fallback = glob.glob(fs.join(path, "*"))
        return max(fallback) if fallback else path

    dated = glob.glob(fs.join(path, date_prefix + "*"))
    candidates: list[str] = []
    for date_path in dated:
        candidates.extend(newest_entry(date_path))
    selected = _newest(candidates)
    if selected:
        return selected
    return max(dated) if dated else path


def resolve_cd_target(
    path: str, cwd: str, flags: str = "", date_prefix: str = ""
) -> str:
    """Resolve path text, editor locations, newest-entry modes, and ``cda`` symlink flags."""
    if path.startswith("~"):
        path = fs.expanduser(path)
    if not path.startswith("/"):
        path = fs.join(cwd, path)
    path = strip_editor_location(path)

    if "M" in flags or "m" in flags:
        return newest_today(path, date_prefix, recursive="M" not in flags)

    if fs.islink(path):
        if "l" in flags:
            link_path = os.readlink(path)
            if link_path.startswith("/"):
                anchor = fs.realpath(fs.dirname(path))
                relative = fs.relpath(fs.realpath(path), anchor)
                path = fs.join(fs.dirname(path), relative)
            else:
                path = fs.join(fs.dirname(path), link_path)
        if "L" in flags:
            path = fs.realpath(path)
    return path


__all__ = (
    "newest_entry",
    "newest_today",
    "parse_path_aliases",
    "resolve_cd_target",
    "rotate_from",
    "strip_editor_location",
)
