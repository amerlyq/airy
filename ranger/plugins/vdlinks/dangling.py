"""vddangling: symlinks that start to dangle behind ranger's back (bulkrename, shell mv/rm...).

Nothing can hook those, so they are caught afterwards: every refreshing :vdsym compares the
links that dangle now with the previous check (PREFLIGHT hook of vdsym) and, failing that, a
ranger timer (rhooks.on_tick) repeats the comparison once after C.DANGLING_QUIET s without VD
activity.  Also :dangling [update].  State (_mon) survives a re-exec (rhooks.shared).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterable
from os import path as fs

from ranger.api.commands import Command
from ranger.ext.shell_escape import shell_quote

from vdbm import dangling as _dangling_core

try:  # ranger imports plugins as `plugins.<name>` with the confdir on sys.path
    from plugins import rhooks

    from vdbm import config as C

    from . import symlink as _core
    from .util import (
        _dangling,
        _gone,
        _link_text,
        _recovery,
        _safe_readlink,
        _swap_link,
    )
except ImportError:  # fallback: the plugin files somewhere on PYTHONPATH
    import rhooks

    from vdbm import config as C

    from . import symlink as _core
    from .util import (
        _dangling,
        _gone,
        _link_text,
        _recovery,
        _safe_readlink,
        _swap_link,
    )

try:
    from .util import fit_text, run_async
except ImportError:
    from .util import fit_text, run_async

_LOG = logging.getLogger("ranger.vdsym")

# --------------------------------------------------------------------------- #
# shared cache
# --------------------------------------------------------------------------- #


def _acknowledge(links: Iterable[str]) -> None:
    """The user knowingly leaves these links dangling ("y" at a prompt): not news later."""
    _dangling_core.acknowledge(_mon, links)


# --------------------------------------------------------------------------- #
# dangling symlinks (what can't be hooked is caught afterwards)
# --------------------------------------------------------------------------- #


def _busy(fm) -> bool:
    """ranger is copying / moving / deleting: links may dangle for a moment, check later."""
    loader = getattr(fm, "loader", None)
    return bool(loader and loader.has_work())


# --------------------------------------------------------------------------- #
# cheap, bounded discovery (never on the main thread, never unbounded)
#
# WHY the old check froze ranger for ~10 s: the timer ran ON the main thread, stat-walked every
# cached directory ("validate": slow on NFS) and then stat'ed every link target while holding
# the cache lock. Now:
#   - the periodic check runs in a daemon thread; only its result is handled by the tick
#   - it trusts the cached link index ("none"), a full stat-walk happens every
#     C.DANGLING_REVALIDATE s (also in that thread)
#   - links are stat'ed by C.DANGLING_WORKERS daemon threads within a time budget; a link that
#     does not answer in time is skipped and its mount is left alone for C.DANGLING_SLOW_SKIP s
#   - links whose target is on a remote fs (C.DANGLING_REMOTE_FS) are checked only every
#     C.DANGLING_REMOTE_EVERY s; :dangling checks everything
# TROUBLESHOOT: "stat stalled under <mount>" in :display_log = that mount was skipped for a while
# --------------------------------------------------------------------------- #

_MOUNTS = rhooks.shared("vddangling.mounts2", _dangling_core.MountTableCache)


def _mount_table() -> list[tuple[str, str]]:
    return _MOUNTS.get()


def _mount_of(path: str) -> tuple[str, str]:
    return _dangling_core.mount_for(path, _mount_table())


def _target(link: str) -> str:
    return _dangling_core.target_path(link, _safe_readlink)


def _probe(links: list[str], budget: float) -> dict[str, bool]:
    return _dangling_core.probe_dangling(links, budget, C.DANGLING_WORKERS, _dangling)


def _dash_dir() -> str:
    return C.DANGLING_DASHBOARD


def _dashboard(links: list[str], fm=None, go: bool = False) -> str | None:
    """One symlink per dangling link under _dash_dir() (stale ones dropped); go: cd there."""
    try:
        return _core.make_dashboard(fm, links, _dash_dir(), go=go, track=False)
    except OSError as error:
        _LOG.warning("vdsym: dangling dashboard %s: %s", _dash_dir(), error)
        return None


def _compare(wait: float, budget: float, force: bool = False):
    """One bounded check -> (new, current, baseline) or None (cache busy for `wait` s).
    new: links that dangle now and did not at the previous check; current: all that dangle;
    baseline: this was the first check (new is empty). Links not answered in time keep their
    previous status. Builds the dashboard when something is new."""
    result = _dangling_core.compare_dangling_links(
        _core._cache,
        _core.vdsym.roots(),
        _mon,
        wait,
        budget,
        dashboard_root=C.DASHBOARD_ROOT,
        revalidate_seconds=C.DANGLING_REVALIDATE,
        remote_filesystems=C.DANGLING_REMOTE_FS,
        remote_interval=C.DANGLING_REMOTE_EVERY,
        slow_skip_seconds=C.DANGLING_SLOW_SKIP,
        mount_for_target=_mount_of,
        target_for_link=_target,
        probe=_probe,
        force=force,
        on_slow=lambda mount, seconds: _LOG.warning(
            "vdsym: stat stalled under %s; skipped for %d s", mount, seconds
        ),
    )
    if result is not None and result[0]:
        _dashboard(result[1])
    return result


def _report(fm, new: list[str], total: int) -> None:
    """Log the new links (details for :display_log) and tell where the dashboard is."""
    _LOG.warning("%d symlink(s) newly dangling (%d in total):", len(new), total)
    for link in new[:20]:
        _LOG.warning("  %s -> %s", link, _safe_readlink(link))
    if len(new) > 20:
        _LOG.warning("  ... and %d more", len(new) - 20)
    if fm is not None:
        fm.notify(
            f"{len(new)} symlink(s) newly dangling ({total} in total) -> {_dash_dir()}"
            "  (:dangling)",
            bad=True,
        )


def _open_dashboard(fm, links: list[str]) -> None:
    if _dashboard(links, fm, go=True) is None:
        fm.notify(f"cannot write {_dash_dir()}", bad=True)
    else:
        fm.notify(f"{len(links)} dangling symlink(s): follow one and fix it")


def check_dangling(
    fm=None,
    notify: bool = True,
    wait: float = C.LOCK_WAIT,
    budget: float | None = None,
) -> list[str] | None:
    """Compare the dangling links with the previous check (bounded, see _compare); log the new
    ones and, with notify, tell where the dashboard is. The first check is the baseline.
    Returns the new links, or None when it could not run now (cache busy / ranger busy):
    nothing is lost, the next check simply compares against the older state."""
    if not C.DANGLING_MONITOR or (fm is not None and _busy(fm)):
        return None
    result = _compare(wait, C.DANGLING_BUDGET if budget is None else budget)
    if result is None:
        return None
    new, current, baseline = result
    if baseline:
        _LOG.info("vdsym: %d dangling symlink(s) at start", len(current))
        return []
    if new:
        _report(fm if notify else None, new, len(current))
    return new


def _start() -> None:
    """Run one check in a daemon thread; _tick picks the outcome up on the main thread."""
    mon = _mon
    if mon.running:
        return
    mon.running = True

    def work() -> None:
        try:
            mon.outcome = (_compare(60.0, C.DANGLING_BUDGET),)
        except Exception:  # noqa: BLE001
            _LOG.exception("vdsym dangling check failed")
            mon.outcome = (None,)
        finally:
            mon.running = False

    threading.Thread(target=work, name="vddangling", daemon=True).start()


def _tick() -> None:
    """Ranger's only timer: its main loop calls Loader.work() at least every idle_delay (2 s).
    Cheap: hands over a finished check's outcome and, when due, starts the next one."""
    mon = _mon
    done, mon.outcome = mon.outcome, None
    if done is not None:
        if done[0] is None:
            _arm(5.0)  # cache was busy: try again shortly
        else:
            new, current, baseline = done[0]
            if baseline:
                _LOG.info("vdsym: %d dangling symlink(s) at start", len(current))
            elif new:
                _report(rhooks.fm(), new, len(current))
    if mon.deadline is None or time.monotonic() < mon.deadline:
        return
    mon.deadline = None
    fm = rhooks.fm()
    if mon.running or (fm is not None and _busy(fm)):
        return _arm(
            5.0
        )  # ranger is copying / moving, or the last check is still running
    _start()


