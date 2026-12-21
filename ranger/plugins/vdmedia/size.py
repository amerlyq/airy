"""
dcsize — ranger plugin for recursive size calculation with linemode/sort/filter/undo.

════════════════════════════════════════════════════════════════════════════════
MODES
────────────────────────────────────────────────────────────────────────────────
  file   no-symlink  regular files only; all symlinks skipped at every level
  all    all         regular files + symlinks; file-symlinks counted with target
                 size; dir-symlinks descended with (dev,ino) loop guard;
                 broken links counted 1 with link size
  video          only regular (non-link) files in EXTS whose first video
                 track format matches SPEC; configured by codec= argument

════════════════════════════════════════════════════════════════════════════════
LINEMODES
────────────────────────────────────────────────────────────────────────────────
  dc{file,all,video} applied ONLY to dir entries in current pwd.
  Files in pwd: linemode never changed by dc*.
  Contents of subdirs: never touched.
  Format: dcfile dirs → "(*n) size"   dcall dirs → "(n) size".
  dcvideo dirs → "(n*codec) size" or "(n!codec) size".
  Files → "size".  n = matched file count.
  cursor / 1dc*: only the entry under cursor updated; others unchanged.
  Without explicit selection, only entries visible after current filters are used.
  Explicit .get_selection() overrides the visible-entry set.

════════════════════════════════════════════════════════════════════════════════
SORTING
────────────────────────────────────────────────────────────────────────────────
  sort keys dc{file,all,video}: largest first; uncomputed entries sort to end (size 0).
  Activated by the sort argument; setlocal sort is applied to current dir.
  Restored by dcu.
  Restore order: setlocal (if original sort was local) → fallback to set.

════════════════════════════════════════════════════════════════════════════════
FILTERING  (DcFilter — at most one per pwd, mode updated in-place)
────────────────────────────────────────────────────────────────────────────────
  mode file/all — always applied when running dcfile/dcall:
    dirs:  hidden only with hide_empty and computed count == 0
    files: always pass  →  unhides any files hidden by a previous dcvideo
  mode video — applied only when filter argument given:
    dirs:  hidden only with hide_empty and computed count == 0
    files: hidden if codec does not match SPEC
  Switching file/all → video: DcFilter.mode updated, file-hiding reactivated.
  Switching video → file/all: DcFilter.mode updated, file-hiding cleared.
  dcvideo without filter: any existing DcFilter removed.

════════════════════════════════════════════════════════════════════════════════
EMPTY DIRECTORIES
────────────────────────────────────────────────────────────────────────────────
  hide_empty argument enables hiding dirs with computed count == 0.
  Without hide_empty, zero-size dirs stay visible.
  File-hiding in video mode is independent of hide_empty.

════════════════════════════════════════════════════════════════════════════════
UNDO  (dcu → :dcsize undo)
────────────────────────────────────────────────────────────────────────────────
  Snapshot taken before the FIRST dc* run in a pwd; subsequent runs reuse
  the same snapshot so dcu always reverts to the pre-dc* state.
  Restores:
    • pwd and visible child sort+sort_reverse settings, pwd filter_stack
    • per-entry linemode and SIZES for every item in pwd (all three modes)
    • filter_stack of every already-loaded subdir of pwd
  Clears snapshot on restore; next dc* re-snapshots fresh.
  Notifies if no snapshot exists for this pwd.

════════════════════════════════════════════════════════════════════════════════
CURSOR MODE
────────────────────────────────────────────────────────────────────────────────
  Triggered by cursor argument or count prefix (1dcfile, 2dcvideo, …).
  Computes only the item under the cursor; only its linemode is updated.
  If sort or filter is requested, all cwd files are computed too.

════════════════════════════════════════════════════════════════════════════════
CODEC ARGUMENT
────────────────────────────────────────────────────────────────────────────────
  codec=a,b        match any format in set (case-insensitive)
  codec=!a,!b      exclude listed formats; pass anything else
  Mixed:           codec=hevc,!avc
  Compared against pymediainfo first video track Format field.
  Changing codec spec clears all cached v SIZES.
  Default: AV1

════════════════════════════════════════════════════════════════════════════════
PERSISTENT CACHE
────────────────────────────────────────────────────────────────────────────────
  vdprobe sqlite cache (vdprobe.CACHE_PATH), shared with vddur + the CLI:
  • per file (codec/duration): keyed by inode, valid while mtime_ns+size match;
    survives restarts and moving/renaming files.
  • per directory (own entries: subdirs, symlinks, .mp4 names, regular-file total):
    keyed by dir inode, valid while the DIRECTORY mtime is unchanged, so an
    unchanged directory costs ONE stat instead of a readdir + stat per file.
    video mode still stats every .mp4 (exact for in-place re-encodes);
    file/all totals are trusted for TRUST seconds (in-place edits of a file do
    not change its directory's mtime) -- add `fresh` to bypass the directory cache.
  SIZES and SNAP are in-memory only.

════════════════════════════════════════════════════════════════════════════════
MAPPINGS  (rc.conf)
────────────────────────────────────────────────────────────────────────────────
  map dcf  dcsize file sort
  map dca  dcsize all sort
  map dcv  dcsize video sort filter codec=AV1
  map dcF  dcsize file sort hide_empty
  map dcA  dcsize all sort hide_empty
  map dcV  dcsize video sort filter hide_empty codec=AV1
  map dcu  dcsize undo

════════════════════════════════════════════════════════════════════════════════
KNOWN LIMITATIONS
────────────────────────────────────────────────────────────────────────────────
  • Hardlinks double-counted.
  • file/all totals may lag in-place file edits by up to TRUST (use `fresh`).
  • Only EXTS files codec-checked (default: .mp4).
  • Tree scans run in Ranger's worker pool, with progress updates on the UI thread; cold or
    remote filesystem reads still determine how long the operation takes.
  • SIZES and SNAP lost on restart.
  • setlocal path restore may break on paths with spaces (ranger cmd parser).
  • fm.settings._local is private; check on ranger upgrades.
════════════════════════════════════════════════════════════════════════════════
"""

