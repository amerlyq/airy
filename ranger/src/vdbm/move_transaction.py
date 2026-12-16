"""Filesystem transaction for re-pointing VD symlinks after successful moves."""

from __future__ import annotations

import os
import time
from collections.abc import Sequence
from os import path as fs
from typing import NamedTuple

from fmops.symlink import _link_text, _norm, _safe_readlink, _swap_link, replace_link


def leave_link_text(old: str, new: str, root_for_path) -> str:
    """Use a relative link within one configured VD root, else an absolute target."""
    new = _norm(new)
    old_root = root_for_path(old)
    if old_root is not None and old_root == root_for_path(new):
        return fs.relpath(new, fs.realpath(fs.dirname(old)))
    return new


class Stage(NamedTuple):
    hit: object
    old: str
    predicted: str
    backup: str
    dest: str | None
    text: str
    kind: str  # U, R, or K (R collision kept under its old name)


def locate_moved_path(
    old: str, predicted: str, identity: tuple[int, int] | None
) -> str | None:
    """Find a moved path by prediction, then inode if a batch collision changed its name."""
    if fs.lexists(old):
        return None  # still there: not moved (cancelled, failed, copy not finished)
    if fs.lexists(predicted):
        if identity is None:
            return predicted
        stat_result = os.lstat(predicted)
        if (
            stat_result.st_dev,
            stat_result.st_ino,
        ) == identity or stat_result.st_dev != identity[0]:
            return (
                predicted  # same inode, or copied across filesystems (inode can't tell)
            )
    if (
        identity
    ):  # predicted name was wrong (name clash in the batch, race): find by inode
        try:
            with os.scandir(fs.dirname(predicted)) as entries:
                for entry in entries:
                    stat_result = entry.stat(follow_symlinks=False)
                    if (stat_result.st_dev, stat_result.st_ino) == identity:
                        return entry.path
        except OSError:
            pass
    return None


# --------------------------------------------------------------------------- #
# guarded moves: shared by fm.cut / fm.paste / :rename
# --------------------------------------------------------------------------- #