def _arm(delay: float | None = None) -> None:
    """(Re)start the one-shot timer: it fires after `delay` s without further VD activity."""
    if C.DANGLING_MONITOR:
        _mon.deadline = time.monotonic() + (
            C.DANGLING_QUIET if delay is None else delay
        )


def _candidates(links: Iterable[str]) -> dict[str, list[str]]:
    """Real files (not links) with the basename a dangling link used to point at."""
    with _core._cache.lock:
        index = _core._cache.ensure(_core.vdsym.roots(), "none").index
        return _dangling_core.candidate_targets(links, index, _safe_readlink, _gone)


def _repoint_unique(fm, links: Iterable[str]) -> None:
    """Re-point every link that has exactly one candidate to it."""
    candidates = _candidates(links)
    todo = {link: found[0] for link, found in candidates.items() if len(found) == 1}
    _recovery(
        "dangling-update",
        [f"{link} -> {candidate}" for link, candidate in todo.items()],
    )
    done, problems = _dangling_core.repoint_unique_links(
        candidates, _safe_readlink, _link_text, _swap_link
    )
    for problem in problems:
        _LOG.warning("dangling update %s", problem)
    _core._cache.touch(todo)
    _mon.known = (_mon.known or set()) - set(todo)
    fm.notify(
        f"re-pointed {done} dangling link(s)"
        + (f", {len(problems)} failed" if problems else ""),
        bad=bool(problems),
    )


