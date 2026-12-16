"""Duration pairing and clip-origin rules stay in the VDBM core."""

from types import SimpleNamespace

from vdbm.duration import attached_to_paired_origin, group_by_duration, paired_paths


def test_paired_paths_batches_probe_and_returns_all_pair_members():
    files = [
        SimpleNamespace(path=f"/{index}", is_directory=False) for index in range(3)
    ]
    calls = []

    def lookup_many(paths):
        calls.append(tuple(paths))
        return {"/0": (1_000,), "/1": (1_100,), "/2": (3_000,)}

    assert paired_paths(files, lookup_many, tolerance=200) == {"/0", "/1"}
    assert calls == [("/0", "/1", "/2")]


def test_groups_are_stable_and_clip_origin_requires_paired_source():
    first = SimpleNamespace(path="/media/source", basename="source", is_directory=False)
    second = SimpleNamespace(
        path="/media/source-copy", basename="source-copy", is_directory=False
    )
    clip = SimpleNamespace(
        path="/media/source_00m33s6.mp4",
        basename="source_00m33s6.mp4",
        is_directory=False,
    )
    group = group_by_duration(
        [first, second], {first.path: (1_000,), second.path: (1_100,)}, 200
    )
    assert [[item.path for item in row] for row in group] == [[first.path, second.path]]

    source_for_clip = lambda entry: "source" if entry is clip else None
    assert attached_to_paired_origin(
        clip, [first, second], source_for_clip, lambda entry: entry is first
    )
    assert not attached_to_paired_origin(
        clip, [first, second], source_for_clip, lambda _entry: False
    )
