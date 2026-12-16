"""Ranger adapters; add this checkout's reusable core when it is present."""

from __future__ import annotations

import sys
from pathlib import Path

_CORE_SOURCE = Path(__file__).resolve().parents[1] / "src"
if _CORE_SOURCE.is_dir():
    _CORE_PATH = str(_CORE_SOURCE)
    # Ranger adds the config root to sys.path, but it does not add this checkout's src/.
    if _CORE_PATH not in sys.path:
        sys.path.insert(0, _CORE_PATH)
