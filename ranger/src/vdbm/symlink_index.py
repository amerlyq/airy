"""Reusable VD directory index, symlink search, and dashboard filesystem operations.

No Ranger objects or UI are imported here. The adapter supplies configured roots and cache.
"""

from __future__ import annotations

import logging
import hashlib
import os
import re
import subprocess
import threading
import time
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from fnmatch import translate as glob_translate
from os import path as fs
from typing import NamedTuple

from fmops.symlink import _gone, _hops, _norm, _safe_readlink
from vdbm import config as C

_LOG = logging.getLogger("vdbm.symlink_index")

# --------------------------------------------------------------------------- #
# scan records
# --------------------------------------------------------------------------- #


class _Dir(NamedTuple):
    mtime: int
    entries: list[str]  # indexed paths: files, links and subdirectories
    lazy: list[str]  # [directory] for an unlisted pics dir, else []
    subdirs: list[str]  # real subdirectories to descend into
    links: dict[str, str]  # symlink path -> readlink() for symlinks in `entries`
    racy: bool = (
        False  # mtime too close to scan time to be trusted: re-read next validation
    )


_DNUM_DIR = re.compile(r"(\d+)(?:-.*)?", re.S)


def _pics_dnum(directory: str, config=C) -> str | None:
    """'<dnum>' of a '<dnum>' / '<dnum>-*' directory sitting under a pics parent, else None."""
    match = _DNUM_DIR.fullmatch(fs.basename(directory))
    if match and any(
        fnmatchcase(fs.basename(fs.dirname(directory)), pattern)
        for pattern in config.PICS_PARENTS
    ):
        return match[1]
    return None


def _same_content(a: _Dir, b: _Dir) -> bool:
    return (
        a.entries == b.entries
        and a.subdirs == b.subdirs
        and a.lazy == b.lazy
        and a.links == b.links
    )


def _make_rec(
    directory: str,
    root: str,
    mtime: int,
    items: Iterable[tuple[str, bool, str | None]],
    since: int | None = None,
    config=C,
) -> _Dir:
    """`since`: when the listing the items come from was started; a directory modified after
    that may have changed between fd's separate runs, so it is re-read at the next validation."""
    racy = time.time_ns() - mtime < config.RACY_NS or (
        since is not None and mtime >= since
    )
    if _pics_dnum(directory, config) is not None:
        return _Dir(mtime, [], [directory], [], {}, racy)
    entries: list[str] = []
    subdirs: list[str] = []
    links: dict[str, str] = {}
    for path, is_dir, target in items:
        entries.append(path)
        if is_dir:
            subdirs.append(path)
        elif target is not None:
            links[path] = target
    return _Dir(mtime, entries, [], subdirs, links, racy)


def _scan_dir(
    directory: str, root: str, mtime: int | None = None, config=C
) -> _Dir | None:
    try:
        if mtime is None:
            mtime = os.stat(directory).st_mtime_ns
        if _pics_dnum(directory, config) is not None:
            return _make_rec(directory, root, mtime, (), config=config)
        items = []
        with os.scandir(directory) as it:
            for entry in it:
                target = None
                if entry.is_symlink():
                    target = _safe_readlink(entry.path) or ""
                items.append((entry.path, entry.is_dir(follow_symlinks=False), target))
    except OSError:
        return None
    return _make_rec(directory, root, mtime, items, config=config)


# --------------------------------------------------------------------------- #
# search index
# --------------------------------------------------------------------------- #


