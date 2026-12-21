"""vdguard: clip + symlink guards for cut / paste / :rename / :delete inside the VD roots.

fm.cut / fm.paste / :rename ask about clips + symlinks first and can re-point (U) or replace
(R) the symlinks once the files have really moved; every prompt is preceded by a list of the
links, also appended to RECOVERY_LOG.  :delete gets the same clip + symlink guards.

Paste/cut are NOT patched here: the guards are registered with pasteflow (see the end of the
file), which owns the single wrapper around Actions.paste* and the CopyLoader hand-off.
"""

# ruff: noqa: F401 -- fallback imports expose helpers for sibling adapters.

from __future__ import annotations

import logging
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from os import path as fs

from ranger.config.commands import delete as _default_delete
from ranger.config.commands import rename as _default_rename
from ranger.config.commands import trash as _default_trash
from ranger.ext.shell_escape import shell_quote

from fmops.symlink import duplicate_link_note as _duplicate_link_note
from fmops.symlink import link_targets_path as _link_targets_path
from fmops.symlink import same_link_target as _same_link_target
from integ.clipboard import copy_text_with_status
from vdbm import guard as _guard_core
from vdbm import move_transaction as _move_core
from vdbm.clip_names import find_clip_siblings as find_clips

try:  # ranger imports plugins as `plugins.<name>` with the confdir on sys.path
    from plugins import pasteflow, rhooks
    from vdbm import config as C

    from . import dangling as _dang
    from . import symlink as _core
    from .util import (
        _dangling,
        _link_text,
        _norm,
        _recovery,
        _safe_readlink,
        _swap_link,
        replace_link,
    )
except ImportError:  # fallback: the plugin files somewhere on PYTHONPATH
    import pasteflow
    import rhooks
    from vdbm import config as C

    from . import dangling as _dang
    from . import symlink as _core
    from .util import (
        _dangling,
        _link_text,
        _norm,
        _recovery,
        _safe_readlink,
        _swap_link,
        replace_link,
    )

try:
    from .util import fit_text, run_async
except ImportError:
    from .util import fit_text, run_async

_LOG = logging.getLogger("ranger.vdsym")


# Clip naming: "<stem>_00m33s6", "<stem>_v32", "<stem>_06m44s7_prev29267", any extension.
def _leave_link_text(old: str, new: str) -> str:
    """Use a relative link within one VD root.  Do not make cross-root links relative."""
    return _move_core.leave_link_text(old, new, _core._vd_root)


class _MoveJob(_move_core.MoveTransaction):
    """Inject Ranger notifications and shared VD state into the filesystem transaction."""

    def __init__(self, fm, moves, policy, hits):
        self.fm = fm
        super().__init__(
            moves,
            policy,
            hits,
            dashboard_root=C.DASHBOARD_ROOT,
            cache=_core._cache,
            arm_monitor=_dang._arm,
            recovery=_recovery,
            notify=fm.notify,
            root_for_path=_core._vd_root,
            recovery_log=C.RECOVERY_LOG,
        )


class _DanglingPasteJob(_move_core.DanglingPasteTransaction):
    """Inject cache refresh and Ranger diagnostics into the filesystem transaction."""

    def __init__(self, fm, paths):
        self.fm = fm
        super().__init__(paths, _core._cache, _dangling, fm.notify)


class _LeaveLinkJob(_move_core.LeaveSourceLinks):
    """Inject VD-root lookup, cache refresh, and Ranger diagnostics."""

    def __init__(self, fm, moves):
        self.fm = fm
        super().__init__(moves, _core._cache, _core._vd_root, fm.notify)


def _print_links(fm, op: str, hits: list[_core._Hit]) -> None:
    if not C.PRINT_BEFORE_PROMPT or not hits:
        return
    lines = [f"{op}: {len(hits)} symlink(s) lead here"]
    lines += [f"{hit.link} -> {_safe_readlink(hit.link) or '?'}" for hit in hits]
    fm.execute_command("printf '%s\\n' " + shell_quote("\n".join(lines)), flags="-w")


