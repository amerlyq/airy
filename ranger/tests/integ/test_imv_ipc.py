"""Image classification and imv IPC rules are independently testable."""

import shlex
from types import SimpleNamespace

import pytest

from integ import imv_ipc


def test_image_playlist_filter_excludes_directories_and_non_images():
    assert not imv_ipc.imv_can_show(SimpleNamespace(is_directory=True, path="a.png"))
    assert not imv_ipc.imv_can_show(SimpleNamespace(is_directory=False, path="a.txt"))
    assert imv_ipc.imv_can_show(SimpleNamespace(is_directory=False, path="a.png"))


def test_imv_ipc_enforces_encoded_payload_limit_and_nul_rule():
    with pytest.raises(ValueError, match="IPC limit or contains NUL"):
        imv_ipc.send_command("unused.sock", "x" * imv_ipc.IPC_MAX_BYTES)
    with pytest.raises(ValueError, match="IPC limit or contains NUL"):
        imv_ipc.send_command("unused.sock", "bad\0command")


def test_open_commands_keep_each_path_whole_and_in_order():
    paths = ("/tmp/with space.png", "/tmp/semicolon;name.png")
    commands = imv_ipc.open_commands(paths)

    assert [path for command in commands for path in shlex.split(command)[1:]] == list(
        paths
    )
