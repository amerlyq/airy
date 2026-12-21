"""Filesystem-only recursive size scanning, cache policy, and entry selection for VD data."""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass

MODES = ("file", "all", "video")
DEFAULT_EXTENSIONS = (".mp4",)
DEFAULT_CODEC_SPEC = (frozenset({"av1"}), frozenset())
DEFAULT_TRUST_SECONDS = 24 * 3600


class Cancel(Exception):
    """Internal signal used to stop a long directory walk cooperatively."""


# ── codec spec ────────────────────────────────────────────────────────────────


def parse_codec_spec(specification: str) -> tuple[frozenset[str], frozenset[str]]:
    positive, negative = set(), set()
    for token in specification.lower().split(","):
        token = token.strip()
        if token:
            (negative if token.startswith("!") else positive).add(token.lstrip("!"))
    return frozenset(positive), frozenset(negative)


def matches_codec(codec: str, spec: tuple[frozenset[str], frozenset[str]]) -> bool:
    positive, negative = spec
    codec = codec.lower()
    return bool(codec) and (not positive or codec in positive) and codec not in negative


def codec_label(spec: tuple[frozenset[str], frozenset[str]]) -> str:
    positive, negative = spec
    parts = []
    if positive:
        parts.append("*" + ",".join(sorted(positive)))
    if negative:
        parts.append("!" + ",".join(sorted(negative)))
    return ",".join(parts)


# ── walk ──────────────────────────────────────────────────────────────────────


