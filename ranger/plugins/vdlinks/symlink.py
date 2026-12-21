"""Ranger adapter for VD symlink search, replacement, and cache lifecycle."""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import sys
import threading
import time
import types
from collections.abc import Sequence
from os import path as fs

from ranger.api.commands import Command
from ranger.ext.shell_escape import shell_quote

from integ.clipboard import read_text, write_text
from vdbm import navigation as _navigation_core
from vdbm import query as _query_core

try:  # ranger imports plugins as `plugins.<name>` with the confdir on sys.path
    from plugins import rhooks
    from vdbm import config as C

    from .util import _gone, _norm, _safe_readlink, replace_link, run_async
except ImportError:  # fallback: the plugin files somewhere on PYTHONPATH
    import rhooks
    from vdbm import config as C

    from .util import _gone, _norm, _safe_readlink, replace_link, run_async

_LOG = logging.getLogger("ranger.vdsym")


# --------------------------------------------------------------------------- #
# hooks other VD plugins register (kept in rhooks.shared: survive a re-exec of this module)
#   preflight  fn(cmd, flags, proceed)   before :vdsym runs (vddangling)
#   cd         fn(path)                  cd() into a VD root
#   warm       fn()                      end of the background cache warm-up
# --------------------------------------------------------------------------- #

HOOKS = rhooks.shared("vdsym.hooks", lambda: {"preflight": {}, "cd": {}, "warm": {}})
_ROTATIONS = rhooks.shared("vdsym.rotations", dict)
# STICKY: id(fm) -> (landed path, needle names). A rotating jump from the cursor basename ("b")
#   lands on a DIFFERENT name (link `some` -> `6-some.mp4`); the next press would then search the
#   new basename and leave the cycle. While the cursor still sits where we landed, reuse the
#   old needles. Any cursor move (= "pressed anything else") invalidates it by path mismatch.
# ALT: key it on ranger's keybuffer/last-command instead -- more precise, but needs a ranger hook.
_STICKY = rhooks.shared("vdsym.sticky", dict)


def hook(kind: str, key: str, fn) -> None:
    HOOKS[kind][key] = fn  # same key replaces: re-exec safe


_NUMERIC = _query_core.NUMERIC_PATTERN


# --------------------------------------------------------------------------- #
# reusable index/cache implementation (kept in vdbm)
# --------------------------------------------------------------------------- #

from vdbm import symlink_index as _index_core

_Dir = _index_core._Dir
_Index = _index_core._Index
_View = _index_core._View
_Cache = _index_core._Cache
_Hit = _index_core._Hit
_pics_dnum = _index_core._pics_dnum
_same_content = _index_core._same_content
_make_rec = _index_core._make_rec
_scan_dir = _index_core._scan_dir
_match = _index_core._match
_drop_moving = _index_core._drop_moving


def _shared_cache() -> _Cache:
    """Keep the cache through an unchanged plugin reload; reset after source edits."""
    try:
        with open(__file__, "rb") as handle:
            stamp = hashlib.sha1(handle.read()).hexdigest()
    except (NameError, OSError):
        stamp = "unknown"
    holder = sys.modules.setdefault("_vdsym_shared", types.ModuleType("_vdsym_shared"))
    cache = getattr(holder, "cache", None)
    if getattr(cache, "stamp", None) != stamp:
        cache = holder.cache = _Cache(stamp, C)
    return cache


_cache = _shared_cache()


def _under_roots(path: str) -> bool:
    return _index_core._under_roots(path, vdsym.roots())


def _vd_root(path: str) -> str | None:
    return _index_core._vd_root(path, vdsym.roots())


def find_hits(
    paths: Sequence[str], wait: float | None = None, dashboards: bool = False
) -> list[_Hit] | None:
    return _index_core.find_hits(
        paths, vdsym.roots(), _cache, wait, dashboards, vdsym.link_roots(), C
    )


