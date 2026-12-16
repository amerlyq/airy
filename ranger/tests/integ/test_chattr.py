"""Portable validation and command planning for Linux ``chattr``/``lsattr`` calls."""

import subprocess

import pytest

from integ.chattr import (
    chattr_command,
    parse_chattr_spec,
    read_lsattr,
    toggle_modes,
)


@pytest.mark.parametrize(
    ("spec", "expected"),
    [("+i", ("+", "i")), ("!ai", ("!", "ai")), ("=aS", ("=", "aS"))],
)
def test_parse_chattr_spec(spec, expected):
    assert parse_chattr_spec(spec) == expected


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        (None, "Need xattr value"),
        ("+", "Need xattr value"),
        ("+z", "Wrong xattr value"),
        ("?i", "Wrong xattr modifier"),
    ],
)
def test_parse_chattr_spec_rejects_invalid_input(spec, message):
    with pytest.raises(ValueError, match=message):
        parse_chattr_spec(spec)


def test_chattr_command_keeps_paths_as_separate_arguments():
    assert chattr_command("+", "i", ["space name", ";not-shell-code"]) == [
        "chattr",
        "+i",
        "space name",
        ";not-shell-code",
    ]


def test_toggle_modes_adds_absent_flags_and_removes_present_flags():
    assert toggle_modes("ai", "--i--") == ("+a", "-i")


def test_read_lsattr_decodes_flags(monkeypatch):
    monkeypatch.setattr(
        subprocess, "check_output", lambda *_args: b"----i------- file\n"
    )
    assert read_lsattr("file") == "----i-------"


def test_read_lsattr_reports_unsupported_output(monkeypatch):
    error = subprocess.CalledProcessError(1, "lsattr")
    monkeypatch.setattr(
        subprocess, "check_output", lambda *_args: (_ for _ in ()).throw(error)
    )
    with pytest.raises(NotImplementedError) as caught:
        read_lsattr("file")
    assert caught.value.__cause__ is error
