"""Ranger adapters for VD symlink search, monitoring, and guarded file operations."""

# ruff: noqa: F401 -- conditional imports become public names through __all__.

from __future__ import annotations

import logging

_LOG = logging.getLogger("ranger.vdlinks")

try:
    from vdbm import config as vdconf
except Exception:
    vdconf = None
    _LOG.exception("VD settings unavailable; link features disabled")

try:
    from . import util
except Exception:
    util = None
    _LOG.exception("VD utility adapter unavailable; dependent link features disabled")

try:
    from . import symlink
except Exception:
    symlink = None
    _LOG.exception("VD symlink search adapter unavailable; search feature disabled")

if symlink is not None:
    from .symlink import vdsym

    vdsym_module = symlink
    __all__ = ["vdsym", "vdsym_module"]
else:
    __all__ = []

if symlink is not None and util is not None:
    try:
        from . import dangling
    except Exception:
        dangling = None
        _LOG.exception("VD dangling-link adapter unavailable; monitoring disabled")
    else:
        from .dangling import dangling as _dangling_command

        __all__.extend(("dangling", "_dangling_command"))
else:
    dangling = None

if symlink is not None and util is not None and dangling is not None:
    try:
        from . import guard
    except Exception:
        guard = None
        _LOG.exception("VD guarded-operation adapter unavailable; guards disabled")
    else:
        from .guard import delete, rename, trash

        __all__.extend(("delete", "guard", "rename", "trash"))
else:
    guard = None

vdutil = util
vddangling = dangling
vdguard = guard
__all__.extend(("vdconf", "vddangling", "vdguard", "vdutil"))