class _Index:
    """basename -> paths; a symlink is also filed under its target's basename."""

    def __init__(self) -> None:
        self.names: dict[str, list[str]] = {}
        self.links: set[str] = set()
        self.targets: dict[str, str] = {}
        self._ci: dict[str, list[str]] | None = None

    def add(self, path: str, target: str | None = None) -> None:
        self.names.setdefault(fs.basename(path), []).append(path)
        if target is not None:
            self.link(path, target)

    def link(self, path: str, target: str) -> None:
        self.links.add(path)
        self.targets[path] = target
        base = fs.basename(target.rstrip("/"))
        if base:
            self.names.setdefault(base, []).append(path)

    def table(self, icase: bool) -> dict[str, list[str]]:
        if not icase:
            return self.names
        if self._ci is None:
            merged: dict[str, list[str]] = {}
            for key, values in self.names.items():
                merged.setdefault(key.casefold(), []).extend(values)
            self._ci = merged
        return self._ci

    def find(self, needle: str, glob: bool, icase: bool) -> Iterable[str]:
        table = self.table(icase)
        if not glob:
            return table.get(needle, ())
        if any(char in needle for char in "*?["):
            test = re.compile(glob_translate(f"*{needle}*")).match
        else:
            test = lambda key: needle in key  # noqa: E731
        return [path for key, values in table.items() if test(key) for path in values]


class _View:
    """Index over one tuple of roots, valid for the given per-root versions."""

    def __init__(
        self,
        versions: tuple[int, ...],
        index: _Index,
        pics_dirs: dict[str, list[str]],
        count: int,
    ) -> None:
        self.versions = versions
        self.index = index
        self.pics_dirs = pics_dirs
        self.count = count


