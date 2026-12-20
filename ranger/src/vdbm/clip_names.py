"""Clip-name classification and stable ordering, independent of Ranger sorting hooks."""

from __future__ import annotations

import os
import re
from collections.abc import Sequence

_TOKEN = r"(?:\d+m\d+s\d+|v\d+|prev\d+)"
# FIXME! _V32_RE = re.compile(r"(?:^|_)v32(?:_|$)")
CLIP_SUFFIX_PATTERN = _TOKEN + "(?:_" + _TOKEN + ")*"
# BUG:FIX: token must follow "_" -- else "x-hmv2", "w40uv489", "imv2" match "v2"/"v489"
#   and non-clips get clip decoration ("· "). Same boundary as find_clip_siblings; a bare "v2"
#   (no source stem before it) is not a clip either.
# ALT: bare `CLIP_SUFFIX_PATTERN + "$"` -- unanchored at the left, matches any trailing "v\d+".
CLIP_SUFFIX = re.compile(r"(?<=_)" + CLIP_SUFFIX_PATTERN + r"$")
_CLIP_SUFFIX = CLIP_SUFFIX_PATTERN


def find_clip_siblings(paths: Sequence[str]) -> list[str]:
    """Find same-directory clip siblings for selected source paths."""
    stems: dict[str, list[str]] = {}
    for path in paths:
        stems.setdefault(os.path.dirname(path), []).append(
            os.path.splitext(os.path.basename(path))[0]
        )
    selected = set(paths)
    found: list[str] = []
    for directory, group in stems.items():
        pattern = re.compile(
            f"(?:{'|'.join(map(re.escape, group))})_{_CLIP_SUFFIX}(?:\\..*)?", re.S
        )
        try:
            with os.scandir(directory) as entries:
                found.extend(
                    entry.path
                    for entry in entries
                    if entry.path not in selected and pattern.fullmatch(entry.name)
                )
        except OSError:
            continue
    return sorted(found)


def clip_key(entry) -> tuple[str, int, str]:
    """Return ``(source stem, clip flag, stable stem)`` for a file-like entry or basename."""
    basename = entry if isinstance(entry, str) else entry.basename
    stem = os.path.splitext(basename)[0]
    match = CLIP_SUFFIX.search(stem)
    if match:
        return stem[: match.start()].rstrip("_").casefold(), 1, stem.casefold()
    return stem.casefold(), 0, stem.casefold()


def clip_source(entry) -> str | None:
    source, is_clip, _ = clip_key(entry)
    return source if is_clip else None


def clip_has_tag(entry, tag: str) -> bool:
    """Whether a recognized clip suffix contains the given complete token."""
    basename = entry if isinstance(entry, str) else entry.basename
    stem = os.path.splitext(basename)[0]
    match = CLIP_SUFFIX.search(stem)
    return bool(match and tag in match.group().split("_"))


def grouped_order(files: list) -> list:
    """Keep directory order and source anchors; place each source's clips immediately after it."""
    ordered = list(enumerate(files))
    source_groups = {}
    for index, file in ordered:
        if not file.is_directory:
            source, _, _ = clip_key(file)
            source_groups.setdefault(source, []).append((index, file))
    anchors = {
        source: min(
            (index for index, file in members if not clip_key(file)[1]),
            default=min(index for index, _ in members),
        )
        for source, members in source_groups.items()
    }
    return [
        file
        for _, file in sorted(
            ordered,
            key=lambda row: (
                row[0] if row[1].is_directory else anchors[clip_key(row[1])[0]],
                0 if row[1].is_directory else clip_key(row[1])[1],
                row[0],
            ),
        )
    ]


__all__ = (
    "CLIP_SUFFIX_PATTERN",
    "clip_has_tag",
    "clip_key",
    "clip_source",
    "find_clip_siblings",
    "grouped_order",
)
