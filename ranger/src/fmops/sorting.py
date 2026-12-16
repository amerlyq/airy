"""Filename and filesystem sort keys shared by file-manager adapters."""

from __future__ import annotations

import ctypes
import os
import struct
from collections.abc import Callable

try:
    _libc = ctypes.CDLL("libc.so.6")
    statx = _libc.statx
    statx.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_char_p,
    ]
except (AttributeError, OSError):
    statx = None

_stat_buffer = ctypes.create_string_buffer(256)


def suffix_key(name: str, separator: str, longest: bool = False) -> str:
    """Return text after the first or last separator, or an empty string."""
    head, found, tail = (
        name.partition(separator) if longest else name.rpartition(separator)
    )
    return tail if found else ""


def reverse_name(name: str) -> str:
    return name[::-1]


def name_length(name: str) -> tuple[int, str]:
    return len(name), name


def change_time(path: str, lstat: Callable = os.lstat) -> float:
    """Descending key value for a path's link change time; deleted paths sort first."""
    try:
        return -(lstat(path).st_ctime or 1)
    except FileNotFoundError:
        return -9_999_999_999


def birth_time(
    path: str,
    fallback_mtime: float,
    statx_fn=None,
    output=None,
) -> float:
    """Read Linux statx birth time, falling back when libc/filesystem lacks support."""
    statx_fn = statx if statx_fn is None else statx_fn
    output = _stat_buffer if output is None else output
    if statx_fn is None:
        return fallback_mtime
    try:
        result = statx_fn(-100, os.fsencode(path), 0x100, 0x800, output)
    except (OSError, ValueError):
        return fallback_mtime
    if result != 0 or not struct.unpack_from("<I", output.raw, 0)[0] & 0x800:
        return fallback_mtime
    seconds, nanoseconds = struct.unpack_from("<qI", output.raw, 80)
    return seconds + nanoseconds * 1e-9


__all__ = ("birth_time", "change_time", "name_length", "reverse_name", "suffix_key")
