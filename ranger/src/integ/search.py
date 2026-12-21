"""Ripgrep command construction shared by file-manager search adapters."""

from __future__ import annotations

import re
import shlex
from collections.abc import Sequence

QUOTED_PATTERN = re.compile(r"^(\".*\"|'.*')$")
RG_BASE = ("rg", "--pcre2", "--smart-case", "--hidden")


def quote_pattern(pattern: str) -> str:
    """Quote a pattern for an editor command string, preserving explicit quotes."""
    return pattern if QUOTED_PATTERN.match(pattern) else shlex.quote(pattern)


def bare_pattern(pattern: str) -> str:
    """Remove one surrounding quote pair from a pattern, if present."""
    return pattern[1:-1] if QUOTED_PATTERN.match(pattern) else pattern


def split_search_arguments(arguments: str) -> list[str]:
    """Split the free-form CLI argument tail using shell token rules."""
    return shlex.split(arguments)


def build_rg_shell_command(
    arguments: Sequence[str],
    *,
    base: Sequence[str] = RG_BASE,
    flags: Sequence[str] = (),
    selected_paths: Sequence[str] = (),
    include_selected_paths: bool = True,
) -> tuple[list[str], str]:
    """Build argv for the shell pager; selected paths are appended as independent arguments."""
    command = [*base, *flags, *arguments]
    if include_selected_paths:
        command.extend(selected_paths)
    return command, "-p"


def build_rg_editor_command(
    arguments: Sequence[str], *, editor: str, grouped: bool
) -> tuple[str, str]:
    """Build the editor pipeline for grouped results or quickfix output."""
    command = [*RG_BASE, "--column" if grouped else "--vimgrep", *arguments]
    if grouped:
        command.extend(
            [
                "|",
                editor,
                "-",
                '+"setl noro ma bt=nofile"',
                '+"set cole=0 fdl=1|setf ag_grp"',
            ]
        )
    else:
        # BUG:(bdelete 1): close wrong buffer in ranger-filechooser.vim; it reads the last buffer.
        command.extend(
            [
                "|sort|",
                editor,
                '+"setl noro ma bt=nofile|cbuffer|copen"',
                "-",
            ]
        )
    return " ".join(command), ""


def build_editor_search(
    query: str, *, editor: str, command: str
) -> tuple[list[str], str]:
    """Build the editor's direct search command (the query follows editor-specific syntax)."""
    return [editor, "-c", f"{command} {query}", "-c", "only"], ""


__all__ = (
    "QUOTED_PATTERN",
    "RG_BASE",
    "bare_pattern",
    "build_editor_search",
    "build_rg_editor_command",
    "build_rg_shell_command",
    "quote_pattern",
    "split_search_arguments",
)
