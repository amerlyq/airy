"""
Provide access to clipboard from rc.conf
USE: eval fm.get_clipboard([<p/b/s>])
SEE: http://kendriu.com/how-to-use-pipes-in-python-subprocesspopen-objects
"""

import subprocess
from subprocess import PIPE, CalledProcessError, run  # noqa: F401 -- public test hook

import ranger.api
from ranger.api.commands import Command
from ranger.core.fm import FM
from ranger.ext.shell_escape import shell_quote

from fmops import yank as core
from integ.clipboard import read_text, write_text

old_hook_init = ranger.api.hook_init


def hook_init(fm: FM) -> None:
    old_hook_init(fm)

    def _clipboard_call(operation) -> str:
        try:
            return operation()
        except CalledProcessError as exc:
            fm.notify(exc, bad=True)
        return ""

    fm.get_clipboard = lambda: _clipboard_call(lambda: read_text(run))
    fm.get_clipboard_q = lambda: shell_quote(_clipboard_call(lambda: read_text(run)))
    fm.set_clipboard = lambda value: _clipboard_call(lambda: write_text(value, run))


ranger.api.hook_init = hook_init


BASE = {
    "path": lambda fm: fm.thisfile.path,
    "dir": lambda fm: fm.thisdir.path,
    "name": lambda fm: fm.thisfile.relative_path,
    "sel": lambda fm: "\n".join(f.relative_path for f in fm.thistab.get_selection()),
}

# aliases: same syntax as the command arg
ALIAS = core.ALIASES
_unquote = core.unquote
_glob = core.glob_regex
_split = core.split_piece


class yank_as(Command):
    """:yank_as {path|dir|name|sel|ALIAS} | glob=PAT | regex=PAT | split=SEP,IDX
    PAT/SEP may be '...' or "..." quoted.
    glob=/regex= delete the first match from the name.
    split= picks a piece (IDX) or slice (A:B) of name.split(SEP), Python semantics."""

    def execute(self):
        arg = self.rest(1).strip()
        arg = ALIAS.get(arg, arg)
        fm = self.fm
        name = (fm.thisfile or fm.thisdir).relative_path
        kind, _, _ = arg.partition("=")
        if kind in ("split", "glob", "regex"):
            text = core.transform(name, arg)
        else:
            text = BASE[arg](fm)
        write_text(text.encode(), subprocess.run, discard_output=True)
