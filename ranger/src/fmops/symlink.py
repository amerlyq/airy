"""Filesystem and symlink operations with no Ranger state or UI dependencies."""

from __future__ import annotations

import errno
import os
from collections.abc import Iterable
from os import path as fs


def _safe_readlink(path: str) -> str | None:
    try:
        return os.readlink(path)
    except OSError:
        return None


# --------------------------------------------------------------------------- #
# reusable helpers
# --------------------------------------------------------------------------- #


def _gone(path: str) -> bool:
    """Definitely not there (ENOENT / ENOTDIR). Unreadable or erroring paths count as present:
    a result is only dropped when we are sure it no longer exists."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return False


def _dangling(link: str) -> bool:
    """The link leads nowhere (or loops). Errors that say nothing about that (EACCES, EIO,
    a hung mount) are not 'dangling'."""
    try:
        os.stat(link)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError as error:
        return error.errno == errno.ELOOP
    return False


def _norm(path: str) -> str:
    """Absolute path with parent directories resolved but the leaf kept (so a symlink stays itself)."""
    head, tail = fs.split(fs.abspath(path))
    return fs.join(fs.realpath(head), tail)


def _hops(link: str, limit: int = 40) -> Iterable[str]:
    """Successive targets of a symlink chain (each hop: parents resolved, leaf kept)."""
    current = link
    for _ in range(limit):
        if not fs.islink(current):
            return
        target = _safe_readlink(current)
        if target is None:
            return
        current = _norm(fs.join(fs.dirname(current), target))
        yield current


def _brief(items: Iterable[str], limit: int = 3) -> str:
    items = list(items)
    more = f" +{len(items) - limit}" if len(items) > limit else ""
    return " | ".join(items[:limit]) + more


# --------------------------------------------------------------------------- #
# writing symlinks
# --------------------------------------------------------------------------- #


def _swap_link(link: str, text: str, dest: str | None = None) -> None:
    """Atomically make `dest` (default: `link`) a symlink to `text`."""
    dest = dest or link
    temporary = fs.join(
        fs.dirname(link), f".{fs.basename(dest)[:200]}.vdsym-{os.getpid()}"
    )
    try:
        os.symlink(text, temporary)
        os.replace(temporary, dest)
    except OSError:
        if fs.lexists(temporary):
            os.unlink(temporary)
        raise


def replace_link(link: str, text: str, target: str) -> str | None:
    """Swap `link` for a link in the same dir named exactly like `target`, holding `text`.
    Returns an error message (collision / OS error) or None."""
    new_link = fs.join(fs.dirname(link), fs.basename(target))
    if new_link != link and fs.lexists(new_link):
        if not (fs.islink(new_link) and fs.realpath(new_link) == fs.realpath(target)):
            return f"Collision: {new_link}"
        try:
            os.unlink(link)  # an equivalent link is already there
        except OSError as error:
            return str(error)
        return None
    try:
        _swap_link(link, text, new_link)
        if new_link != link:
            os.unlink(link)
    except OSError as error:
        return str(error)
    return None


def same_link_target(source: str, destination: str) -> bool:
    """Whether two symlinks resolve to the same target, including dangling links."""
    return (
        fs.islink(source)
        and fs.islink(destination)
        and fs.realpath(source) == fs.realpath(destination)
    )


def link_targets_path(link: str, path: str) -> bool:
    """Whether ``link`` is a symlink resolving to ``path``."""
    return fs.islink(link) and fs.realpath(link) == fs.realpath(path)


def resolve_link_source(path: str) -> str:
    """Resolve a source symlink or one symlinked parent to its corresponding real path."""
    if fs.islink(path):
        return fs.abspath(fs.join(fs.dirname(path), os.readlink(path)))
    parent = fs.dirname(path)
    if fs.islink(parent):
        return fs.join(fs.realpath(parent), fs.basename(path))
    return fs.abspath(path)


def relative_if_inside(path: str, root: str) -> str:
    """Express ``path`` relative to ``root`` only when it is below that directory."""
    return (
        fs.relpath(path, root)
        if fs.commonpath([root, path]) == fs.abspath(root)
        else path
    )


def relative_link_target(link: str, destination: str) -> str:
    """Re-express a symlink's current target relative to a new link directory."""
    target = fs.join(fs.dirname(link), os.readlink(link))
    return fs.relpath(target, start=destination)


def duplicate_link_note(count: int) -> str:
    """Build the user-facing duplicate-link count used by copy adapters."""
    return (
        "symlink with same target already exists"
        if count == 1
        else f"{count} symlinks with same target already exist"
    )


def _link_text(link: str, old_raw: str, new_raw: str, rest: str) -> str:
    """Target text for `link` once `old_raw` became `new_raw`: same style (absolute / relative),
    and the same spelling of the path when the old text was absolute."""
    raw = _safe_readlink(link) or ""
    new_abs = _norm(new_raw) + rest
    if fs.isabs(raw):
        text, old = fs.normpath(raw), fs.normpath(old_raw)
        if text == old or text.startswith(old + os.sep):
            return fs.normpath(new_raw) + text[len(old) :]
        return new_abs
    return fs.relpath(new_abs, fs.realpath(fs.dirname(link)))


# Public names expose the reusable operations.
# Underscore names remain for existing adapter imports.
safe_readlink = _safe_readlink
path_is_gone = _gone
is_dangling = _dangling
normalize_path = _norm
symlink_hops = _hops
brief_paths = _brief
swap_link = _swap_link
link_text_after_move = _link_text

__all__ = (
    "brief_paths",
    "duplicate_link_note",
    "is_dangling",
    "link_targets_path",
    "link_text_after_move",
    "normalize_path",
    "path_is_gone",
    "relative_if_inside",
    "relative_link_target",
    "replace_link",
    "resolve_link_source",
    "safe_readlink",
    "same_link_target",
    "swap_link",
    "symlink_hops",
)
