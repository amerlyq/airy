"""Pure sorting keys used by Ranger's sorting adapters."""

import struct
from types import SimpleNamespace

import ctypes

from fmops import sorting


def test_suffix_and_name_keys_are_stable():
    assert sorting.suffix_key("movie-a-b.mp4", "-") == "b.mp4"
    assert sorting.suffix_key("movie-a-b.mp4", "-", longest=True) == "a-b.mp4"
    assert sorting.reverse_name("abc") == "cba"
    assert sorting.name_length("abc") == (3, "abc")


def test_birth_time_parses_statx_and_falls_back_when_unsupported():
    output = ctypes.create_string_buffer(256)

    def statx(_dirfd, _path, _flags, _mask, buffer):
        struct.pack_into("<I", buffer, 0, 0x800)
        struct.pack_into("<qI", buffer, 80, 123, 500_000_000)
        return 0

    assert sorting.birth_time("/tmp/file", 5, statx, output) == 123.5
    assert sorting.birth_time("/tmp/file", 5, lambda *_args: -1, output) == 5


def test_change_time_sorts_missing_path_first():
    missing = SimpleNamespace(st_ctime=0)
    assert sorting.change_time("gone", lstat=lambda _path: missing) == -1
    assert (
        sorting.change_time(
            "gone", lstat=lambda _path: (_ for _ in ()).throw(FileNotFoundError())
        )
        == -9_999_999_999
    )
