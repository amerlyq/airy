"""cmd_cd: directory jumpers: cd_shelldir, cd_gitroot, cda, cd_samedur.

## ARCH: all end in fm.cd()/fm.select_file() => history_navi.py wrapper sees them as "jump" (recorded), not "step"
## CONFLICT(history_navi.py): cda flags `l`/`L` (follow symlink) overlap `cd_symlink1` (`cl`): cda resolves
##   the link path textually, cd_symlink1 keeps a strict history chain. Prefer cd_symlink1 for interactive use.
## DEBUG: cd_shelldir reads+truncates _ranger_support.tmpfile("cwd"), written by shell trap (see NOTE:NEED below)
"""

from __future__ import annotations

import glob
import os
import re
from os import path as fs
from typing import ClassVar, cast

from ranger.api.commands import Command

from fmops.base_util import CompletionResult, today_date
from fmops.navigation import resolve_cd_target
from vdbm import config as VDBM_CONFIG

try:
    from plugins._ranger_support import tmpfile
except ModuleNotFoundError:
    from _ranger_support import tmpfile


class cd_realdir(Command):
    """:cd_realdir <directory>

    Enter a directory through its real path and keep the selected basename.
    """

    def execute(self) -> None:
        fm = self.fm
        destination = fs.realpath(self.rest(1) or fm.thisdir.path)
        selected = getattr(fm.thisfile, "basename", None)
        directory = fm.get_directory(destination)

        def restore(_signal=None) -> None:
            if getattr(fm.thisdir, "path", None) != directory.path:
                return
            fm.signal_unbind(restore_handler[0])
            for entry in directory.files or ():
                if entry.basename == selected:
                    directory.move_to_obj(entry.path)
                    break

        restore_handler = [None]
        restore_handler[0] = fm.signal_bind("finished_loading_dir", restore)
        fm.cd(destination)
        if directory.files_all is not None and not directory.loading:
            restore()


# NOTE:NEED: in ~/.bashrc or ~/.zshrc save $PWD (not pwd) on trap EXIT
class cd_shelldir(Command):
    lastdir: ClassVar[str] = tmpfile("cwd")
    """:cd_shelldir
    Goes to path from /tmp/<username>/ranger/cwd
    """

    def execute(self) -> None:
        try:
            fname = self.fm.confpath(cd_shelldir.lastdir)
            with open(fname, "r+") as f:
                path = f.readline().rstrip()
                f.seek(0)
                f.truncate()
        except OSError:
            return self.fm.notify(cd_shelldir.lastdir, bad=True)

        # FIXED: expanded pwd symlink teleporting
        # BUG: cd to symlink dir, open ranger, do "cD" to reduce current dir, enter subshell
        #   -> BAD: again inside symlink dir instead of readlinked one
        if path != fs.realpath(self.fm.thisdir.path) and fs.exists(path):
            self.fm.cd(path)

    def tab(self, tabnum: int) -> CompletionResult:  # pyright: ignore[reportIncompatibleMethodOverride]
        return cast(CompletionResult, self._tab_directory_content())  # Generic function


class cd_gitroot(Command):
    def execute(self) -> None:
        from subprocess import CalledProcessError, check_output

        try:
            # cd fm.thisdir.path
            out = check_output(["git", "rev-parse", "--show-toplevel"])
        except CalledProcessError as error:
            self.fm.notify(f"cd_gitroot: {error}", bad=True)
            return
        else:
            path = out[:-1].decode("utf-8")

        if path != fs.realpath(self.fm.thisdir.path) and fs.exists(path):
            self.fm.cd(path)


# Auto cd
class cda(Command):
    def execute(self) -> None:
        if self.arg(1) and self.arg(1)[0] == "-":
            flags = self.arg(1)[1:]
            path = self.rest(2)
        else:
            flags = ""
            path = self.rest(1)

        date_prefix = today_date() if "M" in flags else ""
        path = resolve_cd_target(path, self.fm.thisdir.path, flags, date_prefix)

        # if not fs.lexists(path):
        #     return self.fm.notify("No such: " + path, bad=True)

        if fs.isdir(path):
            self.fm.cd(path)
        elif fs.isfile(path) or fs.islink(path):
            self.fm.select_file(path)
        else:
            self.fm.select_file(path)


class cd_samedur_ji(Command):
    """:cd_samedur

    Select first matching file across configured same-duration roots
    with pattern *／<basename of cursor file> (U+FF0F = flattened path separator).
    """

    root_glob: ClassVar[str] = VDBM_CONFIG.SAMEDUR_ROOT_GLOB

    def execute(self) -> None:
        from subprocess import CalledProcessError, check_output

        f = self.fm.thisfile
        if f is None:
            return

        roots = glob.glob(self.root_glob)
        if not roots:
            return self.fm.notify(
                f"cd_samedur: No directories match {self.root_glob}", bad=True
            )

        # Escape special characters *?[\ for find(1) -name glob
        pat = "*／" + re.sub(r"([*?\[\\])", r"\\\1", f.basename)

        try:
            # Pass all resolved roots directly to find
            out = check_output(["find"] + roots + ["-name", pat, "-print"], text=True)
        except CalledProcessError as e:
            return self.fm.notify(f"cd_samedur: {e}", bad=True)

        lines = out.splitlines()
        if lines:
            self.fm.select_file(lines[0])
        else:
            self.fm.notify(f"cd_samedur: No matching file found for '{f.basename}'.")


class cd_samedur(Command):
    """:cd_samedur — dashboard files within duration tolerance across VD cache

    Count 1–4 selects ±200/500/1000/4000 ms; larger counts use ±200 ms.
    """

    tolerances: ClassVar[tuple[int, ...]] = (200, 500, 1000, 4000)

    def execute(self) -> None:
        from plugins.vdlinks import symlink as vdsym
        from vdbm import config as vdconf
        from vdbm import vdprobe

        f = self.fm.thisfile
        if f is None:
            return
        count = self.quantifier or 1
        tolerance = (
            self.tolerances[count - 1]
            if 1 <= count <= len(self.tolerances)
            else self.tolerances[0]
        )
        try:
            source = vdprobe.info(f.path, os.stat(f.path))
        except OSError:
            source = None
        if source is None:
            return self.fm.notify(f"No duration available for {f.basename}.", bad=True)

        target_ms = source[0]
        roots = [root for root in vdsym.vdsym.roots() if fs.isdir(root)]
        if not roots:
            return self.fm.notify("No VD cache roots are available.", bad=True)
        vdprobe.build_duration_index(roots)
        matches = vdprobe.duration_matches(target_ms, tolerance)
        if not matches:
            return self.fm.notify(
                f"No same-duration files within ±{tolerance} ms.", duration=2
            )
        dest = fs.join(vdconf.DASHBOARD_ROOT, "samedur", str(tolerance), f.basename)
        vdsym.make_dashboard(self.fm, matches, dest)
