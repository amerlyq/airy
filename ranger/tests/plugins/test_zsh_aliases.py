"""Zsh alias command forwards flags and expands %-macros once, shell-quoted."""

import shutil
import subprocess
from types import SimpleNamespace

import pytest
from ranger.core.actions import Actions

from plugins import zsh_aliases
from plugins.zsh_aliases import zs

FILES = [
    "a b.txt",
    "it's.txt",
    "plain.txt",
    "$(echo pwned).txt",
]  # spaces, quote, subst


class FakeFM:
    """Real ranger macro engine (Actions.substitute_macros / execute_console), stubbed state."""

    substitute_macros = Actions.substitute_macros
    execute_console = Actions.execute_console

    def __init__(self, selection=FILES):
        self.selection = selection
        self.runs = []
        self.notes = []
        self.fm = self  # execute_console reads self.fm.bookmarks
        self.bookmarks = {}
        self.commands = SimpleNamespace(get_command=lambda name: zs)

    def get_macros(self):
        return {"s": list(self.selection), "f": self.selection[0]}

    def execute_command(self, cmd, **kw):
        self.runs.append((cmd, kw))

    def notify(self, *a, **kw):
        self.notes.append((a, kw))


@pytest.fixture
def fm(monkeypatch):
    f = FakeFM()
    monkeypatch.setattr(zs, "fm", f, raising=False)
    return f


# ## ALT: old test, asserted the `shell`-wrapping approach (kept per request; superseded below)
# def test_zs_quotes_command_and_preserves_shell_flags():
#     calls = []
#     command = zs("zs -p -w git status --short")
#     command.fm = SimpleNamespace(execute_console=calls.append)
#     command.execute()
#     assert calls[0].startswith("shell -p -w zsh -c ")
#     assert "'git status --short'" in calls[0]


def test_zs_preserves_shell_flags_and_passes_command_as_eval_arg(fm):
    zs("zs -p -w git status --short").execute()
    argv, kw = fm.runs[0]
    assert kw == {"flags": "pw"}
    assert argv[:2] == ["zsh", "-c"] and argv[3] == "zsh"
    assert argv[4] == "git status --short"  # $1 for `eval "$1"`


def test_single_flag_token_spelling(fm):
    zs("zs -pw git status").execute()  # ranger's own `shell -pw` spelling
    assert fm.runs[0][1] == {"flags": "pw"}


def test_no_flags_gives_empty_flag_string(fm):
    zs("zs git status").execute()
    assert fm.runs[0][1] == {"flags": ""}


def test_empty_command_is_noop(fm):
    zs("zs").execute()
    assert fm.runs == []


def test_macros_are_not_pre_resolved_by_ranger():
    # REGRESSION: with resolve_macros=True ranger expands %s UNESCAPED before execute()
    assert zs.resolve_macros is False


def test_selection_with_spaces_survives_real_execute_console_path(fm):
    # drives ranger's own execute_console -> same path as `map w console -p3 zs %%s` + Enter
    fm.execute_console("zs -p ls %s")
    argv, kw = fm.runs[0]
    assert kw == {"flags": "p"}
    # one shell word per path, however nasty
    assert shlex_split(argv[4]) == ["ls", *FILES]


def test_literal_percent_escape(fm):
    zs("zs echo 100%% %s").execute()
    assert shlex_split(fm.runs[0][0][4])[:2] == ["echo", "100%"]


def test_macro_failure_notifies_and_runs_nothing(fm, monkeypatch):
    def boom(self, s, **kw):
        raise ValueError("Could not apply macros")

    monkeypatch.setattr(FakeFM, "substitute_macros", boom)
    zs("zs ls %f").execute()
    assert fm.runs == [] and fm.notes and fm.notes[0][1] == {"bad": True}


def test_old_alias_files_missing_is_skipped_silently():
    assert "[[ -r $f ]]" in zsh_aliases._SCRIPT


@pytest.mark.skipif(shutil.which("zsh") is None, reason="zsh not installed")
def test_end_to_end_real_zsh_one_arg_per_file(fm, tmp_path):
    zs("zs printf '<%%s>' %s").execute()
    out = subprocess.run(
        fm.runs[0][0], capture_output=True, text=True, check=True
    ).stdout
    assert out == "".join(f"<{f}>" for f in FILES)


def shlex_split(s):
    import shlex

    return shlex.split(s)