# One question per set of files: the same paths asked twice (a double :cut, a paste before the
# cut prompt was answered, ...) share the first prompt; every caller gets its answer.
_PENDING: dict[tuple[str, ...], list] = rhooks.shared("vdguard.pending", dict)


def _guard_move(
    fm,
    paths: Sequence[str],
    op: str,
    done: Callable[[str], None],
    cancel: Callable[[], None],
) -> None:
    """Ask about clips / symlinks before `op` (cut, move, rename) touches `paths`.

    done(policy) with policy "" (nothing found), "y" (go, leave links), "U" (update) or
    "R" (replace); cancel() otherwise. Enter and Esc both answer "cancel".
    The scan runs in a background thread (C.ASYNC_SCAN): "scanning ..." shows at once and the
    prompt follows; prompts name a single link (cut to the screen width), else only count.
    """
    pasteflow._trace(
        "vdguard scan start op=%s paths=%r roots=%r link_roots=%r cache=%#x async=%r",
        op,
        list(paths),
        _core.vdsym.roots(),
        _core.vdsym.link_roots(),
        id(_core._cache),
        C.ASYNC_SCAN,
    )
    key = tuple(paths)
    waiting = _PENDING.get(key)
    if waiting is not None:  # same files are being asked about right now
        waiting.append((done, cancel))
        return
    waiting = _PENDING[key] = [(done, cancel)]

    def done_all(policy: str) -> None:
        _PENDING.pop(key, None)
        for callback, _ in waiting:
            callback(policy)

    def cancel_all() -> None:
        _PENDING.pop(key, None)
        for _, callback in waiting:
            callback()

    ask = fm.ui.console.ask
    _dang._arm()

    def scan():
        return _guard_core.inspect_paths(
            paths,
            _core.vdsym.roots(),
            _core._cache,
            find_clips,
            C.LOCK_WAIT,
        )

    def decide(result) -> None:
        pasteflow._trace(
            "vdguard scan result op=%s paths=%r result=%r",
            op,
            list(paths),
            result,
        )
        if result is None:  # the scan itself failed (traceback in :display_log)
            ask(
                f"link scan failed -- {op} anyway? (y / C=cancel)",
                lambda ans: done_all("y") if ans in ("y", "Y") else cancel_all(),
                ("c", "C", "y", "Y"),
            )
            return
        clips, hits = result.clips, result.hits
        if hits is None:
            ask(
                f"link scan unavailable (cache is warming) -- {op} anyway? (y / C=cancel)",
                lambda ans: done_all("y") if ans in ("y", "Y") else cancel_all(),
                ("c", "C", "y", "Y"),
            )
            return
        hits = list(hits)
        if not hits and not clips:
            return done_all("")
        _recovery(
            op,
            [f"path {p}" for p in paths]
            + [f"link {h.link} -> {_safe_readlink(h.link)}" for h in hits]
            + [f"clip {c}" for c in clips],
        )
        _print_links(fm, op, hits)
        if len(hits) + len(clips) == 1:  # one item: name it, cut to the screen width
            what, name = ("symlink", hits[0].link) if hits else ("clip", clips[0])
            prefix, name = f"{what} ", fs.basename(name)
        else:  # several: counts only, a list would not fit
            parts = [f"{len(hits)} symlinks"] * bool(hits) + [
                f"{len(clips)} clips"
            ] * bool(clips)
            prefix, name = " + ".join(parts), ""
        if hits:
            tail = (
                f" -- {op}? (y=leave / U=update / R=replace / n=dashboard / C=cancel)"
            )
            choices: tuple[str, ...] = ("c", "C", "y", "Y", "n", "N", "U", "R")
        else:
            tail = f" -- {op} anyway? (y / C=cancel)"
            choices = ("c", "C", "y", "Y")
        short = f" -- {op}? (y/U/R/n/C)" if hits else f" -- {op}? (y/C)"
        text = fit_text(fm, prefix, name, tail, short)

        def answer(ans: str) -> None:
            if ans in ("U", "R"):
                done_all(ans)
            elif ans in ("y", "Y"):
                ## ALT: unconditional _dang._acknowledge(hit.link for hit in hits) -- "y" was
                ##      taken as "I know these dangle": no dashboard entry, no notification.
                ##      Dropped: "y" is also just the way to proceed; links must stay listed.
                # TROUBLESHOOT: no /t/dangling after a move -> C.ACK_LEFT_LINKS is True
                if getattr(C, "ACK_LEFT_LINKS", False):
                    _dang._acknowledge(hit.link for hit in hits)
                done_all("y")
            else:
                if ans in ("n", "N"):
                    dest = fs.join(C.DASHBOARD_ROOT, fs.basename(paths[0]))
                    _core.make_dashboard(fm, [hit.link for hit in hits], dest)
                cancel_all()

        ask(text, answer, choices)

    if C.ASYNC_SCAN:
        fm.notify(f"{op}: scanning links ...")
        run_async(fm, scan, decide, "vdguard-scan")
    else:
        decide(scan())


