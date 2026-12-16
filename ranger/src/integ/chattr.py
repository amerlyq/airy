"""Linux file-attribute command planning, without Ranger command or UI state."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence

CHATTR_FLAGS = frozenset("aAcCdDeijsStTu")
CHATTR_MODIFIERS = frozenset("+-=!")


def parse_chattr_spec(spec: str | None) -> tuple[str, str]:
    """Return modifier and flags, with the same validation order as the Ranger command."""
    if not spec or not spec[1:]:
        raise ValueError("Need xattr value: '+-=[...]'")
    modifier, flags = spec[0], spec[1:]
    if any(flag not in CHATTR_FLAGS for flag in flags):
        raise ValueError("Wrong xattr value")
    if modifier not in CHATTR_MODIFIERS:
        raise ValueError("Wrong xattr modifier")
    return modifier, flags


def chattr_command(modifier: str, flags: str, paths: Sequence[str]) -> list[str]:
    """Build one argv vector; paths remain separate so spaces and shell syntax are safe."""
    return ["chattr", modifier + flags, *paths]


def toggle_modes(flags: str, current: str) -> tuple[str, ...]:
    """Build per-flag add/remove modes from the current ``lsattr`` flag string."""
    return tuple(("-" if flag in current else "+") + flag for flag in flags)


def read_lsattr(path: str) -> str:
    """Read ``lsattr -d`` flags or raise ``NotImplementedError`` on unsupported output."""
    try:
        value = subprocess.check_output(["lsattr", "-d", path]).strip().split()[0]
    except (subprocess.CalledProcessError, IndexError) as error:
        raise NotImplementedError from error
    return value.decode("utf-8") if isinstance(value, bytes) else value


__all__ = (
    "CHATTR_FLAGS",
    "chattr_command",
    "parse_chattr_spec",
    "read_lsattr",
    "toggle_modes",
)
