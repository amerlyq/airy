"""cmd_ag: `:ag` -- ripgrep front-end (shell pager / nvim quickfix / nvim grouped / filter current dir).

## USAGE: :ag [-v|-g|-l|-p|-f|-r|-u] [-Q] [-w] PATTERN      (-r = narrow cwd to files with matches)
## MAPS (rc.conf): `\\aa` `\\a;` `\\a.` + loop-generated `ag{f,l,v,g,p,u}` aliases (left in rc.conf, short)
## ARCH: _choose() -> _aug_*() builds (cmd, flags) -> execute() runs; `-r` goes through _catch()+_filter() instead
## WHY: class-level `patterns` = shared history across calls, so <Tab> and the empty-arg call reuse the last one
## DEBUG: :eval fm.commands['ag'].patterns
## CONFLICT: treefilter.py `:tfilter_rg` does the same as `ag -r` but tree-preserving/async/nestable
##   -> ALT: drop `-r` (+ _catch, _filter) once tfilter_rg is trusted. Kept for now.
## CONFLICT: `filter_stack clear` / `;c` do NOT touch `ag -r` (it sets temporary_filter, not the stack)
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from typing import ClassVar, TypeAlias, cast

from ranger.api.commands import Command

from integ.search import (
    QUOTED_PATTERN,
    bare_pattern,
    build_editor_search,
    build_rg_editor_command,
    build_rg_shell_command,
    quote_pattern,
    split_search_arguments,
)

try:
    from plugins._ranger_support import FilterableDirectory
except ModuleNotFoundError:
    from _ranger_support import FilterableDirectory

CommandLine: TypeAlias = str | list[str]
CommandSpec: TypeAlias = tuple[CommandLine, str]


class ag(Command):
    """:ag 'regex'

    Looks for a string in all marked paths or current dir
    """

    editor: ClassVar[str] = os.getenv("EDITOR") or "vim"
    acmd: ClassVar[str] = (
        "rg --pcre2 --smart-case --color always --hidden"  # --search-zip
    )
    qarg: ClassVar = QUOTED_PATTERN
    patterns: ClassVar[list[str]] = []
    # THINK:USE: set_clipboard on each direct ':ag' search? So I could find in vim easily

    def _sel(self) -> list[str]:
        d = self.fm.thisdir
        if d.marked_items:
            return [f.relative_path for f in d.marked_items]
        # WARN: permanently hidden files like .* are searched anyways
        #   << BUG: files skipped in .agignore are grep'ed being added on cmdline
        if d.temporary_filter and d.files_all and (len(d.files_all) != len(d.files)):
            return [f.relative_path for f in d.files]
        return []

    def _arg(self, i: int = 1) -> str:
        if self.rest(i):
            ag.patterns.append(self.rest(i))
        return ag.patterns[-1] if ag.patterns else ""

    def _quot(self, patt: str) -> str:
        return quote_pattern(patt)

    def _bare(self, patt: str) -> str:
        return bare_pattern(patt)

    def _aug_vim(self, iarg: int, comm: str = "Ag") -> CommandSpec:
        if self.arg(iarg) == "-Q":
            self.shift()
            comm = "sil AgSet def.e.literal 1|" + comm
        # patt = self._quot(self._arg(iarg))
        patt = self._arg(iarg)  # No need to quote in new ag.vim
        # FIXME:(add support)  'AgPaths' + self._sel()
        return build_editor_search(patt, editor=ag.editor, command=comm)

    def _aug_nvr(self, iarg: int, group: bool | None = None) -> CommandSpec:
        args = []
        if iarg == 1:
            args += split_search_arguments(self.rest(iarg))
        else:
            # NOTE: only allowed switches
            opt = self.arg(iarg)
            while opt in ["-Q", "-w"]:
                self.shift()
                if opt == "-Q":
                    args.append("--fixed-strings")
                elif opt == "-w":
                    args.append("--word-regexp")
                opt = self.arg(iarg)
            # TODO: save -Q/-w into ag.patterns =NEED rewrite plugin to join _aug*()
            patt = self._quot(self._bare(self._arg(iarg)))
            args.append(patt)

        return build_rg_editor_command(args, editor=ag.editor, grouped=bool(group))

    def _aug_sh(self, iarg: int, flags: Sequence[str] = ()) -> CommandSpec:
        base = ag.acmd.split()
        args = list(flags)
        if iarg == 1:
            args += split_search_arguments(self.rest(iarg))
        else:
            # NOTE: only allowed switches
            opt = self.arg(iarg)
            while opt in ["-Q", "-w"]:
                self.shift()
                if opt == "-Q":
                    args.append("--fixed-strings")
                elif opt == "-w":
                    args.append("--word-regexp")
                opt = self.arg(iarg)
            # TODO: save -Q/-w into ag.patterns =NEED rewrite plugin to join _aug*()
            patt = self._bare(self._arg(iarg))  # THINK? use shlex.split() also/instead
            args.append(patt)
        selected_paths = self._sel() if "-g" not in flags else ()
        return build_rg_shell_command(
            args,
            base=base,
            selected_paths=selected_paths,
        )

    def _choose(self) -> CommandSpec:
        if self.arg(1) == "-v":
            return self._aug_nvr(2, False)
        elif self.arg(1) == "-g":
            return self._aug_nvr(2, True)
        elif self.arg(1) == "-l":
            return self._aug_sh(2, ["--files-with-matches", "--count"])
        elif self.arg(1) == "-p":  # paths
            return self._aug_sh(2, ["-g"])
        elif self.arg(1) == "-f":
            return self._aug_sh(2)
        elif self.arg(1) == "-r":
            return self._aug_sh(2, ["--files-with-matches"])
        elif self.arg(1) == "-u":
            return self._aug_sh(2, ["--unrestricted", "--follow"])
        else:
            return self._aug_sh(1)

    def _catch(self, cmd: CommandLine) -> list[str] | None:
        from subprocess import CalledProcessError, check_output

        try:
            out = check_output(cmd)
        except CalledProcessError:
            return None
        else:
            return out[:-1].decode("utf-8").splitlines()

    # DEV
    # NOTE: regex becomes very big for big dirs
    # BAD: flat ignores 'filter' for nested dirs
    def _filter(
        self, lst: Sequence[str] | None, thisdir: FilterableDirectory | None = None
    ) -> None:
        # filter /^rel_dir/ on lst
        # get leftmost path elements
        # make regex '^' + '|'.join(re.escape(nm)) + '$'
        if not lst:
            return
        if thisdir is None:
            thisdir = cast(FilterableDirectory | None, self.fm.thisdir)
        if thisdir is None:
            return
        file_with_matches = r"^(?:" + "|".join(map(re.escape, lst)) + r")$"
        thisdir.temporary_filter = re.compile(file_with_matches)
        thisdir.refilter()

        if thisdir.files_all is None:
            return
        for f in thisdir.files_all:
            if f.is_directory:
                # DEV: each time filter-out one level of files from lst
                self._filter(lst, cast(FilterableDirectory, cast(object, f)))

    def execute(self) -> None:
        cmd, flags = self._choose()
        # self.fm.notify(cmd)
        # TODO:ENH: cmd may be [..] -- no need to shell_escape
        if self.arg(1) != "-r":
            self.fm.execute_command(cmd, flags=flags)
        else:
            self._filter(self._catch(cmd))

    def tab(self, tabnum: int) -> list[str]:  # pyright: ignore[reportIncompatibleMethodOverride]
        # BAD:(:ag <prev_patt>) when input alias ':agv' and then <Tab>
        #   <= EXPL: aliases expanded before parsing cmdline
        cmd = self.arg(0)
        flg = self.arg(1)
        if flg[0] == "-" and flg[1] in "flvgprw":
            cmd += " " + flg
        return [f"{cmd} {p}" for p in reversed(ag.patterns)]