def find_backlinks(paths: Sequence[str]) -> list[str]:
    return _index_core.find_backlinks(paths, vdsym.roots(), _cache)


def make_dashboard(
    fm, matches: Sequence[str], dest: str, go: bool = True, track: bool = True
) -> str:
    result = _index_core.make_dashboard(matches, dest, _cache, track)
    if go:
        fm.cd(dest)
    return result


def _print_dismiss() -> tuple[str, str]:
    """Prompt text plus shell read loop for PRINT_DISMISS_KEYS."""
    spec = C.PRINT_DISMISS_KEYS
    label, keys, invalid = _query_core.print_dismiss_spec(spec)
    if invalid:
        _LOG.warning("vdsym: invalid PRINT_DISMISS_KEYS=%r; using any", spec)
    if not keys:
        return " [any key]", "read -sk 1 2>/dev/null || read -rsn 1"
    choices = "|".join(shell_quote(key) for key in sorted(keys))
    return (
        label,
        "while :; do read -sk 1 key 2>/dev/null || read -rsn 1 key; "
        + f'case "$key" in {choices}) break;; esac; done',
    )


# --------------------------------------------------------------------------- #
# :vdsym
# --------------------------------------------------------------------------- #


class vdsym(Command):
    """:vdsym [-a] [-b] [-c] [-d] [-g] [-i] [-j] [-l] [-n] [-p] [-v] [-y]

    Search VD files and their symlink dashboards.
    """

    data_roots = C.DATA_ROOTS
    view_root = C.VIEW_ROOT

    _parsed: tuple[set[str], list[str], str | None] | None = None
    _names_cache: list[str] | None = None
    _touched: set[str] | None = None
    _kpi: dict[str, float | int] = {}

    @classmethod
    def roots(cls, view_only: bool = False) -> tuple[str, ...]:
        roots = (cls.view_root,) if view_only else (cls.view_root,) + cls.data_roots
        return tuple(root for root in roots if root)

    @classmethod
    def link_roots(cls) -> tuple[str, ...]:
        """Where links to a file may live: the VD roots plus the generated dashboards."""
        return cls.roots() + (
            () if C.DASHBOARD_ROOT in cls.roots() else (C.DASHBOARD_ROOT,)
        )

    # -- argument parsing ----------------------------------------------------- #

    def _parse(self) -> tuple[set[str], list[str], str | None]:
        if self._parsed is not None:
            return self._parsed
        self._parsed = _query_core.parse_args(self.rest(1))
        return self._parsed

    def _args(self) -> tuple[set[str], list[str]]:
        flags, names, _ = self._parse()
        return flags, names

    def _dashboard_root(self) -> str | None:
        return self._parse()[2]

    def _name(self) -> str:
        names = self._names()
        return names[0] if names else ""

    def _names(self) -> list[str]:
        if self._names_cache is None:
            self._names_cache = self._compute_names()
        return self._names_cache

    def _compute_names(self) -> list[str]:
        flags, arguments = self._args()
        if arguments:
            return [fs.basename(argument) for argument in arguments]
        if "s" in flags:
            return [entry.basename for entry in self.fm.thistab.get_selection()]
        if "c" in flags:
            try:
                clipboard = read_text(subprocess.run, check=False, text=True)
            except OSError:
                self.fm.notify("xco not available", bad=True)
                return []
            return [fs.basename(line) for line in clipboard.splitlines()]
        if "b" in flags:
            cursor = self.fm.thisfile
            if not cursor:
                return []
            kept = _STICKY.get(id(self.fm))
            if kept and flags & {"r", "B"} and _norm(kept[0]) == _norm(cursor.path):
                return list(kept[1])  # continue the cycle begun from the original name
            return [cursor.basename]
        if "y" in flags:
            return [entry.basename for entry in self.fm.copy_buffer]
        return []

    @staticmethod
    def _normalize(name: str, flags: set[str]) -> str:
        return _query_core.normalize_name(name, flags, C.PICS_EXTS)

    def _paths(self, flags: set[str]) -> list[str]:
        if "s" in flags:
            return [fs.abspath(entry.path) for entry in self.fm.thistab.get_selection()]
        if "y" in flags:
            return [fs.abspath(entry.path) for entry in self.fm.copy_buffer]
        return []

    # -- replace ---------------------------------------------------------------- #

    def _replace_links(
        self, flags: set[str], *, asynchronous: bool = False, started: float = 0.0
    ) -> None:
        source = fs.realpath(self.fm.thisfile.path)
        targets = self._paths(flags)
        if not fs.isfile(source) or len(targets) != 1 or not fs.isfile(targets[0]):
            self.fm.notify(
                "Need one existing cursor file and one yanked file.", bad=True
            )
            if asynchronous:
                self._report_kpi(started, time.perf_counter())
            return
        self._touched = set()
        if not asynchronous:
            self._ask_replace(find_backlinks([source]), source, targets[0], False)
            return

        def finish(links) -> None:
            if links is None:
                self.fm.notify(
                    "vdsym: backlink scan failed; see :display_log", bad=True
                )
            else:
                self._ask_replace(links, source, targets[0], False)
            self._report_kpi(started, time.perf_counter())

        run_async(
            self.fm,
            lambda: find_backlinks([source]),
            finish,
            "vdsym-backlinks",
        )

    def _finish_replace(self) -> None:
        if self._touched:
            _cache.touch(self._touched)
            self._touched = set()

    def _show_links(self, links: list[str]) -> None:
        output = "\n".join(
            f"{link} -> {os.readlink(link)}" for link in links if fs.islink(link)
        )
        self.fm.execute_command("printf '%s\\n' " + shell_quote(output), flags="-w")

    def _ask_replace(
        self, links: list[str], source: str, target: str, automatic: bool
    ) -> None:
        if automatic:
            for link in links:
                self._replace_one(link, source, target)
            return self._finish_replace()
        if not links:
            return self._finish_replace()
        link, *remaining = links
        current = _safe_readlink(link) or "?"
        self.fm.ui.console.ask(
            f"Replace ({len(links)} remaining): {link} -> {current}? (Quit/Yes/No/All/List)",
            lambda answer: self._replace_one_answer(
                answer, link, remaining, source, target
            ),
            ("q", "Q", "y", "Y", "n", "N", "a", "A", "l", "L"),
        )

    def _replace_one_answer(
        self, answer: str, link: str, remaining: list[str], source: str, target: str
    ) -> None:
        answer = answer.lower()
        if answer == "l":
            self._show_links([link] + remaining)
            self._ask_replace([link] + remaining, source, target, False)
        elif answer in ("y", "a"):
            self._replace_one(link, source, target)
            self._ask_replace(remaining, source, target, answer == "a")
        elif answer == "n":
            self._ask_replace(remaining, source, target, False)
        else:
            self._finish_replace()

    def _replace_one(self, link: str, source: str, target: str) -> None:
        if not fs.islink(link) or fs.realpath(link) != source:
            return
        error = replace_link(link, fs.relpath(target, fs.dirname(link)), target)
        if error:
            self.fm.notify(error, bad=True)
        elif self._touched is not None:
            self._touched.add(fs.join(fs.dirname(link), fs.basename(target)))

    # -- search ------------------------------------------------------------------ #

    @staticmethod
    def _mode(flags: set[str]) -> str:
        return _query_core.cache_mode(flags, C.REFRESH)

    def _source_paths(self, flags: set[str]) -> set[str]:
        """Paths the needles were taken from (cursor / selection / yank), if not explicit."""
        _, arguments = self._args()
        if arguments or "c" in flags:
            return set()
        if "s" in flags:
            selection = [entry.path for entry in self.fm.thistab.get_selection()]
        elif "b" in flags:
            selection = []
        elif "y" in flags:
            selection = []
        else:
            selection = []
        cursor = self.fm.thisfile.path if "b" in flags and self.fm.thisfile else None
        yanked = [entry.path for entry in self.fm.copy_buffer] if "y" in flags else []
        return _query_core.source_paths(
            flags, arguments, selection, cursor, yanked, _norm
        )

    def _without_sources(self, matches: list[str], flags: set[str]) -> list[str]:
        """A symlink under the cursor must not 'find' itself (then jump does nothing, silently)."""
        sources = self._source_paths(flags)
        return _query_core.without_sources(matches, sources, _norm)

    def _query_data(
        self, flags: set[str], names: Sequence[str]
    ) -> tuple[list[str], dict[str, float | int], Sequence[str], float]:
        """Return query data only; the Ranger callback applies warnings and actions.

        WHY: validate/rescan may traverse a large or remote root, so command execution sends this
        UI-free work through Ranger's loader instead of waiting on the main thread.
        """
        started = time.perf_counter()
        mode = self._mode(flags)
        roots = self.roots("v" in flags)
        with _cache.lock:
            view = _cache.ensure(roots, mode)
            expanded = time.perf_counter()
            needles = [self._normalize(name, flags) for name in names]
            numeric = _query_core.numeric_queries(needles)
            matches = self._lookup([view.index], needles, flags)
            if numeric:
                known = set(matches)
                matches += [
                    path
                    for path, is_link in _cache.pics(view, numeric)
                    if (is_link or "l" not in flags) and path not in known
                ]
        if mode in (
            "none",
            "visited",
        ):  # the cache may be stale: drop what is gone, whatever the size
            matches = [path for path in matches if not _gone(path)]
        completed = time.perf_counter()
        kpi = {
            "scan": expanded - started,
            "filter": completed - expanded,
            "paths": view.count,
            "matches": len(matches),
        }
        return matches, kpi, roots, completed

    def _matches(self) -> list[str]:
        """Synchronous helper retained for direct adapters and focused integration tests."""
        flags, _ = self._args()
        matches, self._kpi, roots, _completed = self._query_data(flags, self._names())
        self._warn_unreadable(roots)
        return matches

    def _warn_unreadable(self, roots: Sequence[str]) -> None:
        bad = frozenset(
            d
            for d in _cache.unreadable
            if any(d == r or d.startswith(r + os.sep) for r in roots)
        )
        if bad and bad != _cache.reported_unreadable:
            _LOG.warning("vdsym: unreadable directories: %s", sorted(bad))
            self.fm.notify(
                f"{len(bad)} unreadable dir(s): results may be incomplete (:display_log)",
                bad=True,
            )
        _cache.reported_unreadable = bad

    @staticmethod
    def _lookup(sources, needles: list[str], flags: set[str]) -> list[str]:
        return _query_core.lookup(sources, needles, flags)

    def _report_kpi(self, started: float, operation: float) -> None:
        kpi = self._kpi
        _LOG.info(
            "vdsym kpi: total=%.3fs scan=%.3fs filter=%.3fs op=%.3fs paths=%d matches=%d",
            time.perf_counter() - started,
            kpi.get("scan", 0.0),
            kpi.get("filter", 0.0),
            time.perf_counter() - operation,
            kpi.get("paths", 0),
            kpi.get("matches", 0),
        )

    # -- actions ------------------------------------------------------------------- #

    def _dashboard(self, matches: list[str]) -> str:
        root = self._dashboard_root()
        flags, _ = self._args()
        # with a selection the subdir is named after the file under the cursor, not the 1st selected
        cursor = self.fm.thisfile
        name = cursor.basename if "s" in flags and cursor else self._name()
        dest = (
            fs.join(root, name)
            if root is not None
            else fs.join(C.DASHBOARD_ROOT, self.fm.thisfile.relative_path)
        )
        return make_dashboard(self.fm, matches, dest)

    def _yank(self, matches: list[str]) -> None:
        write_text("\n".join(matches), subprocess.run, check=False, text=True)

    def _jump(self, matches: list[str], position: int | None = None) -> None:
        if not matches:
            return
        current = self.fm.thisfile.path
        flags = self._args()[0]
        rotate = bool(flags & {"r", "B"})
        reverse = "B" in flags or (rotate and self.quantifier == 9)
        state = _ROTATIONS.get(id(self.fm))
        target, target_index, alternatives, state = _navigation_core.choose_jump_target(
            current,
            matches,
            state,
            normalize=_norm,
            position=position,
            rotate=rotate,
            reverse=reverse,
            fallback=lambda: self._jump_fallback(
                matches, current, fs.realpath(current)
            ),
        )
        _ROTATIONS[id(self.fm)] = state
        self.fm.select_file(target)
        if rotate and "b" in flags:
            _STICKY[id(self.fm)] = (target, self._names())
        else:
            _STICKY.pop(id(self.fm), None)
        if "o" in self._args()[0]:
            self.fm.move(right=1)
        if alternatives > 1:
            self.fm.notify(f"MULTI ({target_index}/{alternatives})")

    def _jump_fallback(
        self, matches: list[str], current: str, current_real: str
    ) -> str:
        dashboard_match = next(
            (
                fs.join(self.fm.thisdir.path, entry.basename)
                for entry in self.fm.thisdir.files or ()
                if entry.is_link and fs.realpath(entry.path) == current_real
            ),
            None,
        )
        return dashboard_match or matches[0]

    def _print(
        self, matches: list[str], flags: set[str], names: Sequence[str] | None = None
    ) -> None:
        needles = [
            self._normalize(name, flags)
            for name in (self._names() if names is None else names)
        ]
        output = _query_core.format_matches(
            matches,
            needles,
            ignore_case="i" in flags,
            highlight_rest=C.PRINT_HIGHLIGHT == "rest",
        )
        dismiss, read = _print_dismiss()
        self.fm.execute_command(
            "printf '%b\\n' "
            + shell_quote(output)
            + "; printf '%s' "
            + shell_quote(dismiss)
            + "; "
            + read
        )

    def execute(self) -> None:
        """Run the PREFLIGHT hooks (vddangling: tell about newly dangling links; each calls
        proceed() to go on, maybe after a prompt, or not at all to abort), then the command."""
        try:
            flags, _ = self._args()
        except ValueError as error:
            self.fm.notify(f"vdsym: {error}", bad=True)
            return
        if not C.DATA_ROOTS and not fs.isdir(self.view_root):
            self.fm.notify(
                "vdsym: configure VDBM_VIEW_ROOT or VDBM_DATA_ROOTS", bad=True
            )
            return
        pending = list(HOOKS["preflight"].values())

        def step() -> None:
            if not pending:
                return self._execute(asynchronous=True)
            fn = pending.pop(0)
            called: list[bool] = []

            def proceed() -> None:
                if not called:  # a prompt answered twice must not run the command twice
                    called.append(True)
                    step()

            fn(self, flags, proceed)

        step()

    def _finish_matches(
        self,
        matches: list[str],
        flags: set[str],
        names: Sequence[str],
        started: float,
        operation: float,
    ) -> None:
        if not matches and "a" not in flags and "p" not in flags:
            self.fm.notify(f"No matches for '{names[0]}'.", duration=1, bad=True)
            self._report_kpi(started, operation)
            return
        if "a" in flags:
            if not matches:
                self.fm.notify(f"No matches for '{names[0]}'.", duration=1, bad=True)
            elif len(matches) == 1:
                self._jump(matches, self.quantifier)
            else:
                self._dashboard(matches)
        elif "x" in flags:
            self._yank(matches)
        elif "d" in flags:
            self._dashboard(matches)
        elif "p" in flags:
            if "r" in flags and matches:
                current = self.fm.thisfile.path
                if current in matches:
                    matches = [matches[(matches.index(current) + 1) % len(matches)]]
                else:
                    matches = [matches[0]]
            self._print(matches, flags, names)
        elif "j" in flags:
            self._jump(matches, self.quantifier)
        else:
            self.fm.select_file(matches[0])
            if "o" in flags:
                self.fm.move(right=1)
        self._report_kpi(started, operation)

    def _execute(self, *, asynchronous: bool = False) -> None:
        started = time.perf_counter()
        try:
            flags, _ = self._args()
        except ValueError as error:
            self.fm.notify(f"vdsym: {error}", bad=True)
            return
        if flags & {"q", "Q"} and not flags & set("adjopxR"):
            if asynchronous:

                def refreshed(result) -> None:
                    if result is None:
                        self.fm.notify(
                            "vdsym: index refresh failed; see :display_log", bad=True
                        )
                    else:
                        _matches, self._kpi, roots, _completed = result
                        self._warn_unreadable(roots)
                    self._report_kpi(started, time.perf_counter())

                run_async(
                    self.fm,
                    lambda: self._query_data(flags, ()),
                    refreshed,
                    "vdsym-refresh",
                )
            else:
                self._matches()
                self._report_kpi(started, time.perf_counter())
            return
        if "R" in flags:
            self._replace_links(flags, asynchronous=asynchronous, started=started)
            if not asynchronous:
                self._report_kpi(started, time.perf_counter())
            return
        names = self._names()
        if len(names) > 1 and "m" not in flags:
            self.fm.notify("Source has multiple needles; use --multiple.", bad=True)
            self._report_kpi(started, time.perf_counter())
            return
        if not names:
            self.fm.notify(
                "Use --basename, --clipboard, or an explicit name.",
                duration=1,
                bad=True,
            )
            self._report_kpi(started, time.perf_counter())
            return
        if asynchronous:
            source_paths = self._source_paths(flags)

            def searched(result) -> None:
                if result is None:
                    self.fm.notify("vdsym: search failed; see :display_log", bad=True)
                    self._report_kpi(started, time.perf_counter())
                    return
                matches, self._kpi, roots, _completed = result
                self._warn_unreadable(roots)
                matches = _query_core.without_sources(matches, source_paths, _norm)
                self._finish_matches(
                    matches, flags, names, started, time.perf_counter()
                )

            run_async(
                self.fm,
                lambda: self._query_data(flags, names),
                searched,
                "vdsym-search",
            )
            return
        matches = self._without_sources(self._matches(), flags)
        self._finish_matches(matches, flags, names, started, time.perf_counter())


# --------------------------------------------------------------------------- #
# cd signal: optional warm-up + "visited" bookkeeping (a signal via rhooks.on_cd, NOT a
# Tab.enter_dir wrapper: history_navi inspects the caller frame of enter_dir and must stay the
# outermost wrapper)
# --------------------------------------------------------------------------- #


def _warm() -> None:
    try:
        roots = vdsym.roots()
        _cache.ensure(roots)
        _cache.ensure(roots[:1])  # view-only index used by --modifiers=view
        for fn in list(
            HOOKS["warm"].values()
        ):  # was: dangling baseline (see vddangling)
            fn()
    except Exception:
        _LOG.exception("vdsym warm-up failed")


def _on_cd(path: str) -> None:
    if not _under_roots(path):
        return
    _cache.visited.add(path)
    _cache.visited.add(fs.realpath(path))
    for fn in list(HOOKS["cd"].values()):  # was: _arm() of the dangling timer
        fn(path)
    if C.WARM_ON_CD and not _cache.warmed:
        _cache.warmed = True
        threading.Thread(target=_warm, name="vdsym-warm", daemon=True).start()


rhooks.on_cd("vdsym", _on_cd)