def _list_dangling(fm, links: list[str]) -> None:
    lines = [f"{len(links)} dangling symlink(s):"]
    for link, found in _candidates(links).items():
        lines.append(f"{link} -> {_safe_readlink(link)}")
        lines += [f"    candidate: {path}" for path in found[:3]]
    fm.execute_command("printf '%s\\n' " + shell_quote("\n".join(lines)), flags="-w")


class dangling(Command):
    """:dangling [list|update]

    Opens the dashboard of the symlinks under the VD roots that lead nowhere: one link to each
    dangling link, so you can follow it and fix it. `list` prints them with the real files of
    the same basename (candidates). `update` re-points every link that has exactly one
    candidate, after asking. Checks everything (also remote targets) in the background.
    """

    def execute(self) -> None:
        fm, mode = self.fm, self.arg(1)
        if mode not in ("", "list", "update"):
            return fm.notify("Syntax: dangling [list|update]", bad=True)
        fm.notify("dangling: checking links ...")

        def work():
            result = _compare(60.0, 15.0, force=True)
            return None if result is None else result[1]

        def then(links) -> None:
            if links is None:
                return fm.notify(
                    "cache is busy (warming), try again in a moment", bad=True
                )
            if not links:
                return fm.notify("no dangling symlinks")
            if mode == "":
                return _open_dashboard(fm, links)
            if mode == "list":
                return _list_dangling(fm, links)
            fm.ui.console.ask(
                f"re-point the dangling links that have exactly one candidate ({len(links)} dangling)?"
                " (y / C=cancel)",
                lambda ans: ans in ("y", "Y") and _repoint_unique(fm, links),
                ("c", "C", "y", "Y"),
            )

        run_async(fm, work, then, "dangling")


# --------------------------------------------------------------------------- #
# registration
# --------------------------------------------------------------------------- #

_mon = rhooks.shared(
    "vddangling.monitor3", _dangling_core.MonitorState
)  # 3: core-owned state


def _preflight(cmd, flags, proceed) -> None:
    """Before :vdsym: compare dangling links with the previous check (when the cache is
    refreshed anyway; bounded by C.DANGLING_PREFLIGHT_BUDGET), tell about new ones;
    the cache traversal and target probes run through Ranger's loader because targets can be
    remote. Enter = continue, Esc = abort the command, d = open the dashboard (and abort)."""
    _arm()
    if not C.DANGLING_MONITOR:
        return proceed()
    if "N" not in flags and cmd._mode(flags) in ("validate", "rescan"):
        if _busy(cmd.fm):
            return proceed()
    else:
        return proceed()

    def checked(new) -> None:
        if not new:
            return proceed()

        def answer(ans: str) -> None:
            if ans == "q":
                return
            if ans == "d":
                return _open_dashboard(cmd.fm, sorted(_mon.known or new))
            if ans == "l":
                _list_dangling(cmd.fm, new)
            elif ans == "U":
                _repoint_unique(cmd.fm, new)
            proceed()

        tail = " newly dangling -> dashboard -- Enter=continue / Esc=abort / d=open / l=list / U=re-point"
        short = " newly dangling -> dashboard (Enter/Esc/d/l/U)"
        if len(new) == 1:
            text = fit_text(cmd.fm, "symlink ", fs.basename(new[0]), tail, short)
        else:
            text = fit_text(cmd.fm, f"{len(new)} symlinks", "", tail, short)
        cmd.fm.ui.console.ask(text, answer, ("c", "q", "d", "l", "U"))

    run_async(
        cmd.fm,
        lambda: check_dangling(None, notify=False, budget=C.DANGLING_PREFLIGHT_BUDGET),
        checked,
        "vddangling-preflight",
    )


def _baseline() -> None:
    if _mon.known is None:
        check_dangling(None)  # baseline: what dangles already is not news


_core.hook("preflight", "vddangling", _preflight)
_core.hook("cd", "vddangling", lambda path: _arm())
_core.hook("warm", "vddangling", _baseline)
rhooks.on_tick("vddangling", _tick)
