"""Search argument planning and tree-preserving filter rules, independent of Ranger."""

from __future__ import annotations

import os
import re
import shutil
from collections.abc import Callable, Iterable, Sequence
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
    """One treefilter layer; callable with any entry exposing a `path` attribute.

    STATE: allowed   every match + its ancestors (tree view shows only these)
           full      matched dirs, shown whole (their subtree is NOT filtered)
           released  dirs where THIS layer is switched off (depth 0 undo)
           spans     dir -> extra levels below it switched off (None = whole subtree);
                     O(1) to store for `-dr`, no enumeration of dirs (WHY: huge trees)
           rerun     (tool, specs, names) of the search; lets `:tfilter_undo -u` refresh in place
    """

    def __init__(self, root, allowed, full, label):
        self.root, self.allowed, self.full, self.label = root, allowed, full, label
        self.released = set()
        self.spans: dict[str, int | None] = {}
        self.rerun = None

    def allows(self, path: str) -> bool:
        """Path-based predicate (also used to prune flattened walks, no entry object needed)."""
        if path in self.allowed:
            return True
        if self.full:
            # entry inside a matched dir: not in `allowed` (only the dir itself is), but is shown
            # whole. Needed for flat view, where descendants are listed under ONE directory.
            current = os.path.dirname(path)
            while within(current, self.root):
                if current in self.full:
                    return True
                if current == self.root:
                    break
                current = os.path.dirname(current)
        return False

    def __call__(self, entry):
        return self.allows(entry.path)

    def __str__(self):
        return "tfilter: " + self.label


