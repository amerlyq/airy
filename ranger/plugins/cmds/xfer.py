"""cmd_xfer: moving/linking selection around: mvsel, link_orig, paste_relink, paste_flatlink.

## CONFLICT(pasteflow): paste_relink/paste_flatlink bypass :paste entirely (os.symlink on
##   fm.copy_buffer), so pasteflow's cursor-jump callback does not apply to these commands.
## MAPS: `m<any>`/`F`/`D` mvsel | `Y` link_orig | `ps` paste_relink | `py` paste_flatlink
"""

from __future__ import annotations

import os
import shlex
from os import path as fs

from ranger.api.commands import Command

from fmops.symlink import (
    duplicate_link_note,
    link_targets_path,
    relative_if_inside,
    relative_link_target,
    resolve_link_source,
)

try:
    from plugins import pasteflow
except ImportError:
    import pasteflow


class mvsel(Command):
    """:mvsel %any_path

    Move files from current selection to dir on cmdline (OR one of bookmarks)
    """

    def execute(self) -> None:
        dest = self.rest(1)
        self.fm.cut()
        self.fm.paste(dest=dest)
        self.fm.notify(dest)


class link_orig(Command):
    def execute(self) -> None:
        d: str = self.fm.get_macros()["D"]

        failed = 0
        duplicate = 0
        for f in self.fm.thistab.get_selection():
            src: str = resolve_link_source(f.path)
            target: str = fs.join(d, fs.basename(src))
            if fs.abspath(src) == fs.abspath(target):
                continue
            if link_targets_path(target, src):
                duplicate += 1
                continue
            self.fm.execute_command(
                shlex.join(
                    [
                        "ln",
                        "-svt",
                        d,
                        "--backup=numbered",
                        "--",
                        relative_if_inside(src, d),
                    ]
                )
            )
            # MAYBE: notify user if some links had failed (e.g. wrong relative path)
            if not fs.exists(target):
                failed += 1

        self.fm.mark_files(all=True, val=False)
        if duplicate:
            note = duplicate_link_note(duplicate)
            self.fm.notify(note, bad=bool(failed))
        else:
            self.fm.notify("Copied to -> " + d, bad=bool(failed))


# HACK:(annex): insert symlinks with fixed object path
# %ONELINE: map ps eval for l in fm.copy_buffer: os.symlink(fm.fs.relpath(fm.fs.join(l.dirname, os.readlink(l.path)), start=fm.thistab.path), fm.fs.join(fm.thistab.path, l.basename))
class paste_relink(Command):
    """:paste_relink -- re-create symlinks of copy_buffer here, target re-expressed relative to cwd"""

    def execute(self) -> None:
        fm = self.fm
        dst = fm.thistab.path

        def paste(fm) -> None:
            try:
                for l in fm.copy_buffer:
                    text = relative_link_target(l.path, dst)
                    os.symlink(text, fs.join(dst, l.basename))
            except OSError as e:
                fm.notify(f"paste_relink: {e}", bad=True)

        pasteflow.run_custom(fm, paste)


# %ONELINE: map py eval for l in fm.copy_buffer: os.symlink(l.path, fm.fs.join(fm.thistab.path, l.path.replace("/", "⁄")))
class paste_flatlink(Command):
    """:paste_flatlink -- symlink copy_buffer items here, named by full path with "/" -> U+2044 "⁄" """

    def execute(self) -> None:
        fm = self.fm
        dst = fm.thistab.path

        def paste(fm) -> None:
            try:
                for l in fm.copy_buffer:
                    os.symlink(l.path, fs.join(dst, l.path.replace("/", "⁄")))
            except OSError as e:
                fm.notify(f"paste_flatlink: {e}", bad=True)

        pasteflow.run_custom(fm, paste)
