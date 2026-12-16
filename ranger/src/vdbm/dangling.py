"""Bounded filesystem checks used by the Ranger dangling-link monitor."""

from __future__ import annotations

import os
import queue
import re
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field


@dataclass
class MonitorState:
    """Reload-safe bookkeeping used by the Ranger dangling-link monitor."""

    known: set[str] | None = None
    deadline: float | None = None
    total: int = 0
    running: bool = False
    outcome: tuple | None = None
    validated: float | None = None
    slow: dict[str, float] = field(default_factory=dict)
    remote_at: dict[str, float] = field(default_factory=dict)


def acknowledge(state: MonitorState, links: Iterable[str]) -> None:
    """Record links the user knowingly leaves dangling so they are not reported as new."""
    if state.known is not None:
        state.known.update(links)


def read_mount_table(
    previous: list[tuple[str, str]],
    cached_at: float,
    mountinfo: str = "/proc/self/mountinfo",
) -> tuple[list[tuple[str, str]], float]:
    """Return longest-first mount points, reusing a nonempty snapshot for 60 seconds."""
    now = time.monotonic()
    if now - cached_at < 60 and previous:
        return previous, cached_at
    rows = []
    try:
        with open(mountinfo, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                left, _, right = line.partition(" - ")
                fields = left.split()
                if len(fields) > 4 and right:
                    mount = re.sub(
                        r"\\([0-7]{3})",
                        lambda match: chr(int(match.group(1), 8)),
                        fields[4],
                    )
                    rows.append((mount, right.split()[0]))
    except OSError:
        pass  # not Linux: everything counts as local
    rows.sort(key=lambda row: -len(row[0]))
    return rows, now


class MountTableCache:
    """Cache parsed mount data for short-lived checks without importing Ranger state."""

    def __init__(self) -> None:
        self.at = -1e9
        self.table: list[tuple[str, str]] = []

    def get(self, mountinfo: str = "/proc/self/mountinfo") -> list[tuple[str, str]]:
        self.table, self.at = read_mount_table(self.table, self.at, mountinfo)
        return self.table


def mount_for(path: str, mounts: Iterable[tuple[str, str]]) -> tuple[str, str]:
    for mount, filesystem in mounts:
        if path == mount or path.startswith(mount.rstrip("/") + "/"):
            return mount, filesystem
    return "/", ""


def target_path(link: str, readlink: Callable[[str], str | None]) -> str:
    raw = readlink(link)
    if raw is None:
        return link
    return os.path.normpath(
        raw if os.path.isabs(raw) else os.path.join(os.path.dirname(link), raw)
    )


def probe_dangling(
    links: Iterable[str],
    budget: float,
    workers: int,
    is_dangling: Callable[[str], bool],
) -> dict[str, bool]:
    """Probe with daemon threads; timed-out links are absent from returned results."""
    items = list(links)
    if not items:
        return {}
    results: dict[str, bool] = {}
    todo: queue.SimpleQueue[str] = queue.SimpleQueue()
    for link in items:
        todo.put(link)
    stop = threading.Event()

    def work() -> None:
        while not stop.is_set():
            try:
                link = todo.get_nowait()
            except queue.Empty:
                return
            results[link] = is_dangling(link)

    threads = [
        threading.Thread(target=work, name="vddangling-stat", daemon=True)
        for _ in range(max(1, min(workers, len(items))))
    ]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + budget
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    stop.set()
    return dict(results)


def compare_dangling_links(
    cache,
    roots: Sequence[str],
    state,
    wait: float,
    budget: float,
    *,
    dashboard_root: str,
    revalidate_seconds: float,
    remote_filesystems: Sequence[str],
    remote_interval: float,
    slow_skip_seconds: float,
    mount_for_target: Callable[[str], tuple[str, str]],
    target_for_link: Callable[[str], str],
    probe: Callable[[list[str], float], dict[str, bool]],
    force: bool = False,
    on_slow: Callable[[str, float], None] | None = None,
) -> tuple[list[str], list[str], bool] | None:
    """Compare current dangling links with prior state using bounded target probes.

    The cache lock protects only the index snapshot. Slow target stats run after release; timed
    out mounts are skipped temporarily and retain their previous known/unknown status.
    """
    now = time.monotonic()
    due = state.validated is None or now - state.validated > revalidate_seconds
    mode = "validate" if due else "none"
    if not cache.lock.acquire(timeout=wait):
        return None
    try:
        links = set(cache.ensure(roots, mode, "links").index.links)
    finally:
        cache.lock.release()
    if mode == "validate":
        state.validated = time.monotonic()

    dashboard_prefix = dashboard_root.rstrip("/") + "/"
    todo: list[str] = []
    where: dict[str, tuple[str, bool]] = {}
    remote_types = set(remote_filesystems)
    for link in sorted(links):
        if link.startswith(dashboard_prefix):
            continue
        mount, filesystem = mount_for_target(target_for_link(link))
        remote = filesystem in remote_types
        if not force:
            if state.slow.get(mount, 0.0) > now:
                continue
            if remote and now - state.remote_at.get(mount, -1e9) < remote_interval:
                continue
        todo.append(link)
        where[link] = (mount, remote)
    for mount, remote in set(where.values()):
        if remote:
            state.remote_at[mount] = now

    answered = probe(todo, budget)
    slow_mounts = {where[link][0] for link in todo if link not in answered}
    for mount in slow_mounts:
        state.slow[mount] = now + slow_skip_seconds
        if on_slow is not None:
            on_slow(mount, slow_skip_seconds)

    found = {link for link, is_bad in answered.items() if is_bad}
    previous = state.known
    state.known = (((previous or set()) & links) - set(answered)) | found
    state.total = len(state.known)
    current = sorted(state.known)
    if previous is None:
        return [], current, True
    return sorted(found - previous), current, False


def candidate_targets(
    links: Iterable[str], index, readlink: Callable[[str], str | None], is_gone
) -> dict[str, list[str]]:
    """Find existing non-link paths whose basename matches each dangling link target."""
    from os import path as fs

    return {
        link: [
            path
            for path in index.names.get(
                fs.basename((readlink(link) or "").rstrip("/")), ()
            )
            if path not in index.links and not is_gone(path)
        ]
        for link in links
    }


def repoint_unique_links(
    candidates, readlink, link_text, swap_link
) -> tuple[int, list[str]]:
    """Re-point uniquely matched links; return successes and per-link failure messages."""
    todo = {link: found[0] for link, found in candidates.items() if len(found) == 1}
    done = 0
    problems = []
    for link, candidate in todo.items():
        try:
            swap_link(link, link_text(link, readlink(link) or "", candidate, ""))
            done += 1
        except OSError as error:
            problems.append(f"{link}: {error}")
    return done, problems
