"""Small pure utilities shared by unrelated file-manager integrations."""

from __future__ import annotations

import os
from collections.abc import Iterable
from os import path as fs
from typing import TypeAlias

CompletionResult: TypeAlias = str | Iterable[str] | None


# NOTE: jump to next day only at 7:00AM
def today_date(delta: int = 7) -> str:
    import datetime

    return (
        datetime.datetime.now(datetime.timezone.utc).astimezone()
        - datetime.timedelta(hours=delta)
    ).strftime("%Y-%m-%d")


def runtime_file(
    application: str,
    name: str,
    *,
    runtime_dir: str | None = None,
    override_dir: str | None = None,
) -> str:
    """Return a per-application runtime file path, creating its parent directory."""
    root = override_dir or fs.join(
        runtime_dir or os.environ.get("XDG_RUNTIME_DIR") or "/tmp", application
    )
    os.makedirs(root, exist_ok=True)
    return fs.join(root, name)