import logging
import os
import re
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from threading import Event

from ranger.api import register_linemode
from ranger.api.commands import Command
from ranger.container.directory import Directory
from ranger.core.linemode import LinemodeBase
from ranger.core.loader import Loadable
from ranger.ext.human_readable import human_readable

from vdbm import tree_size as _tree_size_core
from vdbm import vdprobe

_LOG = logging.getLogger("ranger.dcsize")

SNAP = {}  # pwd.path -> snapshot dict

_MAX_WORKERS = 8
MODES = _tree_size_core.MODES
_SIZES = _tree_size_core.TreeSizeService(
    probe_lookup=vdprobe.lookup,
    probe_many=vdprobe.many,
    dir_get=vdprobe.dir_get,
    dir_put=vdprobe.dir_put,
)
SIZES = _SIZES.values  # Ranger linemodes and undo snapshots read core-owned results.


class _DcsizeLoader(Loadable):
    """Ranger loader adapter; tree scans and codec policy live in ``vdbm.tree_size``."""

    progressbar_supported = True

    def __init__(self, fm, todo, mode, on_result, on_finish):
        self.fm = fm
        self.todo = todo
        self.mode = mode
        self.on_result = on_result
        self.on_finish = on_finish
        self.cancelled = Event()
        self._vdsym_monitor = None
        self.percent = 0
        Loadable.__init__(self, self.generate(), "dcsize: calculating")

    def destroy(self):
        self.cancelled.set()
        super().destroy()
        generator = self.load_generator
        if generator is not None:
            generator.close()

    def generate(self):
        if not self.todo:
            self.on_finish()
            return
        self._vdsym_monitor = _pause_vdsym_monitor(self.mode)
        executor = ThreadPoolExecutor(max_workers=min(_MAX_WORKERS, len(self.todo)))
        try:
            jobs = {
                executor.submit(
                    _SIZES.tree, entry.path, self.mode, True, self.cancelled
                ): entry
                for entry in self.todo
            }
            pending = set(jobs)
            done_count = 0
            while pending and not self.cancelled.is_set():
                finished, pending = wait(
                    pending, timeout=0.05, return_when=FIRST_COMPLETED
                )
                if not finished:
                    waiting = ", ".join(
                        os.path.basename(jobs[future].path)
                        for future in list(pending)[:2]
                    )
                    self.description = (
                        f"dcsize: {done_count}/{len(self.todo)}; "
                        f"pending {len(pending)} ({waiting})"
                    )
                    yield
                    continue
                for future in finished:
                    if self.cancelled.is_set():
                        break
                    entry = jobs[future]
                    self.on_result(entry, future.result())
                    done_count += 1
                    self.percent = done_count * 100.0 / len(self.todo)
                    self.description = f"dcsize: {done_count}/{len(self.todo)}"
                    yield
            if self.cancelled.is_set():
                for future in pending:
                    future.cancel()
                return
            self.on_finish()
        finally:
            executor.shutdown(
                wait=not self.cancelled.is_set(),
                cancel_futures=self.cancelled.is_set(),
            )
            _restore_vdsym_monitor(self._vdsym_monitor)