class _Cache:
    """Directory records per root, validated by directory mtime; views per roots tuple."""

    def __init__(self, stamp: str, config=C) -> None:
        self.stamp = stamp
        self.config = config
        self.lock = threading.RLock()
        self.dirs: dict[str, dict[str, _Dir]] = {}
        self.rootver: dict[str, int] = {}
        self.views: dict[tuple, _View] = {}
        self.visited: set[str] = (
            set()
        )  # dirs seen by cd() / targeted by dashboards since last seek
        self.unreadable: set[str] = (
            set()
        )  # dirs that could not be listed: results may be incomplete
        self.reported_unreadable: frozenset[str] = frozenset()
        self.warmed = False

    def _bump(self, root: str) -> None:
        self.rootver[root] = self.rootver.get(root, 0) + 1

    def ensure(
        self, roots: Iterable[str], mode: str = "none", kind: str = "all"
    ) -> _View:
        """mode: none (build if missing), visited (+ rescan dirs visited since last seek),
        validate (+ stat-walk everything, rescan changed dirs), rescan (rebuild from scratch).
        kind: "all" (every path) or "links" (symlinks only: small, for backlink lookups)."""
        roots = tuple(roots)
        with self.lock:
            if mode == "rescan":
                self.visited.clear()
                self._prefill(roots)
            else:
                missing = [root for root in roots if root not in self.dirs]
                self._prefill(missing)
                if mode == "validate":
                    self.visited.clear()
                    for root in roots:
                        if root in self.dirs and root not in missing:
                            self._refresh(root)
                elif mode == "visited":
                    self._flush_visited(roots)
            versions = tuple(self.rootver.get(root, 0) for root in roots)
            view = self.views.get((roots, kind))
            if view is None or view.versions != versions:
                view = self.views[(roots, kind)] = self._build(roots, versions, kind)
            return view

    # -- building ----------------------------------------------------------- #

    def _build(
        self, roots: tuple[str, ...], versions: tuple[int, ...], kind: str
    ) -> _View:
        index = _Index()
        names = index.names
        if kind == "links":
            count = 0
            for root in roots:
                for rec in self.dirs.get(root, {}).values():
                    for path, target in rec.links.items():
                        index.add(path, target)
                    count += len(rec.links)
            return _View(versions, index, {}, count)
        pics_dirs: dict[str, list[str]] = {}
        count = 0
        for root in roots:
            records = self.dirs.get(root)
            if records is None:
                continue
            index.add(root)
            count += 1
            for directory, rec in records.items():
                for path in rec.entries:
                    names.setdefault(fs.basename(path), []).append(path)
                for path, target in rec.links.items():
                    index.link(path, target)
                count += len(rec.entries)
                if rec.lazy:
                    pics_dirs.setdefault(
                        _pics_dnum(directory, self.config) or "", []
                    ).append(directory)
        return _View(versions, index, pics_dirs, count)

    @staticmethod
    def pics(
        view: _View, numeric: tuple[tuple[str, str], ...], config=C
    ) -> list[tuple[str, bool]]:
        """Probe '<dnum>-<0..PICS_ZEROES zeroes><idx>.<ext>' inside every '<dnum>*' pics dir
        -> [(path, is_symlink)]. Nothing is listed or cached, and hits bypass name matching
        (the file is '123-0045.mp4', the needle '123-45')."""
        found: list[tuple[str, bool]] = []
        for dnum, idx in numeric:
            idx = str(int(idx))
            for directory in view.pics_dirs.get(dnum, ()):
                for zeros in range(config.PICS_ZEROES + 1):
                    for ext in config.PICS_EXTS:
                        path = fs.join(directory, f"{dnum}-{'0' * zeros}{idx}.{ext}")
                        if fs.lexists(path):
                            found.append((path, fs.islink(path)))
        return found

    # -- scanning ------------------------------------------------------------ #

    def _refresh(self, root: str, start: str | None = None) -> None:
        """Incremental os.stat walk (whole root, or the subtree at `start`): only directories
        whose mtime changed are re-read; vanished ones are dropped."""
        start = start or root
        records = self.dirs.setdefault(root, {})
        changed = replaced = False
        seen: dict[str, _Dir] = {}
        stack = [start]
        while stack:
            directory = stack.pop()
            try:
                mtime = os.stat(directory).st_mtime_ns
            except OSError:
                continue
            rec = records.get(directory)
            if rec is None or rec.mtime != mtime or rec.racy:
                fresh = _scan_dir(directory, root, mtime, self.config)
                if fresh is None:
                    if fs.isdir(directory):  # not just vanished: could not be listed
                        self.unreadable.add(directory)
                    continue
                self.unreadable.discard(directory)
                replaced = True
                changed = changed or rec is None or not _same_content(rec, fresh)
                rec = fresh
            seen[directory] = rec
            stack.extend(rec.subdirs)
        prefix = start + os.sep
        stale = [
            d for d in records if d not in seen and (d == start or d.startswith(prefix))
        ]
        if replaced or stale:
            records.update(seen)
            for directory in stale:
                del records[directory]
            self.unreadable.difference_update(stale)
        if changed or stale:
            self._bump(root)

    def _flush_visited(self, roots: Iterable[str]) -> None:
        """Rescan the subtrees of directories visited / targeted since the last seek."""
        dirty, self.visited = self.visited, set()
        bases = {root: (root, fs.realpath(root)) for root in roots if root in self.dirs}
        for directory in dirty:
            for root, spellings in bases.items():
                start = self._locate(root, spellings, directory)
                if start:
                    self._refresh(root, start)
                    break

    def _locate(
        self, root: str, spellings: tuple[str, str], directory: str
    ) -> str | None:
        """Nearest cached ancestor-or-self of `directory`, spelled like `root` does."""
        for base in spellings:
            if directory == base or directory.startswith(base + os.sep):
                directory = root + directory[len(base) :]
                break
        else:
            return None
        records = self.dirs[root]
        while directory not in records:
            parent = fs.dirname(directory)
            if parent == directory or len(parent) < len(root):
                return None
            directory = parent
        return directory

    def _prefill(self, roots: Iterable[str]) -> None:
        """Full (re)build; fd in parallel when available, scandir walk otherwise."""
        wanted = []
        for root in roots:
            if fs.isdir(root):
                wanted.append(root)
            elif self.dirs.pop(root, None) is not None:
                self._bump(root)
        if not wanted:
            return
        since = time.time_ns()
        listings = self._fd(wanted)
        for root in wanted:
            records = None
            self.unreadable = {d for d in self.unreadable if not d.startswith(root)}
            if listings is not None:
                records = self._from_listing(root, *listings[root], since)
            if records is None:
                self.dirs.pop(root, None)
                self._refresh(root)
            else:
                self.dirs[root] = records
                self._bump(root)

    @staticmethod
    def _fd(
        roots: list[str],
    ) -> dict[str, tuple[list[str], list[str], list[str]]] | None:
        base = ["fd", "--absolute-path", "--print0", "--hidden", "--no-ignore"]

        def run(job: tuple[str, str | None]) -> list[str]:
            root, kind = job
            args = base + (["--type", kind] if kind else []) + [".", root]
            result = subprocess.run(args, stdout=subprocess.PIPE, check=False)
            if (
                result.returncode != 0
            ):  # partial output would silently lose results: walk instead
                raise OSError(f"fd failed on {root}")
            # fd prints directories with a trailing "/"; normalise so dirname() works
            return [
                os.fsdecode(raw).rstrip("/")
                for raw in result.stdout.split(b"\0")
                if raw
            ]

        jobs = [(root, kind) for root in roots for kind in (None, "d", "l")]
        try:
            with ThreadPoolExecutor(min(len(jobs), 6)) as pool:
                out = list(pool.map(run, jobs))
        except (OSError, subprocess.SubprocessError):
            return None
        return {
            root: (out[3 * i], out[3 * i + 1], out[3 * i + 2])
            for i, root in enumerate(roots)
        }

    def _from_listing(
        self,
        root: str,
        everything: list[str],
        dirs: list[str],
        links: list[str],
        since: int,
    ) -> dict[str, _Dir] | None:
        by_parent: dict[str, list[str]] = {}
        for path in everything:
            by_parent.setdefault(fs.dirname(path), []).append(path)
        if everything and root not in by_parent:
            return None  # fd printed paths not under `root` (resolved symlink?); walk instead
        dirset = set(dirs)
        targets = {path: _safe_readlink(path) or "" for path in links}
        records: dict[str, _Dir] = {}
        stack = [root]
        while stack:
            directory = stack.pop()
            try:
                mtime = os.stat(directory).st_mtime_ns
            except OSError:
                continue
            items = [
                (path, path in dirset, targets.get(path))
                for path in by_parent.get(directory, ())
            ]
            rec = _make_rec(directory, root, mtime, items, since, self.config)
            records[directory] = rec
            stack.extend(rec.subdirs)
            if not os.access(directory, os.R_OK | os.X_OK):
                self.unreadable.add(directory)
        return records

    def touch(self, paths: Iterable[str]) -> None:
        """Entries inside these paths' directories changed: re-read just those directories."""
        with self.lock:
            for directory in {fs.dirname(path) for path in paths}:
                for root, records in self.dirs.items():
                    if directory in records:
                        rec = _scan_dir(directory, root, config=self.config)
                        if rec is not None:
                            records[directory] = rec
                            self._bump(root)
                        break


