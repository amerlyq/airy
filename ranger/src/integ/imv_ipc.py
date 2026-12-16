"""Image classification and imv Unix-socket IPC, independent of Ranger UI state."""

from __future__ import annotations

import mimetypes
import os
import shlex
import socket
import stat
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

IPC_TIMEOUT = 0.15
IPC_MAX_BYTES = 1023
SOCKET_GLOB = "imv-*.sock"
ANIM_PROBE_BYTES = 40


def _looks_like_image(path: str) -> bool:
    mime, _ = mimetypes.guess_type(path)
    return bool(mime and mime.startswith("image/")) or Path(path).suffix.lower() in {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".avif",
        ".heic",
        ".heif",
        ".tif",
        ".tiff",
        ".bmp",
        ".svg",
        ".qoi",
        ".jxl",
    }


@lru_cache(maxsize=65536)
def _is_animated_webp(path: str, mtime_ns: int) -> bool:
    """imv can't load animated webp and silently drops it from its list.

    WHY: cache key has mtime so a rewritten file is re-probed; only 40 bytes read.
    DEBUG: unreadable file => False (treated as showable; imv count check will flag it).
    """
    try:
        with open(path, "rb") as f:
            return b"ANIM" in f.read(ANIM_PROBE_BYTES)
    except OSError:
        return False


def imv_can_show(entry, skip_animated: bool = True, min_size: int = 500_000) -> bool:
    """Playlist membership == what imv will really keep in its own list.

    INVARIANT: ranger index N in playlist <=> imv index N; any file imv skips
      MUST be excluded here, else goto/back-sync shift by one and self-oscillate.
    EXTEND: add other imv-unloadable formats here (single place).
    """
    if entry.is_directory or not _looks_like_image(entry.path):
        return False
    if skip_animated and entry.path.lower().endswith(".webp"):
        stat_ = entry.stat
        # WHY: size gate first -- stat is already loaded by ranger, the probe opens a file
        if stat_ and stat_.st_size > min_size:
            return not _is_animated_webp(entry.path, stat_.st_mtime_ns)
    return True


class SocketInfo(NamedTuple):
    path: str
    device: int
    inode: int
    modified_ns: int


def _sockets() -> set[SocketInfo]:
    """Socket identity includes inode/mtime so a reused PID can be tracked again."""
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    found = set()
    try:
        for path in Path(runtime).glob(SOCKET_GLOB):
            try:
                info = path.stat()
            except OSError:
                continue  # imv may exit during discovery
            if stat.S_ISSOCK(info.st_mode):
                found.add(
                    SocketInfo(str(path), info.st_dev, info.st_ino, info.st_mtime_ns)
                )
    except OSError:
        pass
    return found


def send_command(
    sock_path: str,
    command: str,
    timeout: float = IPC_TIMEOUT,
    max_bytes: int = IPC_MAX_BYTES,
) -> bool:
    """Wait for server EOF after half-close: prior commands are now enqueued."""
    payload = os.fsencode(command) + b"\n"
    if b"\0" in payload or len(payload) > max_bytes:
        raise ValueError("imv command exceeds IPC limit or contains NUL")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(timeout)
            connection.connect(sock_path)
            connection.sendall(payload)
            connection.shutdown(socket.SHUT_WR)
            while connection.recv(4096):
                pass
        return True
    except OSError:
        return False


class Snapshot(NamedTuple):
    path: str
    index: int
    count: int


def snapshot(
    sock: str, send_command=None, timeout: float = IPC_TIMEOUT
) -> Snapshot | None:
    sender = send_command or globals()["send_command"]
    # A private directory prevents late execs from recreating an unlinked file
    # after timeout. NUL framing preserves newlines and whitespace in filenames.
    with tempfile.TemporaryDirectory(prefix="ranger-imv-") as directory:
        result = Path(directory) / "selection"
        command = (
            "exec printf '%s\\0%s\\0%s\\0' "
            '"$imv_current_file" "$imv_current_index" "$imv_file_count" > '
            + shlex.quote(str(result))
        )
        if not sender(sock, command):
            return None
        deadline = time.monotonic() + timeout
        while True:
            try:
                data = result.read_bytes()
            except FileNotFoundError:
                data = b""
            if data.endswith(b"\0") and data.count(b"\0") == 3:
                path, index, count, _ = data.split(b"\0")
                try:
                    return Snapshot(os.fsdecode(path), int(index), int(count))
                except ValueError:
                    return None
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.005)


def open_commands(paths: tuple[str, ...], max_bytes: int = IPC_MAX_BYTES) -> list[str]:
    """Quote before chunking; never split a path across imv commands."""
    commands = []
    command = "open"
    for path in paths:
        argument = " " + shlex.quote(path)
        if len(os.fsencode("open" + argument + "\n")) > max_bytes:
            raise ValueError(f"Path too long for imv IPC: {path}")
        if len(os.fsencode(command + argument + "\n")) > max_bytes:
            commands.append(command)
            command = "open"
        command += argument
    if command != "open":
        commands.append(command)
    return commands
