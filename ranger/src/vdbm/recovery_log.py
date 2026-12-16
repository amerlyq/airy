"""Filesystem recovery-log persistence for VD operations."""

from __future__ import annotations

import os
import time
from collections.abc import Iterable


def append_recovery_log(
    path: str, operation: str, records: Iterable[str], rotate_bytes: int = 2_000_000
) -> None:
    """Append operation details, rotating the previous log before it exceeds the size limit."""
    try:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > rotate_bytes:
            os.replace(path, path + ".1")
        with open(path, "a", encoding="utf-8", errors="surrogateescape") as handle:
            handle.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {operation}\n")
            for record in records:
                handle.write(f"  {record}\n")
    except OSError as error:
        raise OSError(f"cannot append recovery log {path}: {error}") from error


__all__ = ("append_recovery_log",)
