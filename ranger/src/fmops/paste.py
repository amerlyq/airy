"""File-operation planning primitives shared by file-manager adapters."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterable, Sequence
from os import path as fs

_LOG = logging.getLogger("fmops.paste")


def predict_moves(
    paths: Iterable[str],
    destination: str,
    overwrite: bool,
    make_safe_path: Callable[[str, set[str]], str] | None = None,
) -> dict[str, str]:
    """Plan destination paths with an optional host-specific collision resolver.

    With no resolver, existing or duplicate destinations are skipped and diagnosed.
    The resolver receives destinations already reserved by this batch.
    """
    moves: dict[str, str] = {}
    taken: set[str] = set()
    for old in paths:
        real = fs.join(destination, fs.basename(old))
        if overwrite:
            new = real
        elif make_safe_path is None:
            if fs.exists(real) or real in taken:
                _LOG.warning(
                    "cannot predict destination of %s: %s is occupied", old, real
                )
                continue
            new = real
        else:
            new = make_safe_path(real, taken)
            if new in taken:
                _LOG.warning(
                    "cannot predict destination of %s: %s already reserved", old, new
                )
                continue
        taken.add(new)
        moves[old] = new
    return moves


def directory_names(directory: str) -> set[str]:
    """List destination basenames; unreadable or missing directories appear empty."""
    try:
        return set(os.listdir(directory))
    except OSError as error:
        _LOG.debug("cannot list paste destination %s: %s", directory, error)
        return set()


def directory_signature(directory: str) -> dict[str, tuple[int, int, int]]:
    """Snapshot entry mtime, size, and inode without following symlinks."""
    try:
        with os.scandir(directory) as entries:
            result = {}
            for entry in entries:
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                result[entry.name] = (info.st_mtime_ns, info.st_size, info.st_ino)
            return result
    except OSError:
        return {}


def landed_names(before: set[str], now: set[str], paths: Iterable[str]) -> set[str]:
    """Names created since the snapshot, falling back to existing source basenames."""
    new = now - before
    if new:
        return new
    return {fs.basename(path) for path in paths} & now


class PasteHooks:
    """Store keyed paste hooks in stable priority order, independent of the host UI."""

    def __init__(self, registry=None) -> None:
        self.registry = (
            registry
            if registry is not None
            else {
                "guard": {},
                "cut": {},
                "reset": {},
            }
        )

    def register(
        self, kind: str, key: str, callback: Callable, priority: int = 50
    ) -> None:
        self.registry[kind][key] = (priority, callback)

    def ordered(self, kind: str) -> list[Callable]:
        """Equal-priority callbacks retain registration order; re-registering replaces in place."""
        return [
            callback
            for _, callback in sorted(
                self.registry[kind].values(), key=lambda item: item[0]
            )
        ]


class PasteRequest:
    """File-manager-neutral state for one guarded paste operation.

    The adapter supplies path-keyed entries, an overwrite decision, and a destination listing.
    UI objects and original calls remain at the boundary; the request owns only operation state.
    """

    def __init__(
        self,
        kind,
        destination,
        entries,
        overwrite: bool = False,
        list_names=directory_names,
    ):
        self.kind = kind
        self.dest = destination
        self._overwrite = overwrite
        self._list_names = list_names
        self._objects = dict(entries)
        self.entries = dict(entries)
        self.had_entries = bool(self.entries)
        self.before: set[str] = set()
        self.loader_seen = False
        self._after: list[Callable[[PasteRequest], None]] = []
        self._finished = False
        self._landed: set[str] | None = None

    @property
    def paths(self) -> list[str]:
        return list(self.entries)

    @property
    def overwrite(self) -> bool:
        return self._overwrite

    def drop(self, paths: Iterable[str]) -> None:
        for path in paths:
            self.entries.pop(path, None)

    def after(self, callback: Callable[[PasteRequest], None]) -> None:
        """Run callback once after the operation's loader completes or exits early."""
        self._after.append(callback)

    def landed(self) -> set[str]:
        """Names newly created in the destination, or source basenames that now exist."""
        if self._landed is None:
            now = self._list_names(self.dest)
            self._landed = landed_names(self.before, now, self.entries)
        return self._landed

    def finish(self, on_error: Callable[[Callable, Exception], None]) -> None:
        """Run after-callbacks at most once; let the adapter report callback failures."""
        if self._finished:
            return
        self._finished = True
        for callback in self._after:
            try:
                callback(self)
            except Exception as error:
                on_error(callback, error)


def run_guard_chain(operation, guards: Sequence[Callable], on_error: Callable) -> None:
    """Run asynchronous guards in order; a repeated proceed callback cannot launch twice."""

    def step(index: int = 0) -> None:
        if index >= len(guards):
            return operation.launch()
        answered = False

        def proceed() -> None:
            nonlocal answered
            if answered:
                return
            answered = True
            step(index + 1)

        try:
            guards[index](operation, proceed)
        except Exception as error:
            on_error(guards[index], error)

    step()


__all__ = (
    "PasteHooks",
    "PasteRequest",
    "directory_names",
    "directory_signature",
    "landed_names",
    "predict_moves",
    "run_guard_chain",
)