# --------------------------------------------------------------------------- #
# :delete
# --------------------------------------------------------------------------- #


class _FmProxy:
    """fm as seen by one :delete instance: delete() redirected, rest passed through."""

    def __init__(self, fm, delete) -> None:
        self._fm = fm
        self.delete = delete

    def __getattr__(self, name):
        return getattr(self._fm, name)


# OR: map dD eval fm.set_clipboard(fm.thisfile.basename.encode('utf-8')); cmd('delete')
class _GuardedRemoval:
    """Shared clip/link guards and clipboard behavior for delete and trash."""

    def _guarded_remove(self, files, action: str, perform) -> None:
        fm = getattr(self, "_real_fm", self.fm)
        if files is None:
            files = [f.path for f in fm.thistab.get_selection()]
        paths = [
            fs.abspath(
                item.path if hasattr(item, "path") else fs.join(fm.thisdir.path, item)
            )
            for item in files
        ]
        _dang._arm()
        impact = _guard_core.inspect_paths(
            paths,
            _core.vdsym.roots(),
            _core._cache,
            find_clips,
            C.LOCK_WAIT,
        )
        clips = list(impact.clips)
        if not impact.available:
            items = [f"clip {path}" for path in clips]
            items += [f"item {path}" for path in paths]
            names = ", ".join(fs.basename(path) for path in clips)
            prompt = f"link scan unavailable (cache warming) -- {action} anyway? ({len(clips)} clip(s): {names}; y / l=list / C=cancel)"
            compact_prompt = f"link scan unavailable (cache warming) -- {action} anyway? ({len(clips)} clip(s); y / l=list / C=cancel)"
            return self._ask_remove(
                fm,
                prompt,
                compact_prompt,
                ("c", "C", "y", "Y"),
                items,
                lambda ans: (
                    ans in ("y", "Y")
                    and self._copy_and_remove(fm, files, paths, perform)
                ),
            )
        hits = list(impact.links)
        links = [hit.link for hit in hits]
        if not clips and not links:
            return self._copy_and_remove(fm, files, paths, perform)

        _recovery(
            action,
            [f"path {path}" for path in paths]
            + [f"link {hit.link} -> {_safe_readlink(hit.link)}" for hit in hits]
            + [f"clip {clip}" for clip in clips],
        )
        _print_links(fm, action, hits)
        details = []
        compact_details = []
        if clips:
            details.append(
                f"{len(clips)} clip(s): {', '.join(fs.basename(path) for path in clips)}"
            )
            compact_details.append(f"{len(clips)} clip(s)")
        if links:
            details.append(
                f"{len(links)} symlink(s): {', '.join(fs.basename(path) for path in links)}"
            )
            compact_details.append(f"{len(links)} symlink(s)")
        suffix = f" -- {action}? (y / n=dashboard / l=list / C=cancel)"
        prompt = " + ".join(details) + suffix
        compact_prompt = " + ".join(compact_details) + suffix
        items = [f"clip {path}" for path in clips]
        items += [f"symlink {link} -> {_safe_readlink(link) or '?'}" for link in links]

        def answer(ans: str) -> None:
            if ans in ("y", "Y"):
                _dang._acknowledge(links)
                self._copy_and_remove(fm, files, paths, perform)
            elif ans in ("n", "N") and links:
                _core.make_dashboard(
                    fm, links, fs.join(C.DASHBOARD_ROOT, fs.basename(paths[0]))
                )

        self._ask_remove(
            fm,
            prompt,
            compact_prompt,
            ("c", "C", "y", "Y", "n", "N"),
            items,
            answer,
        )

    def _copy_and_remove(self, fm, files, paths, perform) -> None:
        if self._copy_names([fs.basename(path) for path in paths]):
            perform(files)
        else:
            fm.notify("Could not copy file name to clipboard", bad=True)

    @staticmethod
    def _ask_remove(fm, full_text, compact_text, choices, items, callback) -> None:
        console = fm.ui.console
        text = (
            full_text
            if len(full_text) <= max(20, getattr(console, "wid", 80))
            else compact_text
        )
        choices = tuple(choices)
        if items and "l" not in choices:
            choices += ("l", "L")

        def answer(value):
            if value in ("l", "L"):
                listing = "\n".join(items)
                command = "printf '%s\\n' " + shell_quote(listing)
                fm.execute_command(command, flags="-w")
                return _GuardedRemoval._ask_remove(
                    fm, full_text, compact_text, choices, items, callback
                )
            callback(value)

        console.ask(text, answer, choices)

    @staticmethod
    def _copy_names(names: Sequence[str]) -> bool:
        return copy_text_with_status("\n".join(names), subprocess.run)


