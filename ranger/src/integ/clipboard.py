"""Clipboard subprocess calls used by file-manager adapters and shared tools.

WHY xci/xco: user-defined wrappers abstract away clipboard backends such as xclip, xsel,
wl-copy, pbcopy, OSC-52, or SSH forwarding. Adapters keep their own error and UI policy.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable


def read_text(
    runner: Callable = subprocess.run, *, check: bool = True, text: bool = False
) -> str:
    """Read text from the configured ``xco`` clipboard wrapper."""
    options = {"args": ["xco"], "check": check, "stdout": subprocess.PIPE}
    if text:
        options["text"] = True
    result = runner(**options)
    output = result.stdout if text else result.stdout.decode()
    return output.rstrip(os.linesep)


def write_text(
    value: str | bytes,
    runner: Callable = subprocess.run,
    *,
    check: bool = True,
    text: bool = False,
    discard_output: bool = False,
) -> str:
    """Write text or bytes to the configured ``xci`` clipboard wrapper."""
    options = {
        "args": ["xci"],
        "input": value,
        "stdout": subprocess.DEVNULL if discard_output else None,
        "check": check,
    }
    if text:
        options["text"] = True
    runner(**options)
    return ""


def copy_text_with_status(value: str, runner: Callable = subprocess.run) -> bool:
    """Copy text and report process/OS failure without selecting a UI policy."""
    try:
        result = runner(
            args=["xci"], input=value, text=True, capture_output=True, check=False
        )
    except OSError:
        return False
    return result.returncode == 0


def read_bytes(runner: Callable = subprocess.run) -> bytes:
    """Read raw bytes from the configured ``xco`` clipboard wrapper."""
    return runner(args=["xco"], capture_output=True, check=True).stdout


def write_bytes(value: bytes, popen: Callable = subprocess.Popen) -> None:
    """Pipe raw bytes into the configured ``xci`` wrapper and require success."""
    process = popen(["xci"], stdin=subprocess.PIPE)
    process.communicate(input=value)
    if process.returncode != 0:
        raise RuntimeError(f"xci (clipboard copy) failed, exit={process.returncode}")


__all__ = (
    "copy_text_with_status",
    "read_bytes",
    "read_text",
    "write_bytes",
    "write_text",
)