class MoveTransaction:
    """Re-point (U) or replace (R) symlinks once the files they led to have really moved.

    Hits are computed *before* the move (a moved directory can no longer be walked), applied
    after it, and only for files that are gone from `old` and found at their new place, so a
    cancelled or failed move leaves everything as it was. The new place is the predicted
    path, verified (and if needed searched in the destination dir) by inode.
    Links in DASHBOARD_ROOT are always re-pointed in place.
    """

    def __init__(
        self,
        moves: dict[str, str],
        policy: dict[str, str],
        hits: list[object],
        *,
        dashboard_root: str,
        cache,
        arm_monitor,
        recovery,
        notify,
        root_for_path,
        recovery_log: str,
    ) -> None:
        self.moves, self.policy, self.hits = moves, policy, hits
        self.dashboard_root, self.cache = dashboard_root, cache
        self.arm_monitor, self.recovery = arm_monitor, recovery
        self.notify, self.root_for_path = notify, root_for_path
        self.recovery_log = recovery_log
        self.by_subject = {_norm(old): old for old in moves}
        self.ids: dict[str, tuple[int, int]] = {}
        for old in moves:
            try:
                st = os.lstat(old)
                self.ids[old] = (st.st_dev, st.st_ino)
            except OSError:
                pass
        self.stages: list[Stage] = []
        self.staged = False
        self.tx = f".vdsym-old-{os.getpid()}-{time.time_ns()}"
        self.done = False

    def _locate(self, old: str, predicted: str) -> str | None:
        return locate_moved_path(old, predicted, self.ids.get(old))

    def _is_dashboard(self, link: str) -> bool:
        return fs.abspath(link).startswith(fs.abspath(self.dashboard_root) + os.sep)

    def stage(self) -> bool:
        """Keep every old link under a recoverable name before making replacement links."""
        work: list[tuple[object, str, str, str]] = []
        for hit in self.hits:
            old = self.by_subject.get(hit.subject)
            predicted = self.moves.get(old) if old else None
            if predicted is None:
                continue
            mode = "UA" if self._is_dashboard(hit.link) else self.policy.get(old)
            if mode == "U" and not hit.direct:
                continue
            if mode not in ("U", "UA", "R"):
                continue
            work.append((hit, old, predicted, mode))
        if not work:
            return True
        work.sort(
            key=lambda item: (
                fs.basename(item[0].link) != fs.basename(_norm(item[2]) + item[0].rest)
            )
        )
        sources = {hit.link for hit, _, _, _ in work}
        owners: set[str] = set()
        stages: list[Stage] = []
        for hit, old, predicted, mode in work:
            target = _norm(predicted) + hit.rest
            dest = (
                hit.link
                if mode in ("U", "UA")
                else fs.join(fs.dirname(hit.link), fs.basename(target))
            )
            kind = "U" if mode == "UA" else mode
            if dest in owners:
                dest = None
            elif dest not in sources and fs.lexists(dest):
                if fs.islink(dest) and fs.realpath(dest) == fs.realpath(target):
                    dest = None
                elif mode == "R":
                    dest, kind = hit.link, "K"
                else:
                    return False
            if dest:
                owners.add(dest)
            stages.append(
                Stage(
                    hit,
                    old,
                    predicted,
                    hit.link + self.tx,
                    dest,
                    _link_text(hit.link, old, predicted, hit.rest),
                    kind,
                )
            )
        try:
            for stage in stages:
                if not fs.islink(stage.hit.link) or fs.lexists(stage.backup):
                    raise OSError(f"cannot stage {stage.hit.link}")
                os.replace(stage.hit.link, stage.backup)
            for stage in stages:
                if stage.dest:
                    _swap_link(stage.hit.link, stage.text, stage.dest)
        except OSError as error:
            self.stages = stages
            self._rollback()
            self.notify(f"could not stage symlinks: {error}", bad=True)
            return False
        self.stages = stages
        self.staged = True
        self.recovery(
            f"staged {len(stages)} symlink(s)",
            [f"{stage.backup} -> {stage.hit.link}" for stage in stages],
        )
        return True

    def _rollback(self, stages: Sequence[Stage] | None = None) -> list[str]:
        """Remove staged links then put surviving old links back under their original names."""
        problems: list[str] = []
        for stage in reversed(self.stages if stages is None else stages):
            try:
                if (
                    stage.dest
                    and fs.islink(stage.dest)
                    and _safe_readlink(stage.dest) == stage.text
                ):
                    os.unlink(stage.dest)
                if fs.lexists(stage.backup) and not fs.lexists(stage.hit.link):
                    os.replace(stage.backup, stage.hit.link)
            except OSError as error:
                problems.append(f"{stage.hit.link}: {error}")
        return problems

    def _finish_staged(self, located: dict[str, str | None]) -> None:
        problems: list[str] = []
        committed: list[Stage] = []
        for stage in self.stages:
            new = located.get(stage.old)
            if new is None:
                continue
            try:
                if stage.dest:
                    text = _link_text(stage.hit.link, stage.old, new, stage.hit.rest)
                    _swap_link(stage.hit.link, text, stage.dest)
                if fs.lexists(stage.backup):
                    os.unlink(stage.backup)
                committed.append(stage)
            except OSError as error:
                problems.append(f"{stage.hit.link}: {error}")
        failed = [stage for stage in self.stages if stage not in committed]
        problems += self._rollback(failed)
        updated = sum(stage.kind == "U" for stage in committed)
        replaced = sum(stage.kind == "R" for stage in committed)
        kept = sum(stage.kind == "K" for stage in committed)
        if committed or problems:
            self.notify(
                f"symlinks: {updated} updated, {replaced} replaced"
                + (f", {kept} re-pointed in place (name taken)" if kept else "")
                + (f", {len(problems)} problem(s)" if problems else ""),
                bad=bool(problems),
            )

    def finish(self) -> None:
        if self.done:
            return
        self.done = True
        located = {
            old: self._locate(old, predicted) for old, predicted in self.moves.items()
        }
        if self.staged:
            self._finish_staged(located)
            self.cache.touch(
                path
                for stage in self.stages
                for path in (stage.hit.link, stage.backup, stage.dest)
                if path
            )
            self.arm_monitor()
            return
        problems: list[str] = []
        work: list[tuple[object, str, str]] = []
        for hit in self.hits:
            old = self.by_subject.get(hit.subject)
            if old is None:
                continue
            new = located.get(old)
            if new is None:
                note = f"not moved: {old} (links to it left alone)"
                if note not in problems:
                    problems.append(note)
                continue
            work.append((hit, old, new))
        # a link that already has the final name goes first, the others then find it in place
        # and are simply removed (otherwise they would collide with it)
        work.sort(
            key=lambda w: fs.basename(w[0].link) != fs.basename(_norm(w[2]) + w[0].rest)
        )
        touched: set[str] = set()
        updated = replaced = kept = 0
        for hit, old, new in work:
            mode = "UA" if self._is_dashboard(hit.link) else self.policy.get(old)
            try:
                text = _link_text(hit.link, old, new, hit.rest)
                if mode == "UA" or (mode == "U" and hit.direct):
                    _swap_link(hit.link, text)
                    updated += 1
                elif mode == "R":
                    error = replace_link(hit.link, text, _norm(new) + hit.rest)
                    if error and error.startswith("Collision"):
                        # a foreign file owns the wanted name: never overwrite it, but don't
                        # leave the old link dangling either - re-point it under its old name
                        _swap_link(hit.link, text)
                        kept += 1
                        problems.append(f"{error} - kept {hit.link} (re-pointed)")
                    elif error:
                        problems.append(f"{hit.link}: {error}")
                        continue
                    else:
                        replaced += 1
                else:
                    continue
            except OSError as error:
                problems.append(f"{hit.link}: {error}")
                continue
            touched.add(hit.link)
            touched.add(fs.join(fs.dirname(hit.link), fs.basename(new)))
        if touched:
            self.cache.touch(touched)
        self.arm_monitor()
        for old, new in located.items():
            self.cache.visited.add(fs.dirname(old))
            if new:
                self.cache.visited.add(fs.dirname(new))
        self.recovery(
            f"done updated={updated} replaced={replaced} kept={kept} problems={len(problems)}",
            problems,
        )
        if updated or replaced or kept or problems:
            self.notify(
                f"symlinks: {updated} updated, {replaced} replaced"
                + (f", {kept} re-pointed in place (name taken)" if kept else "")
                + (
                    f", {len(problems)} problem(s) (see {self.recovery_log})"
                    if problems
                    else ""
                ),
                bad=bool(problems),
            )


