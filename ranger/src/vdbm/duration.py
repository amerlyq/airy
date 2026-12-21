"""Media-duration normalization and grouping used by VD sorting and comparison."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from stat import S_ISREG


def followed_file_stat(file_obj):
    """Reuse an item's followed-path stat only when it describes a regular file."""
    result = getattr(file_obj, "stat", None)
    return result if result is not None and S_ISREG(result.st_mode) else None


def positive_duration(path: str, stat_result, probe: Callable) -> int:
    """Map zero-duration media to 1; retain -1 for non-media and positive milliseconds."""
    milliseconds = probe(path, stat_result)
    return milliseconds if milliseconds > 0 or milliseconds < 0 else 1


def group_by_duration(
    files: Iterable,
    durations: Mapping[str, tuple],
    tolerance: int = 500,
) -> list[list]:
    """Group entries by adjacent duration deltas, preserving path as deterministic tie-breaker."""
    by_path = {file.path: file for file in files if not file.is_directory}
    rows = sorted(
        (max(result[0], 1), path, by_path[path])
        for path, result in durations.items()
        if result and path in by_path
    )
    groups: list[list[tuple[int, object]]] = []
    for milliseconds, _, file in rows:
        if not groups or milliseconds - groups[-1][-1][0] > tolerance:
            groups.append([])
        groups[-1].append((milliseconds, file))
    return [[file for _, file in group] for group in groups]


def paired_paths(
    files: Iterable,
    lookup_many: Callable[[Iterable[str]], Mapping[str, tuple]],
    tolerance: int = 500,
) -> set[str]:
    """Return paths participating in a neighboring-duration group larger than one."""
    files = tuple(file for file in files if not file.is_directory)
    paths = list(dict.fromkeys(file.path for file in files))
    durations = lookup_many(paths)
    return {
        file.path
        for group in group_by_duration(files, durations, tolerance)
        if len(group) > 1
        for file in group
    }


def attached_to_paired_origin(
    entry,
    candidates: Iterable,
    clip_source: Callable,
    is_paired: Callable,
) -> bool:
    """Whether a named clip corresponds to a source file that belongs to a duration pair."""
    source = clip_source(entry)
    if source is None:
        return False
    for candidate in candidates:
        if (
            not candidate.is_directory
            and clip_source(candidate) is None
            and os.path.splitext(candidate.basename)[0].casefold() == source
            and is_paired(candidate)
        ):
            return True
    return False