def _under_roots(path: str, roots: Sequence[str]) -> bool:
    """Is `path` inside a configured root, by its own or its resolved spelling?"""
    for form in {path, _norm(path)}:
        for root in roots:
            for base in {root, fs.realpath(root)}:
                if form == base or form.startswith(base + os.sep):
                    return True
    return False


def _vd_root(path: str, roots: Sequence[str]) -> str | None:
    """Resolved configured root containing `path`, if any."""
    path = fs.realpath(path)
    for root in roots:
        root = fs.realpath(root)
        if path == root or path.startswith(root + os.sep):
            return root
    return None


class _Hit(NamedTuple):
    link: str  # symlink under the VD roots
    subject: str  # normalized subject path (or directory tree) its chain passes through
    rest: str  # path below `subject` when that is a directory tree, else ""
    direct: bool  # the link's first hop already is that place: only such links need re-pointing


def _match(link: str, subjects: set[str], trees: list[str]) -> _Hit | None:
    for index, hop in enumerate(_hops(link)):
        if hop in subjects:
            return _Hit(link, hop, "", index == 0)
        for tree in trees:
            if hop.startswith(tree + os.sep):
                return _Hit(link, tree, hop[len(tree) :], index == 0)
    return None


def find_hits(
    paths: Sequence[str],
    roots: Sequence[str],
    cache: _Cache,
    wait: float | None = None,
    dashboards: bool = False,
    link_roots: Sequence[str] | None = None,
    config=C,
) -> list[_Hit] | None:
    """Symlinks under the VD roots whose chain passes through any of `paths`.

    `paths` may be files, symlinks (then only links going *through* that symlink count, not
    its siblings) or directories (links into anything inside). Candidates come from the shared
    name index, chased through link-to-link chains by name, then verified hop by hop. The cache
    is mtime-validated first, so links created since the last scan are seen.
    `dashboards=True` also looks into DASHBOARD_ROOT (generated links; used when re-pointing).
    Returns None when the cache lock stays busy for `wait` seconds (warm-up still running).
    """
    subjects = {_norm(path) for path in paths}
    trees = (
        [s for s in subjects if fs.isdir(s) and not fs.islink(s)]
        if config.DELETE_SCANS_DIRS
        else []
    )
    pending = {fs.basename(path.rstrip("/")) for path in paths}
    done: set[str] = set()
    found: dict[str, None] = {}
    if not cache.lock.acquire(timeout=-1 if wait is None else wait):
        return None
    try:
        roots = (
            tuple(link_roots) if dashboards and link_roots is not None else tuple(roots)
        )
        index = cache.ensure(roots, "validate", "links").index
        while pending:
            name = pending.pop()
            done.add(name)
            for link in index.names.get(name, ()):
                if link in index.links and link not in found:
                    found[link] = None
                    base = fs.basename(link)
                    if base not in done:
                        pending.add(base)
        if trees:  # a link into a directory needn't share any name with it
            found.update(dict.fromkeys(sorted(index.links)))
    finally:
        cache.lock.release()
    hits = (_match(link, subjects, trees) for link in found)
    return [hit for hit in hits if hit]