class delete(_GuardedRemoval, _default_delete):
    """:delete

    Copy selected file names to the clipboard before deleting them.
    Deletion is skipped when clipboard copy fails.
    Asks first when the files have sibling clips or symlinks leading to them (files, symlinks
    and directories inside the VD roots). Enter/Esc on the prompts always cancel.
    """

    def execute(self) -> None:
        self._real_fm = self.fm
        self.fm = _FmProxy(self._real_fm, self._guarded_delete)  # this command only
        super().execute()

    def _guarded_delete(self, files: Sequence[str] | None = None) -> None:
        self._guarded_remove(files, "delete", self._real_fm.delete)


class trash(_GuardedRemoval, _default_trash):
    """:trash keeps Ranger's confirmation and Rifle execution, with VD guards.

    Trashing moves paths to a backend-chosen destination, so symlinks cannot be re-pointed
    predictably. Ask before breaking clips/back-references; dashboard option preserves links.
    """

    def _trash_files_catch_arg_list_error(self, files) -> None:
        self._guarded_remove(
            files,
            "trash",
            lambda selected: super(trash, self)._trash_files_catch_arg_list_error(
                selected
            ),
        )


class rename(_default_rename):
    """:rename <newname>

    Asks first when clips or symlinks depend on the old name (see _guard_move).
    """

    def execute(self) -> None:
        fm, cursor, new_name = self.fm, self.fm.thisfile, self.rest(1)
        if (
            not new_name
            or not cursor
            or new_name == cursor.relative_path
            or fs.lexists(new_name)
        ):
            return super().execute()  # stock code reports these itself
        old = fs.abspath(cursor.path)
        new = fs.abspath(fs.join(fm.thisdir.path, new_name))

        def done(policy: str) -> None:
            job = None
            if policy in ("U", "R"):
                hits = _core._drop_moving(
                    _core.find_hits([old], C.LOCK_WAIT, True) or [], [old]
                )
                _recovery("rename", [f"{old} -> {new}"])
                if hits:
                    job = _MoveJob(fm, {old: new}, {old: policy}, hits)
                    if not job.stage():
                        return
            super(rename, self).execute()
            if job:
                job.finish()

        _guard_move(fm, [old], "rename", done, lambda: None)
        return None