class TreeSizeScanner:
    """Walk a filesystem tree with injected media probes and directory-cache storage."""

    def __init__(
        self,
        *,
        probe_lookup: Callable,
        probe_many: Callable,
        dir_get: Callable,
        dir_put: Callable,
        extensions: tuple[str, ...],
        codec_spec: tuple[frozenset[str], frozenset[str]],
        trust_seconds: float,
        fresh: bool = False,
    ) -> None:
        self.probe_lookup = probe_lookup
        self.probe_many = probe_many
        self.dir_get = dir_get
        self.dir_put = dir_put
        self.extensions = extensions
        self.codec_spec = codec_spec
        self.trust_seconds = trust_seconds
        self.fresh = fresh
        self.dir_hits = 0
        self.dir_scans = 0

    def _video_format(self, path, stat_result):
        result, _ = self.probe_lookup(path, stat_result)
        return result[1].partition(" / ")[0] if result else ""

    def _readdir(self, path, need_files, previous, cancelled):
        """One directory's own entries; count regular files only when requested."""
        subdirs, links, video_names = [], [], []
        count = size = scanned = 0
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    scanned += 1
                    if (
                        not scanned & 255
                        and cancelled is not None
                        and cancelled.is_set()
                    ):
                        raise Cancel
                    try:
                        if entry.is_symlink():  # d_type: no syscall
                            links.append(entry.name)
                        elif entry.is_dir(follow_symlinks=False):
                            subdirs.append(entry.name)
                        elif entry.is_file(follow_symlinks=False):
                            name = entry.name
                            if name.lower().endswith(self.extensions):
                                video_names.append(name)
                            if need_files:
                                count += 1
                                size += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            pass
        if need_files:
            file_totals, file_time = (count, size), time.time()
        else:  # video pass: keep an earlier (still same-mtime) total
            file_totals, file_time = (
                (previous["f"], previous["ft"]) if previous else (None, 0)
            )
        return {
            "s": tuple(subdirs),
            "l": tuple(links),
            "v": (self.extensions, tuple(video_names)),
            "f": file_totals,
            "ft": file_time,
        }

    def _directory(self, path, stat_result, mode, cancelled):
        """Cached facts about one directory, valid while its mtime is unchanged."""
        inode, modified = stat_result.st_ino, stat_result.st_mtime_ns
        previous = None
        if not self.fresh:
            cached = self.dir_get(inode)
            if cached is not None and cached[0] == modified:
                previous = cached[1]
        need_files = mode != "video"
        if (
            previous is not None
            and previous["v"][0] == self.extensions
            and (
                not need_files
                or (
                    previous["f"] is not None
                    and time.time() - previous["ft"] < self.trust_seconds
                )
            )
        ):
            self.dir_hits += 1
            return previous
        self.dir_scans += 1
        result = self._readdir(path, need_files, previous, cancelled)
        self.dir_put(inode, modified, result)
        return result

    def _leaf(self, path, mode, stat_result):
        if mode == "video" and not matches_codec(
            self._video_format(path, stat_result), self.codec_spec
        ):
            return 0, 0
        return 1, stat_result.st_size

    def _scan(self, path, mode, seen, cancelled=None, stat_result=None):
        """Return (file count, bytes) for a directory tree."""
        if cancelled is not None and cancelled.is_set():
            return 0, 0
        try:
            if stat_result is None:
                stat_result = os.stat(path)
            entries = self._directory(path, stat_result, mode, cancelled)
        except OSError:
            return 0, 0
        if mode == "video":
            count = size = 0
            media = []
            for index, name in enumerate(entries["v"][1]):
                if not index & 255 and cancelled is not None and cancelled.is_set():
                    raise Cancel
                media_path = path + "/" + name
                try:
                    file_stat = os.lstat(media_path)
                except OSError:
                    continue
                if stat.S_ISREG(file_stat.st_mode):
                    media.append((media_path, file_stat))
            results = self.probe_many([media_path for media_path, _ in media])
            for media_path, file_stat in media:
                result = results.get(media_path)
                codec = result[1].partition(" / ")[0] if result else ""
                if matches_codec(codec, self.codec_spec):
                    count += 1
                    size += file_stat.st_size
        else:
            count, size = entries["f"]
        for index, name in enumerate(entries["s"]):
            if not index & 255 and cancelled is not None and cancelled.is_set():
                raise Cancel
            child_path = path + "/" + name
            try:
                child_stat = os.stat(child_path)
            except OSError:
                continue
            key = (child_stat.st_dev, child_stat.st_ino)
            if key in seen:
                continue
            seen.add(key)
            child_count, child_size = self._scan(
                child_path, mode, seen, cancelled, child_stat
            )
            count += child_count
            size += child_size
        if mode == "all":  # symlinks: re-stat every time (targets live elsewhere)
            for index, name in enumerate(entries["l"]):
                if not index & 255 and cancelled is not None and cancelled.is_set():
                    raise Cancel
                link_path = path + "/" + name
                try:
                    link_stat = os.stat(link_path)
                except OSError:  # broken: counted once with the link's own size
                    try:
                        count += 1
                        size += os.lstat(link_path).st_size
                    except OSError:
                        pass
                    continue
                if stat.S_ISDIR(link_stat.st_mode):
                    key = (link_stat.st_dev, link_stat.st_ino)
                    if key in seen:
                        continue
                    seen.add(key)
                    child_count, child_size = self._scan(
                        link_path, mode, seen, cancelled, link_stat
                    )
                else:
                    child_count, child_size = 1, link_stat.st_size
                count += child_count
                size += child_size
        return count, size

    def tree(self, path, mode, parallel=False, cancelled=None):
        """Top-level handling; symlinked directories descend in every mode."""
        try:
            link_stat = os.lstat(path)
            is_link = stat.S_ISLNK(link_stat.st_mode)
            try:
                path_stat = os.stat(path) if is_link else link_stat
            except OSError:
                return (1, link_stat.st_size) if mode == "all" else (0, 0)
            if stat.S_ISDIR(path_stat.st_mode):
                return self._scan(
                    path,
                    mode,
                    {(path_stat.st_dev, path_stat.st_ino)},
                    cancelled,
                    path_stat,
                )
            if (is_link and mode != "all") or not stat.S_ISREG(path_stat.st_mode):
                return 0, 0
            if mode == "video" and not path.lower().endswith(self.extensions):
                return 0, 0
            return self._leaf(path, mode, path_stat)
        except (OSError, Cancel):
            return 0, 0


