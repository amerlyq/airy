"""VDBM guard analysis and policy state, independent of file-manager UI APIs."""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from os import path as fs

from vdbm import symlink_index


@dataclass(frozen=True)
class PathImpact:
    """Clip siblings and symlinks affected by paths, with ``None`` for unavailable index."""

    paths: tuple[str, ...]
    clips: tuple[str, ...]
    hits: tuple[object, ...] | None

    @property
    def available(self) -> bool:
        return self.hits is not None

    @property
    def links(self) -> tuple[object, ...]:
        return self.hits or ()

    @property
    def needs_confirmation(self) -> bool:
        return bool(self.clips or self.links)


def inspect_paths(
    paths: Iterable[str],
    roots: Sequence[str],
    cache,
    clip_siblings: Callable[[Sequence[str]], Iterable[str]],
    wait: float,
    *,
    dashboards: bool = False,
    link_roots: Sequence[str] | None = None,
) -> PathImpact:
    """Find dependent clips and links once, keeping the index's busy state explicit."""
    selected = tuple(paths)
    clips = tuple(clip_siblings(selected))
    subjects = tuple(
        path for path in selected if symlink_index._under_roots(path, roots)
    )
    hits = (
        symlink_index.find_hits(
            subjects,
            roots,
            cache,
            wait,
            dashboards=dashboards,
            link_roots=link_roots,
        )
        if subjects
        else ()
    )
    if hits is not None:
        hits = tuple(symlink_index._drop_moving(hits, selected))
    return PathImpact(selected, clips, hits)


def duplicate_destinations(
    paths: Iterable[str], destination: str, same_target: Callable[[str, str], bool]
) -> list[str]:
    """Return sources whose destination already names the same target."""
    return [
        path
        for path in paths
        if same_target(path, fs.join(destination, fs.basename(path)))
    ]


def dangling_overwrite_targets(
    paths: Iterable[str],
    destination: str,
    *,
    copy: bool,
    overwrite: bool,
    append: bool,
    is_directory: Callable[[str], bool],
    is_symlink: Callable[[str], bool],
    is_dangling: Callable[[str], bool],
) -> list[str]:
    """Find dangling destination links that an overwrite-copy would otherwise replace."""
    if not copy or not overwrite or append or not is_directory(destination):
        return []
    candidates = (fs.join(destination, fs.basename(path)) for path in paths)
    return [path for path in candidates if is_symlink(path) and is_dangling(path)]


@dataclass
class PolicyStore:
    """Retain cut-time answers through copy-buffer resets and expire them by age."""

    current: dict[str, str] = field(default_factory=dict)
    answered: dict[str, tuple[float, str]] = field(default_factory=dict)

    def fresh(self, paths: Iterable[str]) -> list[str]:
        return [path for path in paths if path not in self.current]

    def set(self, paths: Iterable[str], policy: str, *, remember: bool = False) -> None:
        now = time.monotonic()
        for path in paths:
            self.current[path] = policy
            if remember:
                self.answered[path] = (now, policy)

    def reset(self, ttl: float, now: float | None = None) -> None:
        """Move active policies to the short-lived answer cache, then clear the new buffer."""
        now = time.monotonic() if now is None else now
        self.answered.update(
            (path, (now, policy)) for path, policy in self.current.items()
        )
        for path, (at, _) in list(self.answered.items()):
            if now - at > ttl:
                del self.answered[path]
        self.current.clear()

    def restore_recent(
        self, paths: Iterable[str], ttl: float, now: float | None = None
    ) -> list[str]:
        """Restore reset-buffer answers; return only paths still needing a prompt."""
        now = time.monotonic() if now is None else now
        for path in paths:
            recent = self.answered.get(path)
            if path not in self.current and recent and now - recent[0] <= ttl:
                self.current[path] = recent[1]
        return self.fresh(paths)

    def consume(self, paths: Iterable[str]) -> dict[str, str]:
        """Take current policies for one paste and discard their reset-buffer copies."""
        result = {path: self.current.pop(path, "") for path in paths}
        for path in result:
            self.answered.pop(path, None)
        return result


def active_move_policies(policies: dict[str, str]) -> dict[str, str]:
    """Only update/replace policies stage dependent-link transactions."""
    return {path: policy for path, policy in policies.items() if policy in ("U", "R")}
