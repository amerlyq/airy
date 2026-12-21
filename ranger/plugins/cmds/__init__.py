"""Ranger command adapters grouped under one plugin-loader entry point."""

# ruff: noqa: F401 -- conditional imports become public names through __all__.

from __future__ import annotations

import logging

_LOG = logging.getLogger("ranger.commands")
__all__ = []

try:
    from .actualee import actualee
except Exception:
    _LOG.exception("actualee command adapter unavailable; command disabled")
else:
    __all__.append("actualee")

try:
    from .ag import ag
except Exception:
    _LOG.exception("ag command adapter unavailable; command disabled")
else:
    __all__.append("ag")

try:
    from .avfs import avfs_left, avfs_right
except Exception:
    _LOG.exception("AVFS command adapters unavailable; commands disabled")
else:
    __all__.extend(("avfs_left", "avfs_right"))

try:
    from .cd import cd_gitroot, cd_realdir, cd_samedur, cd_samedur_ji, cd_shelldir, cda
except Exception:
    _LOG.exception("directory-jump command adapters unavailable; commands disabled")
else:
    __all__.extend(
        (
            "cd_gitroot",
            "cd_realdir",
            "cd_samedur",
            "cd_samedur_ji",
            "cd_shelldir",
            "cda",
        )
    )

try:
    from .cli import console, edit, mkdir, mkdircd, reload_rc, touch
except Exception:
    _LOG.exception(
        "console and file-creation command adapters unavailable; commands disabled"
    )
else:
    __all__.extend(("console", "edit", "mkdir", "mkdircd", "reload_rc", "touch"))

try:
    from .doc import doc
except Exception:
    _LOG.exception("doc command adapter unavailable; command disabled")
else:
    __all__.append("doc")

try:
    from .rename import nrenum, rename_clipboard
except Exception:
    _LOG.exception("rename command adapters unavailable; commands disabled")
else:
    __all__.extend(("nrenum", "rename_clipboard"))

try:
    from .view import flat_inode, sort_reset, toggle_preview_images, unfilter
except Exception:
    _LOG.exception("view-state command adapters unavailable; commands disabled")
else:
    __all__.extend(("flat_inode", "sort_reset", "toggle_preview_images", "unfilter"))

try:
    from .xfer import link_orig, mvsel, paste_flatlink, paste_relink
except Exception:
    _LOG.exception("transfer command adapters unavailable; commands disabled")
else:
    __all__.extend(("link_orig", "mvsel", "paste_flatlink", "paste_relink"))

__all__ = tuple(__all__)
