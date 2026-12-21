"""Ranger adapters for VD clip grouping, duration views, and cumulative sizes."""

# ruff: noqa: F401 -- conditional imports become public names through __all__.

from __future__ import annotations

import logging

_LOG = logging.getLogger("ranger.vdmedia")
try:
    from vdbm import vdprobe
except Exception:
    vdprobe = None
    _LOG.exception("VD media probe unavailable; probe-backed features disabled")

__all__ = ["vdprobe"]

try:
    from . import clips
except Exception:
    clips = None
    _LOG.exception("VD clip-grouping adapter unavailable; clip grouping disabled")
else:
    from .clips import clip_sorting, group_clips

    clip_grouping = clips
    __all__.extend(("clip_grouping", "clip_sorting", "clips", "group_clips"))

if clips is not None:
    try:
        from . import duration
    except Exception:
        duration = None
        _LOG.exception("VD duration adapter unavailable; duration views disabled")
    else:
        from .duration import view_duration

        vddur_sort_linemode = duration
        __all__.extend(("duration", "vddur_sort_linemode", "view_duration"))
else:
    duration = None

try:
    from . import size
except Exception:
    size = None
    _LOG.exception("VD cumulative-size adapter unavailable; size commands disabled")
else:
    from .size import dcsize

    vdsize_cumulative = size
    __all__.extend(("dcsize", "size", "vdsize_cumulative"))
