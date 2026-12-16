"""Small Ranger-specific adapters shared by command plugins."""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from pathlib import Path
from re import Pattern
from typing import Protocol

try:
    from fmops.base_util import runtime_file
except ModuleNotFoundError as error:
    if error.name != "fmops":
        raise
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from fmops.base_util import runtime_file


def tmpfile(name: str) -> str:
    """Return a Ranger runtime file, honoring Ranger's override before XDG defaults."""
    return runtime_file(
        "ranger",
        name,
        runtime_dir=os.environ.get("XDG_RUNTIME_DIR"),
        override_dir=os.environ.get("RANGER_TMPDIR") or None,
    )


class DirectoryEntry(Protocol):
    """The Ranger file-object surface needed by recursive filters."""

    is_directory: bool


class FilterableDirectory(Protocol):
    """Ranger directory fields used by ``ag._filter`` and ``unfilter``."""

    filter: object | None
    temporary_filter: Pattern[str] | None
    files_all: Sequence[DirectoryEntry] | None

    def refilter(self) -> None: ...


__all__ = ("DirectoryEntry", "FilterableDirectory", "tmpfile")
