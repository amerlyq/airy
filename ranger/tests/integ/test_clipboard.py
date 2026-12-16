"""Clipboard process rules without Ranger's FM bindings."""

from subprocess import PIPE
from types import SimpleNamespace

from integ.clipboard import (
    copy_text_with_status,
    read_bytes,
    read_text,
    write_bytes,
    write_text,
)


def test_read_text_runs_xco_and_removes_line_ending():
    calls = []

    def runner(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(stdout=b"two words\n")

    assert read_text(runner) == "two words"
    assert calls == [
        {"args": ["xco"], "check": True, "stdout": PIPE},
    ]


def test_write_text_runs_xci_and_returns_empty_string():
    calls = []
    runner = lambda **kwargs: calls.append(kwargs)

    assert write_text(b"payload", runner) == ""
    assert calls == [
        {"args": ["xci"], "input": b"payload", "stdout": None, "check": True}
    ]


def test_clipboard_helpers_keep_text_mode_and_nonchecking_options_explicit():
    calls = []

    def runner(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            stdout="one\ntwo\n" if kwargs["args"] == ["xco"] else None
        )

    assert read_text(runner, check=False, text=True) == "one\ntwo"
    assert write_text("one\ntwo", runner, check=False, text=True) == ""
    assert calls == [
        {"args": ["xco"], "check": False, "stdout": PIPE, "text": True},
        {
            "args": ["xci"],
            "input": "one\ntwo",
            "stdout": None,
            "check": False,
            "text": True,
        },
    ]


def test_copy_text_with_status_reports_process_and_os_errors():
    assert copy_text_with_status(
        "names", lambda **_kwargs: SimpleNamespace(returncode=0)
    )
    assert not copy_text_with_status(
        "names", lambda **_kwargs: SimpleNamespace(returncode=1)
    )

    def unavailable(**_kwargs):
        raise FileNotFoundError("xci")

    assert not copy_text_with_status("names", unavailable)


def test_raw_clipboard_helpers_preserve_bytes_and_report_failed_write():
    assert (
        read_bytes(lambda **_kwargs: SimpleNamespace(stdout=b"\x00raw")) == b"\x00raw"
    )

    class Process:
        returncode = 0

        def communicate(self, input):
            self.input = input

    process = Process()
    write_bytes(b"\x00raw", lambda *_args, **_kwargs: process)
    assert process.input == b"\x00raw"

    process.returncode = 2
    try:
        write_bytes(b"payload", lambda *_args, **_kwargs: process)
    except RuntimeError as error:
        assert str(error) == "xci (clipboard copy) failed, exit=2"
    else:
        raise AssertionError("failed xci write must be reported")