def _pause_vdsym_monitor(mode):
    """Pause the expensive background monitor while video probing owns the worker pool."""
    if mode != "video":
        return None
    try:
        from vdbm import config

        old = config.DANGLING_MONITOR
        config.DANGLING_MONITOR = False
        return config, old
    except Exception as error:
        _LOG.warning("dcsize: unable to pause dangling monitor: %s", error)
        return None


def _restore_vdsym_monitor(state):
    if state is None:
        return
    vdconf, old = state
    vdconf.DANGLING_MONITOR = old
    if old:
        try:
            try:
                from plugins.vdlinks import dangling as vddangling
            except ImportError:
                from ..vdlinks import dangling as vddangling

            vddangling._arm(30.0)
        except Exception as error:
            _LOG.warning("dcsize: unable to re-arm dangling monitor: %s", error)


# ── filter ────────────────────────────────────────────────────────────────────

DcFilter = _tree_size_core.SizeFilter


def _set_filter(d, mode, hide_empty):
    """Update existing DcFilter in-place or append a new one."""
    for x in d.filter_stack:
        if isinstance(x, DcFilter):
            x.mode = mode
            x.hide_empty = hide_empty
            return
    d.filter_stack.append(DcFilter(mode, hide_empty, _SIZES.get, _SIZES.cached))


def _remove_filter(d):
    for x in [x for x in d.filter_stack if isinstance(x, DcFilter)]:
        d.filter_stack.remove(x)


# ── snapshot ──────────────────────────────────────────────────────────────────


def _snap_sort(fm, d):
    """Detect local vs global sort. Returns (sort, rev, is_local).
    Uses fm.settings._local (private attr — check on ranger upgrades)."""
    try:
        local = fm.settings._local.get(d.path, {})
        if "sort" in local:
            return (
                local["sort"],
                local.get("sort_reverse", fm.settings.sort_reverse),
                True,
            )
    except (AttributeError, KeyError):
        pass
    return fm.settings.sort, fm.settings.sort_reverse, False


def _snap_local_sort(fm, path):
    local = getattr(fm.settings, "_localsettings", {}).get(re.escape(path) + "$", {})
    return {k: local[k] for k in ("sort", "sort_reverse") if k in local}