# --------------------------------------------------------------------------- #
# cut / paste guards, registered with pasteflow (the ONE wrapper around Actions.paste*)
#
# Priorities: link filtering 10 (cheap, may cancel) ... staging guards 90, i.e. LAST: they
# rename links aside, so no later guard may cancel the paste after that (it would leave the
# staged names behind). Foreign guards at the default 50 therefore run before ours.
# --------------------------------------------------------------------------- #

# path -> "" | y | U | R : the answer given at :cut time (what to do with the links on paste)
_POLICY: dict[str, str] = rhooks.shared("vdguard.policy", dict)
# the same answers, kept when the buffer is reset (anything that calls :copy between dd and pp)
# so pp does not ask again about files already answered at dd; consumed by the paste
_ANSWERED: dict[str, tuple[float, str]] = rhooks.shared("vdguard.answered", dict)
ANSWER_TTL = 600.0  # s
_POLICY_STATE = rhooks.shared(
    "vdguard.policy-state",
    lambda: _guard_core.PolicyStore(_POLICY, _ANSWERED),
)


def _on_reset(fm) -> None:
    now = time.monotonic()
    _POLICY_STATE.reset(ANSWER_TTL, now)
    pasteflow._trace(
        "vdguard reset fm=%#x current=%r answered=%r",
        id(fm),
        dict(_POLICY_STATE.current),
        dict(_POLICY_STATE.answered),
    )


def _on_cut(fm, paths) -> None:
    pasteflow._trace(
        "vdguard cut hook fm=%#x paths=%r prompt_on_cut=%r current=%r answered=%r",
        id(fm),
        list(paths),
        C.PROMPT_ON_CUT,
        dict(_POLICY_STATE.current),
        dict(_POLICY_STATE.answered),
    )
    if not C.PROMPT_ON_CUT:  # answers come at paste time only
        return
    fresh = _POLICY_STATE.fresh(paths)
    pasteflow._trace("vdguard cut fresh=%r", fresh)
    if not fresh:
        return

    def done(policy: str) -> None:
        _POLICY_STATE.set(fresh, policy, remember=True)

    def cancel() -> None:
        pasteflow.unmark(fm, fresh)

    _guard_move(fm, fresh, "cut", done, cancel)


def _guard_links(p, proceed) -> None:
    """copy / symlink: leave_symlink needs a cut; entries whose link already exists at dest
    are skipped (noted), nothing left -> cancel."""
    if p.opts.get("leave_symlink") and p.kind != "move":
        p.fm.notify("source-link paste requires cut", bad=True)
        return
    if p.kind not in ("copy", "symlink") or not p.entries or not fs.isdir(p.dest):
        return proceed()
    if p.kind == "copy":
        same = _same_link_target
    else:  # symlink: the link at dest already points at this very path
        same = lambda path, dest: _link_targets_path(dest, path)  # noqa: E731
    duplicates = _guard_core.duplicate_destinations(p.paths, p.dest, same)
    if duplicates:
        p.fm.notify(_duplicate_link_note(len(duplicates)))
        p.drop(duplicates)
        if not p.entries:
            return
    proceed()