class DanglingPasteTransaction:
    """Temporarily hold dangling destination links while overwrite copies replace them."""

    def __init__(self, paths, cache, is_dangling, notify) -> None:
        self.cache, self.is_dangling, self.notify = cache, is_dangling, notify
        suffix = f".vdsym-dangling-{os.getpid()}-{time.time_ns()}"
        self.stages = [(path, path + suffix) for path in paths]
        self.done = False

    def stage(self) -> bool:
        try:
            for path, backup in self.stages:
                if (
                    not fs.islink(path)
                    or not self.is_dangling(path)
                    or fs.lexists(backup)
                ):
                    raise OSError(f"cannot stage dangling symlink {path}")
                os.replace(path, backup)
        except OSError as error:
            self.finish()
            self.notify(f"could not stage dangling symlink: {error}", bad=True)
            return False
        return True

    def finish(self) -> None:
        if self.done:
            return
        self.done = True
        problems = []
        for path, backup in self.stages:
            try:
                if fs.lexists(path):
                    if fs.lexists(backup):
                        os.unlink(backup)
                elif fs.lexists(backup):
                    os.replace(backup, path)
            except OSError as error:
                problems.append(f"{path}: {error}")
        self.cache.touch(path for stage in self.stages for path in stage)
        if problems:
            self.notify(
                f"{len(problems)} dangling symlink replacement problem(s)", bad=True
            )


class LeaveSourceLinks:
    """After a cut succeeds, place a link at each vacated source path."""

    def __init__(self, moves, cache, root_for_path, notify) -> None:
        self.moves, self.cache = moves, cache
        self.root_for_path, self.notify = root_for_path, notify
        self.identities: dict[str, tuple[int, int]] = {}
        for old in moves:
            try:
                stat_result = os.lstat(old)
                self.identities[old] = (stat_result.st_dev, stat_result.st_ino)
            except OSError:
                pass
        self.done = False

    def finish(self) -> None:
        if self.done:
            return
        self.done = True
        left = problems = 0
        for old, predicted in self.moves.items():
            if fs.lexists(old):
                continue
            new = locate_moved_path(old, predicted, self.identities.get(old))
            if new is None:
                continue
            try:
                os.symlink(leave_link_text(old, new, self.root_for_path), old)
                left += 1
            except OSError:
                problems += 1
        self.cache.touch(path for move in self.moves.items() for path in move)
        if left or problems:
            self.notify(
                f"source links: {left} left"
                + (f", {problems} problem(s)" if problems else ""),
                bad=bool(problems),
            )
