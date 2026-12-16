"""Tree-size rules and reusable selection state stay outside Ranger adapters."""

import os
from types import SimpleNamespace

from vdbm.tree_size import (
    DEFAULT_CODEC_SPEC,
    MODES,
    SizeFilter,
    TreeSizeService,
    codec_label,
    matches_codec,
    parse_codec_spec,
    select_size_entries,
)


def make_service():
    directories = {}
    return TreeSizeService(
        probe_lookup=lambda _path, _stat: None,
        probe_many=lambda _paths: {},
        dir_get=directories.get,
        dir_put=lambda inode, modified, record: directories.__setitem__(
            inode, (modified, record)
        ),
    )


def test_service_counts_symlinks_by_mode_and_prevents_directory_cycles(tmp_path):
    root = tmp_path / "root"
    child = root / "child"
    child.mkdir(parents=True)
    (child / "payload").write_bytes(b"four")
    (root / "alias").symlink_to(child, target_is_directory=True)
    (child / "loop").symlink_to(root, target_is_directory=True)
    broken = root / "broken"
    broken.symlink_to(root / "missing")
    service = make_service()

    assert service.tree(str(root), "file") == (1, 4)
    assert service.tree(str(root), "all") == (2, 4 + os.lstat(broken).st_size)


def test_service_reuses_directory_cache_and_tracks_scan_counts(tmp_path):
    root = tmp_path / "many"
    root.mkdir()
    for index in range(2_000):
        (root / f"{index}.dat").touch()
    service = make_service()

    assert service.tree(str(root), "file") == (2_000, 0)
    assert service.tree(str(root), "file") == (2_000, 0)
    assert (service.dir_scans, service.dir_hits) == (1, 1)


def test_codec_policy_change_invalidates_video_values_only():
    service = make_service()
    service.values["file"]["/file"] = (1, 2)
    service.values["video"]["/video"] = (1, 3)

    assert service.set_codec_spec("hevc,!avc") is True
    assert service.codec_spec == (frozenset({"hevc"}), frozenset({"avc"}))
    assert service.values["file"] == {"/file": (1, 2)}
    assert service.values["video"] == {}
    assert service.set_codec_spec("hevc,!avc") is False
    assert matches_codec("HEVC", service.codec_spec)
    assert not matches_codec("AVC", service.codec_spec)
    assert codec_label(service.codec_spec) == "*hevc,!avc"
    assert MODES == ("file", "all", "video")
    assert DEFAULT_CODEC_SPEC[0] == frozenset({"av1"})


def test_size_filter_uses_neutral_path_and_directory_entry_protocol():
    results = {("/empty", "file"): (0, 0), ("/clip.mp4", "video"): (0, 0)}
    size_filter = SizeFilter(
        "file",
        True,
        lambda path, mode: results.get((path, mode)),
        lambda path, mode: results.get((path, mode)),
    )
    directory = SimpleNamespace(path="/empty", is_directory=True)
    unknown_directory = SimpleNamespace(path="/unknown", is_directory=True)
    regular_file = SimpleNamespace(path="/file", is_directory=False)
    assert not size_filter(directory)
    assert size_filter(unknown_directory)
    assert size_filter(regular_file)

    video_filter = SizeFilter(
        "video", False, lambda path, mode: results.get((path, mode), (1, 1))
    )
    assert not video_filter(SimpleNamespace(path="/clip.mp4", is_directory=False))


def test_selection_policy_uses_visible_list_selected_items_and_refresh_needs():
    visible = [
        SimpleNamespace(path="/dir", is_directory=True),
        SimpleNamespace(path="/file", is_directory=False),
    ]
    marked = [SimpleNamespace(path="/marked", is_directory=False)]

    selected = select_size_entries(
        visible, marked, visible[1], marked=True, cursor=False, refresh_view=True
    )
    assert selected.entries == marked

    cursor = select_size_entries(
        visible, [], visible[1], marked=False, cursor=True, refresh_view=False
    )
    assert cursor.entries == [visible[1]]

    refresh = select_size_entries(
        visible, [], visible[1], marked=False, cursor=True, refresh_view=True
    )
    assert refresh.directories == []
    assert refresh.files == [visible[1]]
