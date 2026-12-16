"""VD recovery log rotation and path-aware error context."""

import pytest

from vdbm.recovery_log import append_recovery_log


def test_append_recovery_log_rotates_previous_file(tmp_path):
    path = tmp_path / "state" / "moves.log"
    path.parent.mkdir()
    path.write_text("old log")

    append_recovery_log(str(path), "move", ("/old -> /new",), rotate_bytes=3)

    assert path.with_name("moves.log.1").read_text() == "old log"
    content = path.read_text()
    assert content.endswith(" move\n  /old -> /new\n")


def test_append_recovery_log_identifies_path_and_preserves_cause(tmp_path):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("file")
    path = blocker / "moves.log"

    with pytest.raises(OSError, match="cannot append recovery log") as caught:
        append_recovery_log(str(path), "move", ())

    assert str(path) in str(caught.value)
    assert caught.value.__cause__ is not None