def _guard_dangling(p, proceed) -> None:
    """Stage dangling destinations for overwrite-copy and symlink-paste operations."""
    pasteflow._trace(
        "vdguard dangling guard kind=%s dest=%r fm_dest=%r entries=%r",
        p.kind,
        p.dest,
        getattr(getattr(p.fm, "thisdir", None), "path", None),
        [(entry.path, entry.basename) for entry in p.entries.values()],
    )
    if p.kind == "symlink" and p.entries:
        destination = p.fm.thisdir.path
        dangling = []
        if fs.isdir(destination):
            for entry in p.entries.values():
                target = fs.join(destination, entry.basename)
                if fs.islink(target) and _dangling(target):
                    dangling.append(target)
        pasteflow._trace("vdguard dangling guard targets=%r", dangling)
    else:
        dangling = _guard_core.dangling_overwrite_targets(
            p.paths,
            p.dest,
            copy=p.kind == "copy" and bool(p.entries),
            overwrite=p.overwrite,
            append=bool(p.call.get("append")),
            is_directory=fs.isdir,
            is_symlink=fs.islink,
            is_dangling=_dangling,
        )
    if dangling:
        job = _DanglingPasteJob(p.fm, dangling)
        if not job.stage():
            return
        p.after(lambda _p: job.finish())
    proceed()


def _guard_moves(p, proceed) -> None:
    """cut-paste: ask about clips / symlinks (unless answered at :cut time), then stage the
    link updates; they are applied when the files have really moved (p.after)."""
    if p.kind != "move" or not p.entries:
        return proceed()
    fm, paths, target = p.fm, p.paths, p.dest
    pasteflow._trace(
        "vdguard move guard fm=%#x paths=%r target=%r current=%r answered=%r",
        id(fm),
        paths,
        target,
        dict(_POLICY_STATE.current),
        dict(_POLICY_STATE.answered),
    )

    def go() -> None:
        wanted = _POLICY_STATE.consume(paths)
        active = _guard_core.active_move_policies(wanted)
        pasteflow._trace(
            "vdguard move policies paths=%r wanted=%r active=%r",
            paths,
            wanted,
            active,
        )
        job = leave_job = None
        moves: dict[str, str] = {}
        if p.opts.get("leave_symlink") and fs.isdir(target):
            moves = pasteflow.predict_moves(
                paths, target, p.overwrite, p.make_safe_path
            )
            leave_job = _LeaveLinkJob(fm, moves)
        if active and fs.isdir(target):
            moves = pasteflow.predict_moves(
                list(active), target, p.overwrite, p.make_safe_path
            )
            hits = _core._drop_moving(
                _core.find_hits(list(moves), C.LOCK_WAIT, True) or [], paths
            )
            _recovery("paste", [f"{old} -> {new}" for old, new in moves.items()])
            if hits and moves:
                job = _MoveJob(fm, moves, active, hits)
                if not job.stage():
                    return
        # WHY: with policy y/"" no job runs; the monitor still has to look once the files moved
        p.after(lambda _p: _dang._arm())
        if job:
            p.after(lambda _p: job.finish())
        if leave_job:  # after the move job, as the old _JobGroup(job, leave_job) did
            p.after(lambda _p: leave_job.finish())
        proceed()

    # Answers from dd survive an unrelated Ranger buffer reset for a bounded interval.
    fresh = _POLICY_STATE.restore_recent(paths, ANSWER_TTL)
    if not fresh:
        return go()

    def done(policy: str) -> None:
        _POLICY_STATE.set(fresh, policy)
        go()

    _guard_move(fm, fresh, "move", done, lambda: None)


pasteflow.on_reset("vdguard", _on_reset)
pasteflow.on_cut("vdguard", _on_cut)
pasteflow.guard("vdguard.links", _guard_links, 10)
pasteflow.guard("vdguard.dangling", _guard_dangling, 90)
pasteflow.guard("vdguard.moves", _guard_moves, 90)
pasteflow._trace(
    "vdguard registered module=%s module_id=%#x pasteflow_module=%s pasteflow_id=%#x guards=%r cuts=%r",
    __name__,
    id(sys.modules[__name__]),
    pasteflow.__name__,
    id(pasteflow),
    sorted(pasteflow._REG["guard"]),
    sorted(pasteflow._REG["cut"]),
)
