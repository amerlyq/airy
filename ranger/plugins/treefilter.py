"""treefilter: tree-preserving recursive search filter for ranger (>= 1.9).

    :tfilter_fd [fd flags] [PATTERN]     match names     (runs `fd`)
    :tfilter_rg [rg flags] PATTERN       match contents  (runs `rg`)
    :tfilter_undo [-a]

Flags are forwarded to fd/rg unchanged, except ones that would break parsing
of the result (-x/-l/--json/...; rejected with a message). Don't pass search
paths: the scope is chosen for you:

  * marked files/dirs, if any, else what the current dir shows right now
    (hidden/:filter/filter_stack/earlier treefilters all apply)
  * passed to fd/rg as paths when that is possible, else whole cwd + post-filter

Result: the tree shows only matches and the dirs leading to them, at every
depth. Searches run asynchronously through ranger's loader (^C / :abort stops).
Treefilters nest: each new one narrows the previous.

:tfilter_undo  in the dir where a search started -> drop the newest layer;
               in a filtered subdir -> toggle filtering of that dir only
               (see its other files, go up, enter the next match dir);
        -a     drop every layer that covers the current dir.
"""

import os
import shlex
import shutil
import subprocess
import tempfile
import threading
import time

from ranger.api.commands import Command
from ranger.container.directory import Directory
from ranger.core.loader import Loadable
from integ import treefilter as _filter_core

ARG_BYTES = _filter_core.ARG_BYTES  # max total size of path arguments handed to fd/rg

_stack = []  # active _Session layers, oldest first

_RULES = _filter_core.RULES


# --- layers -----------------------------------------------------------------


_Session = _filter_core.FilterSession
_within = _filter_core.within
_live = _filter_core.live


def _applicable(path):
    return _filter_core.applicable(_stack, path)


_orig = getattr(Directory.refilter, "_orig", Directory.refilter)


def _refilter(self):
    # Keep Ranger's normal refilter path untouched until a treefilter applies.
    # Inactive layers are common after searches in other tabs/directories.
    applicable = _applicable(self.path)
    if not applicable and not any(isinstance(f, _Session) for f in self.filter_stack):
        return _orig(self)
    stack = self.filter_stack  # other entries (:filter_stack, ...) are kept
    stack[:] = [f for f in stack if not isinstance(f, _Session)]
    stack.extend(applicable)
    _orig(self)


_refilter._orig = _orig
Directory.refilter = _refilter


def _refresh(fm):
    for d in list(fm.directories.values()):
        d.refilter()


# --- flags and planning -----------------------------------------------------


_scan = _filter_core.scan_flags


def _plan(fm, tool, tokens):
    """Adapt Ranger's visible entries to the reusable fd/rg planner."""
    directory = fm.thisdir
    marked = [
        _filter_core.SearchEntry(item.path, item.basename, item.is_directory)
        for item in directory.marked_items
    ]
    visible_objects = list(directory.files)
    visible = [
        _filter_core.SearchEntry(item.path, item.basename, item.is_directory)
        for item in visible_objects
    ]
    all_count = len(directory.files_all or visible_objects)
    return _filter_core.plan_search(
        tool,
        tokens,
        marked,
        visible,
        all_count,
        executable=shutil.which(tool),
    )


# --- async search -----------------------------------------------------------


class _Job:
    """One fd/rg process; stdout drained by a thread, stderr to a tempfile."""

    def __init__(self, cmd, root, only):
        self.only, self.buf, self.n = only, bytearray(), 0
        self.err = tempfile.TemporaryFile()
        self.proc = subprocess.Popen(
            cmd,
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=self.err,
        )
        self.thread = threading.Thread(target=self._drain, daemon=True)
        self.thread.start()

    def _drain(self):
        while True:
            chunk = self.proc.stdout.read1(1 << 16)
            if not chunk:
                return
            self.buf += chunk
            self.n += chunk.count(b"\0")

    @property
    def done(self):
        return self.proc.poll() is not None and not self.thread.is_alive()

    def stderr(self):
        self.err.seek(0)
        return self.err.read().decode(errors="replace").strip()

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()