def _snapshot(fm, d):
    files = d.files_all or []
    sort, rev, is_local = _snap_sort(fm, d)
    paths = [d.path] + [f.path for f in files if f.is_directory]
    fdirs = getattr(fm, "directories", {})
    subdirs = {}
    for f in files:
        if f.is_directory and f.path in fdirs:
            sub = fdirs[f.path]
            subdirs[f.path] = {"filt": list(sub.filter_stack)}
    return dict(
        sort=sort,
        rev=rev,
        sort_is_local=is_local,
        local_sorts={p: _snap_local_sort(fm, p) for p in paths},
        filt=list(d.filter_stack),
        lm={f.path: f.linemode for f in files},
        sizes={m: {f.path: SIZES[m].get(f.path) for f in files} for m in MODES},
        subdirs=subdirs,
    )


def _restore_sort(fm, d, sn):
    sort = sn["sort"]
    rev = str(sn["rev"]).lower()  # 'true' / 'false'
    if sn.get("sort_is_local"):
        try:
            # OR: _set_local_sort(fm, d.path, sort, rev == "true")
            fm.execute_console(f"setlocal path={d.path} sort={sort}")
            fm.execute_console(f"setlocal path={d.path} sort_reverse={rev}")
            return
        except Exception:
            pass
    fm.execute_console(f"set sort={sort}")
    fm.execute_console(f"set sort_reverse={rev}")


def _set_local_sort(fm, path, sort):
    # """Write cwd-local sort settings without signaling every loaded directory."""
    # pattern = re.escape(path) + "$"
    fm.execute_console(f"setlocal path={path} sort={sort}")
    fm.execute_console(f"setlocal path={path} sort_reverse=False")


def _restore_local_sorts(fm, sn):
    settings = getattr(fm.settings, "_localsettings", {})
    for path, saved in sn.get("local_sorts", {}).items():
        key = re.escape(path) + "$"
        if saved:
            local = settings.setdefault(key, {})
            local.update(saved)
        else:
            # Keep the empty pattern alive. Settings.get() can otherwise see
            # the key while this restore removes it and raise KeyError.
            local = settings.get(key)
            if local is not None:
                local.pop("sort", None)
                local.pop("sort_reverse", None)


# ── command ───────────────────────────────────────────────────────────────────