class TreeSizeService:
    """Own VDBM size policy, result caches, and scanner metrics outside the UI adapter.

    Probe and directory-cache functions are ports supplied by the adapter. Keeping cache
    invalidation and scan accounting here lets a CLI or another file manager reuse the same
    traversal without importing file-manager classes.
    """

    def __init__(
        self,
        *,
        probe_lookup: Callable,
        probe_many: Callable,
        dir_get: Callable,
        dir_put: Callable,
        extensions: tuple[str, ...] = DEFAULT_EXTENSIONS,
        codec_spec: tuple[frozenset[str], frozenset[str]] = DEFAULT_CODEC_SPEC,
        trust_seconds: float = DEFAULT_TRUST_SECONDS,
    ) -> None:
        self.probe_lookup = probe_lookup
        self.probe_many = probe_many
        self.dir_get = dir_get
        self.dir_put = dir_put
        self.extensions = extensions
        self.codec_spec = codec_spec
        self.trust_seconds = trust_seconds
        self.fresh = False
        self.values = {mode: {} for mode in MODES}
        self.dir_hits = 0
        self.dir_scans = 0

    def reset_metrics(self) -> None:
        self.dir_hits = 0
        self.dir_scans = 0

    def set_codec_spec(self, specification: str) -> bool:
        """Set video matching and invalidate video results only when policy changes."""
        parsed = parse_codec_spec(specification)
        if parsed == self.codec_spec:
            return False
        self.codec_spec = parsed
        self.values["video"].clear()
        return True

    def tree(self, path, mode, parallel=False, cancelled=None):
        if mode not in MODES:
            raise ValueError(f"unknown tree-size mode: {mode}")
        scanner = TreeSizeScanner(
            probe_lookup=self.probe_lookup,
            probe_many=self.probe_many,
            dir_get=self.dir_get,
            dir_put=self.dir_put,
            extensions=self.extensions,
            codec_spec=self.codec_spec,
            trust_seconds=self.trust_seconds,
            fresh=self.fresh,
        )
        result = scanner.tree(path, mode, parallel, cancelled)
        self.dir_hits += scanner.dir_hits
        self.dir_scans += scanner.dir_scans
        return result

    def get(self, path, mode):
        result = self.values[mode].get(path)
        if result is None:
            result = self.values[mode][path] = self.tree(path, mode)
        return result

    def cached(self, path, mode):
        """Return a computed result without starting a new filesystem walk."""
        return self.values[mode].get(path)


class SizeFilter:
    """VDBM size filter over a file-manager-neutral entry protocol.

    Entries need only expose ``path`` and ``is_directory``; the size service remains injected.
    """

    def __init__(
        self,
        mode: str,
        hide_empty: bool,
        size_for: Callable,
        cached_size: Callable | None = None,
    ) -> None:
        self.mode = mode
        self.hide_empty = hide_empty
        self.size_for = size_for
        self.cached_size = cached_size

    def __call__(self, entry) -> bool:
        if entry.is_directory:
            if not self.hide_empty:
                return True
            result = (
                self.cached_size(entry.path, self.mode)
                if self.cached_size is not None
                else None
            )
            return result is None or result[0] > 0
        if self.mode == "video":
            return self.size_for(entry.path, "video")[0] > 0
        return True

    def __str__(self) -> str:
        return f"<Filter: dc{self.mode}>"

    def decompose(self):
        return [self]


@dataclass(frozen=True)
class SizeSelection:
    directories: list
    files: list

    @property
    def entries(self) -> list:
        return self.directories + self.files


def select_size_entries(
    visible: Iterable,
    selected: Iterable,
    cursor_entry,
    *,
    marked: bool,
    cursor: bool,
    refresh_view: bool,
) -> SizeSelection:
    """Choose visible/selected/cursor entries and work units for a command adapter."""
    visible_items = list(visible)
    selected_items = list(selected)
    base = selected_items or visible_items
    items = (
        base
        if marked
        else ([cursor_entry] if cursor_entry else base)
        if cursor
        else base
    )
    directories = [entry for entry in items if entry.is_directory]
    file_source = base if refresh_view else items
    files = [entry for entry in file_source if not entry.is_directory]
    return SizeSelection(directories, files)
