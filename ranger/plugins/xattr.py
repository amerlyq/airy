"""Ranger command and linemode adapters for filesystem attributes."""

from __future__ import annotations

import sys

import ranger.api
from ranger.api.commands import Command
from ranger.container.fsobject import FileSystemObject
from ranger.core.fm import FM
from ranger.core.linemode import LinemodeBase

from integ.chattr import chattr_command, parse_chattr_spec, read_lsattr, toggle_modes

old_hook_init = ranger.api.hook_init


# BAD: on btrfs partition linemode refreshed only after cursor moves
class xattr(Command):
    """:xattr [-+=!][aAcCdDeijsStTu] <file>

    Change file attributes on a Linux file system
    """

    def xattr_set(self, mode: str, value: str, files: list[str]) -> None:
        # XXX: chattr != os.setxattr
        self.fm.execute_command(chattr_command(mode, value, files))

    def xattr_toggle(self, value: str, files: list[str]) -> None:
        for f in files:
            try:
                current = read_lsattr(f)
            except NotImplementedError as error:
                return self.fm.notify(error, bad=True)
            for mode in toggle_modes(value, current):
                self.xattr_set(mode[0], mode[1:], [f])

    def execute(self) -> None:
        try:
            mod, value = parse_chattr_spec(self.arg(1))
        except ValueError as error:
            return self.fm.notify(str(error), bad=True)
        import shlex

        files = shlex.split(self.rest(2))

        if files:
            files = [self.fm.substitute_macros(f, escape=False) for f in files]
        else:
            cdir = self.fm.thisdir
            if cdir.marked_items:
                files = [f.relative_path for f in cdir.marked_items]
            else:
                files = [cdir.thisfile]

        if mod in "+-=":
            self.xattr_set(mod, value, files)
        elif mod == "!":
            self.xattr_toggle(value, files)
        else:
            return self.fm.notify("Wrong xattr modifier", bad=True)


def hook_init(fm: FM) -> None:
    old_hook_init(fm)
    fm.commands.load_commands_from_module(sys.modules[__name__])


ranger.api.hook_init = hook_init


@ranger.api.register_linemode
class XAttrLinemode(LinemodeBase):
    """list file attributes on a Linux second extended file system"""

    name = "xattr"

    def xattr_get(self, f: str) -> str:
        # XXX: lsattr != os.listxattr  (BAD: empty list)
        return read_lsattr(f)

    def filetitle(self, f: FileSystemObject, metadata: object) -> str:
        return f.relative_path

    def infostring(self, f: FileSystemObject, metadata: object) -> str:
        return self.xattr_get(f.path)