class dcsize(Command):
    """:dcsize <file|all|video|undo> [sort] [filter] [cursor] [fresh] [codec=…]
    count prefix (1dc*) implies cursor."""

    def _undo(self, d):
        sn = SNAP.pop(d.path, None)
        if sn is None:
            return self.fm.notify("dcsize: nothing to undo here")
        for f in d.files_all or []:
            if f.path in sn["lm"]:
                f.linemode = sn["lm"][f.path]
        for m, dd in sn["sizes"].items():
            for p, v in dd.items():
                if v is None:
                    SIZES[m].pop(p, None)
                else:
                    SIZES[m][p] = v
        d.filter_stack[:] = sn["filt"]
        fdirs = getattr(self.fm, "directories", {})
        for spath, sstate in sn.get("subdirs", {}).items():
            if spath in fdirs:
                sub = fdirs[spath]
                sub.filter_stack[:] = sstate["filt"]
                if sub.files_all is not None:
                    sub.refilter()
        _restore_local_sorts(self.fm, sn)
        _restore_sort(self.fm, d, sn)
        if d.files_all is not None:
            d.refilter()
        d.sort()
        self.fm.ui.redraw_main_column()

    def execute(self):
        mode = self.arg(1)
        d = self.fm.thisdir

        if mode == "undo":
            return self._undo(d)
        if mode not in MODES:
            return self.fm.notify(
                "dcsize: mode must be file|all|video or undo", bad=True
            )
        if d.path not in SNAP:
            SNAP[d.path] = _snapshot(self.fm, d)

        opts, codec = set(), None
        for a in self.args[2:]:
            if a.startswith("codec="):
                codec = a[6:]
            else:
                opts.add(a)
        if mode == "video" and codec is not None:
            _SIZES.set_codec_spec(codec)

        _SIZES.reset_metrics()
        if mode == "video":
            vdprobe.stats[:] = [0, 0]
        _SIZES.fresh = "fresh" in opts
        t0 = time.perf_counter()

        name = "dc" + mode
        cursor = self.quantifier is not None or "cursor" in opts
        # d.files is the post-filter view. Never submit d.files_all here.
        visible = d.files or []
        marked = list(getattr(d, "marked_items", ()) or ())
        selected = list(self.fm.thistab.get_selection()) if marked else []
        selection = _tree_size_core.select_size_entries(
            visible,
            selected,
            self.fm.thisfile,
            marked=bool(marked),
            cursor=cursor,
            refresh_view="sort" in opts or "filter" in opts,
        )
        todo = selection.entries
        dirs = selection.directories
        for f in dirs:
            f.linemode = name
        if "sort" in opts:
            # _set_local_sort(self.fm, d.path, name, reverse=False)
            _set_local_sort(self.fm, d.path, name)

        def on_result(f, result):
            SIZES[mode][f.path] = result
            # f.display_data.clear()
            # if f.is_directory:
            #     f.set_linemode(name)
            ## DISABLED: sort-signal-storm
            ##   8 _set_local_sort calls -> 37,111 Directory.sort calls —> 37,111 signal callbacks
            # if f.is_directory:
            #     if "sort" in opts:
            #         child_sort = "sizeclips" if mode == "video" else name
            #         if f.path in getattr(self.fm, "directories", {}):
            #             _set_local_sort(self.fm, f.path, child_sort)

        def on_finish():
            vdprobe.flush()
            cache_hits, cache_misses = vdprobe.stats if mode == "video" else (0, 0)
            self.fm.notify(
                f"dcsize {mode}: {time.perf_counter() - t0:.1f}s  dirs "
                f"{_SIZES.dir_hits} cached/{_SIZES.dir_scans} read"
                + (
                    f"  codec {cache_hits} hits/{cache_misses} probed"
                    if mode == "video"
                    else ""
                )
            )
            hide_empty = "hide_empty" in opts
            had_dc_filter = any(isinstance(x, DcFilter) for x in d.filter_stack)
            if mode in ("file", "all"):
                if "filter" in opts or hide_empty:
                    _set_filter(d, mode, hide_empty)
                else:
                    _remove_filter(d)
            elif "filter" in opts:  # video with filter
                _set_filter(d, mode, hide_empty)
            else:  # video without filter
                _remove_filter(d)
            refresh = "sort" in opts or "filter" in opts or hide_empty or had_dc_filter
            if refresh and d.files_all is not None:
                d.refilter()
            if refresh:
                d.sort()
            # for f in d.files_all or []:
            #     if f.is_directory and f.path in SIZES[mode]:
            #         f.set_linemode(name)
            #         f.display_data.clear()
            self.fm.ui.redraw_main_column()

        self.fm.loader.add(_DcsizeLoader(self.fm, todo, mode, on_result, on_finish))


# ── linemodes + sort keys ─────────────────────────────────────────────────────


def _mk(mode):
    @register_linemode
    class _L(LinemodeBase):
        name = "dc" + mode

        def filetitle(self, fobj, metadata):
            return fobj.relative_path

        def infostring(self, fobj, metadata):
            r = SIZES[mode].get(fobj.path)
            if r is None:
                return ""
            s = human_readable(r[1])
            if not fobj.is_directory:
                return s
            if mode == "file":
                label = f"*{r[0]}"
            elif mode == "video":
                label = f"{r[0]}{_tree_size_core.codec_label(_SIZES.codec_spec)}"
            else:
                label = str(r[0])
            return f"({label}) {s}"

    Directory.sort_dict["dc" + mode] = lambda f: -SIZES[mode].get(f.path, (0, 0))[1]


for _m in MODES:
    _mk(_m)

try:
    from ranger.container.settings import ALLOWED_VALUES

    ALLOWED_VALUES["sort"].extend("dc" + m for m in MODES)
except Exception:
    pass
