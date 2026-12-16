"""Filesystem core for merging directory trees without duplicate file contents."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MergeCounts:
    unique_moved: int
    identical_removed: int
    conflicts_suffixed: int


def supports_path_move() -> bool:
    """Whether this interpreter has the metadata-preserving pathlib move/copy API."""
    return hasattr(Path, "move") and hasattr(Path, "copy")


def files_identical(first: Path, second: Path, bufsize: int = 8192) -> bool:
    """Compare bytes in bounded chunks; size mismatch avoids opening either file."""
    try:
        if first.stat().st_size != second.stat().st_size:
            return False
    except OSError:
        return False
    with first.open("rb") as left, second.open("rb") as right:
        while True:
            left_chunk = left.read(bufsize)
            right_chunk = right.read(bufsize)
            if left_chunk != right_chunk:
                return False
            if not left_chunk:
                return True


def prune_empty_dirs(root: Path) -> None:
    """Remove empty subdirectories bottom-up while retaining ``root`` itself."""
    for dirpath, _, _ in os.walk(root, topdown=False):
        if dirpath != str(root) and not os.listdir(dirpath):
            os.rmdir(dirpath)


def merge_directories(source: Path, destination: Path) -> MergeCounts:
    """Move unique files, remove byte-identical duplicates, suffix conflicts, then prune."""
    if not supports_path_move():
        raise RuntimeError("directory merge requires pathlib.Path.move() and copy()")

    # Three phases: unique names move first, identical bytes are removed second,
    # and same-name/different-content files receive stable suffixes last.
    unique_moved = 0
    identical_removed = 0
    conflicts_suffixed = 0
    remaining = []

    # Snapshot before moving so traversal never sees destinations created mid-walk.
    source_files = sorted(source.rglob("*"))
    source_files = [
        path for path in source_files if path.is_file(follow_symlinks=False)
    ]
    for source_file in source_files:
        relative = source_file.relative_to(source)
        destination_file = destination / relative
        if not destination_file.exists():
            destination_file.parent.mkdir(parents=True, exist_ok=True)
            source_file.move(destination_file)
            unique_moved += 1
        else:
            remaining.append((source_file, relative))

    conflicts = []
    for source_file, relative in remaining:
        destination_file = destination / relative
        if destination_file.is_file() and files_identical(
            source_file, destination_file
        ):
            source_file.unlink()
            identical_removed += 1
        else:
            conflicts.append((source_file, relative))

    for source_file, relative in conflicts:
        destination_file = destination / relative
        destination_file.parent.mkdir(parents=True, exist_ok=True)
        suffixed = destination_file.parent / (destination_file.name + "_")
        if not suffixed.exists():
            source_file.move(suffixed)
            if destination_file.exists():
                alternative = destination_file.parent / (destination_file.name + "_1")
                if not alternative.exists():
                    destination_file.rename(alternative)
            conflicts_suffixed += 1
            continue

        index = 1
        while True:
            candidate = destination_file.parent / f"{destination_file.name}_{index}"
            if not candidate.exists():
                break
            index += 1
        source_file.move(candidate)
        conflicts_suffixed += 1

    prune_empty_dirs(source)
    return MergeCounts(unique_moved, identical_removed, conflicts_suffixed)
