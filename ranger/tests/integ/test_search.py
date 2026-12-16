"""Ripgrep command planning independent of Ranger's command parser."""

from integ.search import (
    RG_BASE,
    bare_pattern,
    build_editor_search,
    build_rg_editor_command,
    build_rg_shell_command,
    quote_pattern,
    split_search_arguments,
)


def test_pattern_helpers_preserve_explicit_quotes_and_quote_plain_text():
    assert quote_pattern("two words") == "'two words'"
    assert quote_pattern("'two words'") == "'two words'"
    assert bare_pattern('"two words"') == "two words"
    assert bare_pattern("plain") == "plain"


def test_split_search_arguments_obeys_shell_token_rules():
    assert split_search_arguments("--fixed-strings 'two words'") == [
        "--fixed-strings",
        "two words",
    ]


def test_rg_shell_command_keeps_paths_as_argv_and_can_omit_selection():
    command, flags = build_rg_shell_command(
        ["two words"], flags=("--fixed-strings",), selected_paths=("a path",)
    )
    assert command == [*RG_BASE, "--fixed-strings", "two words", "a path"]
    assert flags == "-p"
    without_selection, _ = build_rg_shell_command(
        ["*.mp4"], selected_paths=("a path",), include_selected_paths=False
    )
    assert without_selection == [*RG_BASE, "*.mp4"]


def test_rg_editor_modes_add_their_expected_pipeline():
    quickfix, flags = build_rg_editor_command(
        ("pattern",), editor="nvim", grouped=False
    )
    grouped, _ = build_rg_editor_command(("pattern",), editor="nvim", grouped=True)
    assert quickfix.startswith(
        "rg --pcre2 --smart-case --hidden --vimgrep pattern |sort| nvim"
    )
    assert grouped.startswith(
        "rg --pcre2 --smart-case --hidden --column pattern | nvim"
    )
    assert flags == ""


def test_editor_search_uses_given_query_and_command():
    assert build_editor_search("needle", editor="nvim", command="Ag") == (
        ["nvim", "-c", "Ag needle", "-c", "only"],
        "",
    )
