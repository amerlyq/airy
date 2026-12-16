"""Date strings shared by command adapters and other file-manager tools."""

from __future__ import annotations

import time
from collections.abc import MutableMapping


def add_date_macros(
    macros: MutableMapping[str, object], now: time.struct_time | None = None
) -> MutableMapping[str, object]:
    """Add Ranger's date spellings to an existing macro mapping and return it."""
    now = now or time.localtime()
    macros.update(
        {
            "dt": time.strftime("%Y%m%d", now),
            "dT": time.strftime("%Y-%m-%d", now),
            "dw": time.strftime("%Y-%m-%d-%a", now),
            "dW": time.strftime("%Y-%m-%d-%a-W%W", now),
            "date": time.strftime("%Y/%m/%d", now),
        }
    )
    return macros