class _Search(Loadable):
    """Loader item: waits for the jobs, then builds and applies the layer."""

    progressbar_supported = True  # indeterminate: fd/rg report no totals

    def __init__(self, fm, tool, root, jobs, names, label):
        Loadable.__init__(self, self._run(), "tfilter_%s: %s" % (tool, label))
        self.fm, self.tool, self.root = fm, tool, root
        self.jobs, self.names, self.label = jobs, names, label
        self.t0 = time.monotonic()

    def destroy(self):
        for j in self.jobs:
            j.kill()

    def _ok(self, p):
        """Is `p` visible through the names restriction and older layers?"""
        return _filter_core.result_allowed(p, self.root, self.names, _stack)

    def _run(self):
        ok_codes = (0, 1) if self.tool == "rg" else (0,)  # rg: 1 = no match
        while not all(j.done for j in self.jobs):
            t = time.monotonic() - self.t0
            self.percent = 100 * abs(t % 2 - 1)  # bouncing bar
            self.description = "tfilter_%s: %d found, %.1fs" % (
                self.tool,
                sum(j.n for j in self.jobs),
                t,
            )
            time.sleep(0.005)
            yield
        for j in self.jobs:
            if j.proc.returncode not in ok_codes and not j.buf:
                self.fm.notify(
                    "tfilter_%s: %s" % (self.tool, j.stderr() or "failed"), bad=True
                )
                return
        matches, full, n = [], set(), 0
        for j in self.jobs:
            for raw in bytes(j.buf).split(b"\0"):
                n += 1
                if n % 2048 == 0:
                    yield
                if not raw:
                    continue
                p = os.path.normpath(os.path.join(self.root, os.fsdecode(raw)))
                if (j.only is None or p in j.only) and self._ok(p):
                    matches.append(p)
                    if self.tool == "fd" and os.path.isdir(p):
                        full.add(p)  # matched dir: show it whole
        if not matches:
            self.fm.notify("tfilter_%s: no matches" % self.tool, bad=True)
            return
        allowed = _filter_core.tree_paths(self.root, matches)
        _stack.append(_Session(self.root, allowed, full, self.label))
        _refresh(self.fm)
        self.fm.notify(
            "tfilter_%s: %d matches in %.1fs"
            % (self.tool, len(matches), time.monotonic() - self.t0)
        )


def _start(cmd, tool):
    fm = cmd.fm
    jobs = []
    try:
        tokens = shlex.split(cmd.rest(1))
        if not tokens:
            raise ValueError("usage: tfilter_%s [%s flags] PATTERN" % (tool, tool))
        specs, names = _plan(fm, tool, tokens)
        root = fm.thisdir.path
        for c, only in specs:
            jobs.append(_Job(c, root, only))
    except (ValueError, RuntimeError, OSError) as e:
        for j in jobs:
            j.kill()
        return fm.notify("tfilter_%s: %s" % (tool, e), bad=True)
    fm.loader.add(_Search(fm, tool, root, jobs, names, shlex.join(tokens)))
    fm.notify("tfilter_%s: searching (^C aborts)" % tool)


class tfilter_fd(Command):
    """:tfilter_fd [fd flags] [PATTERN]

    Filter the tree to entries whose names match (fd). Scope: marked entries,
    else what the current dir shows. fd's default ignore/hidden rules apply
    (use -H/-I/-u). Matched dirs are shown whole.
    """

    def execute(self):
        _start(self, "fd")


class tfilter_rg(Command):
    """:tfilter_rg [rg flags] PATTERN

    Filter the tree to files whose contents match (rg -l). Scope: marked
    entries, else what the current dir shows. --files-without-match inverts.
    """

    def execute(self):
        _start(self, "rg")


class tfilter_undo(Command):
    """:tfilter_undo [-a]

    Search root: drop the newest layer. Filtered subdir: toggle filtering of
    that dir only. -a: drop all layers covering the current dir.
    """

    def execute(self):
        fm, path = self.fm, self.fm.thisdir.path
        within = [s for s in _stack if _within(path, s.root)]
        here = [s for s in within if s.root == path]
        if not within:
            return fm.notify("tfilter: nothing to undo", bad=True)
        if "-a" in self.args[1:]:
            for s in within:
                _stack.remove(s)
        elif here:
            _stack.remove(here[-1])
        elif all(path in s.released for s in within):
            for s in within:
                s.released.discard(path)
        else:
            for s in within:
                s.released.add(path)
        _refresh(fm)