def within(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def live(session: FilterSession, path: str) -> bool:
    """Does a filter layer apply to this directory?"""
    if not within(path, session.root) or path in session.released:
        return False
    if session.spans and spanned(session, path):
        return False
    current = path
    while current not in session.full:
        if current == session.root:
            return True
        current = os.path.dirname(current)
    return False


def applicable(sessions: Iterable[FilterSession], path: str) -> list[FilterSession]:
    return [session for session in sessions if live(session, path)]


def spanned(session: FilterSession, path: str) -> bool:
    """Is `path` inside a released subtree window (`spans`)? Walks up from path to session.root."""
    current, distance = path, 0
    while True:
        if current in session.spans:
            limit = session.spans[current]
            if limit is None or distance <= limit:
                return True
        if current == session.root:
            return False
        parent = os.path.dirname(current)
        if parent == current:
            return False
        current, distance = parent, distance + 1


def _levels(path: str, base: str) -> int:
    """How many levels `path` is below `base` (0 = same dir)."""
    return 0 if path == base else os.path.relpath(path, base).count(os.sep) + 1


def _released_at(session: FilterSession, base: str, depth: int | None) -> bool:
    if depth == 0:
        return base in session.released or (
            base in session.spans and spanned(session, base)
        )
    if base not in session.spans:
        return False
    limit = session.spans[base]
    return limit is None or (depth is not None and limit >= depth)


def _restore(session: FilterSession, base: str) -> None:
    session.released = {p for p in session.released if not within(p, base)}
    for key in [k for k in session.spans if within(k, base)]:
        del session.spans[key]


def _release(session: FilterSession, base: str, depth: int | None) -> None:
    if depth == 0:
        session.released.add(base)
    else:
        old = session.spans.get(base, 0)
        session.spans[base] = None if depth is None or old is None else max(old, depth)


def undo_dir(stack: list[FilterSession], base: str, depth: int | None) -> bool:
    """Undo treefilters at `base` and `depth` levels below it (None = whole subtree); mutates stack.

    ALG: 1) layers ROOTED in the window are dropped:  d0 -> newest rooted at base only (as before);
            dr -> every layer rooted anywhere under base;  dN -> those rooted strictly below base
            within N levels.
         2) layers rooted ABOVE base (and, for N>0, at base) are not dropped: their window is
            switched off via released/spans. Toggle: if the window is already off in all of them,
            it is restored instead (restoring clears every release below base).
    """
    window = [
        s
        for s in stack
        if within(s.root, base) and (depth is None or _levels(s.root, base) <= depth)
    ]
    if depth == 0:
        dropped = [s for s in window if s.root == base][-1:]
    elif depth is None:
        dropped = window
    else:
        dropped = [s for s in window if s.root != base]
    for session in dropped:
        stack.remove(session)
    if depth == 0 and dropped:
        return True
    # rooted AT base: dropped above for d0/dr, so only a finite N>0 still leaves it to span
    above = [
        s
        for s in stack
        if within(base, s.root)
        and (s.root != base or (depth is not None and depth > 0))
    ]
    if above:
        if all(_released_at(s, base, depth) for s in above):
            for session in above:
                _restore(session, base)
        else:
            for session in above:
                _release(session, base, depth)
    return bool(dropped or above)


@dataclass(frozen=True)
class UndoSpec:
    """Parsed `:tfilter_undo` arguments. action: undo|update|flatten|unflatten|clear."""

    action: str = "undo"
    layers: bool = (
        False  # -a: every layer covering cwd (parents, children), up to the boundary
    )
    selection: bool = False  # -s: bases are the selected dirs instead of cwd
    depth: int | None = 0  # -dN levels below base; None = -dr (recursive)


def parse_undo(tokens: Sequence[str]) -> UndoSpec:
    """Parse -a -A -s -f -F -u -d<N|r> (also glued: -sd1, -dr, `-d 2`); ValueError on misuse."""
    action, layers, selection, depth, depth_given = "undo", False, False, 0, False
    actions: set[str] = set()
    items = list(tokens)
    while items:
        token = items.pop(0)
        if not token.startswith("-") or token == "-":
            raise ValueError(f"unexpected argument {token!r}")
        chars = token[1:]
        while chars:
            char, chars = chars[0], chars[1:]
            if char == "a":
                layers = True
            elif char == "A":
                actions.add("clear")
            elif char == "s":
                selection = True
            elif char == "f":
                actions.add("flatten")
            elif char == "F":
                actions.add("unflatten")
            elif char == "u":
                actions.add("update")
            elif char == "d":
                value = chars or (items.pop(0) if items else "")
                chars = ""
                if value == "r":
                    depth = None
                elif value.isdigit() and 0 <= int(value) <= 9:
                    depth = int(value)
                else:
                    raise ValueError("-d needs a level 0..9 or r")
                depth_given = True
            else:
                raise ValueError(f"unknown flag -{char}")
    if len(actions) > 1:
        raise ValueError("-A/-f/-F/-u are mutually exclusive")
    if actions:
        (action,) = actions
        if layers or selection or depth_given:
            raise ValueError("-A/-f/-F/-u take no -a/-s/-d")
    if layers and (selection or depth_given):
        selection = False  # -a wins over -s (documented); -d is meaningless with it
        depth = 0
    return UndoSpec(action, layers, selection, depth)


def layers_for_all(stack: Sequence[FilterSession], path: str) -> list[FilterSession]:
    """`-a`: layers covering `path` (parents up to their root) and layers rooted below it."""
    return [s for s in stack if within(path, s.root) or within(s.root, path)]


def prune_walk(
    sessions_for: Callable[[str], Sequence[FilterSession]],
    root: str,
    dirs: list[str],
    files: list[str],
) -> None:
    """Drop (in place) names that live treefilters at `root` reject: makes os.walk skip them.

    WHY: ranger's flat walk lists the WHOLE tree before any filter runs; pruning here keeps a
    filtered flatten proportional to the matches, not to the tree (`:flat_inode` is not).
    """
    sessions = sessions_for(root)
    if not sessions:
        return
    dirs[:] = [
        d for d in dirs if all(s.allows(os.path.join(root, d)) for s in sessions)
    ]
    files[:] = [
        f for f in files if all(s.allows(os.path.join(root, f)) for s in sessions)
    ]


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
    "RULES",
    "FilterSession",
    "SearchEntry",
    "UndoSpec",
    "applicable",
    "layers_for_all",
    "live",
    "parse_undo",
    "plan_search",
    "prune_walk",
    "result_allowed",
    "scan_flags",
    "spanned",
    "tree_paths",
    "undo_dir",
    "within",
)