def find_backlinks(
    paths: Sequence[str], roots: Sequence[str], cache: _Cache
) -> list[str]:
    return [hit.link for hit in find_hits(paths, roots, cache) or []]


def _drop_moving(hits: list[_Hit], paths: Sequence[str]) -> list[_Hit]:
    """Links that travel with (or die with) the selection are not 'pointing back' at it."""
    moving = [_norm(path) for path in paths]
    return [
        hit
        for hit in hits
        if not any(
            _norm(hit.link) == m or _norm(hit.link).startswith(m + os.sep)
            for m in moving
        )
    ]


def make_dashboard(
    matches: Sequence[str], dest: str, cache: _Cache, track: bool = True
) -> str:
    """Populate `dest` with one symlink per match (dropping stale symlinks) and cd there
    (track=False: do not remember the sources as visited, which costs a realpath per match)."""
    os.makedirs(dest, exist_ok=True)
    wanted: dict[str, str] = {}
    for source in matches:
        name = source.lstrip("/").replace("/", "⁄")
        if len(os.fsencode(name)) > 255:
            digest = hashlib.sha1(os.fsencode(source)).hexdigest()[:8]
            name = f"{name[-100:]}~{digest}"
        wanted[name] = source
    with os.scandir(dest) as it:
        stale = [e.path for e in it if e.is_symlink() and e.name not in wanted]
    for path in stale:
        os.unlink(path)
    for name, source in wanted.items():
        link = fs.join(dest, name)
        if not fs.lexists(link):
            os.symlink(source, link)
    for source in matches if track else ():
        cache.visited.add(fs.dirname(source))
        cache.visited.add(fs.dirname(fs.realpath(source)))
    return dest
