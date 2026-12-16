"""VD path analysis and answer lifetime rules, independent of Ranger prompts."""

import os

from vdbm import guard


def test_inspect_paths_scans_clips_and_only_vd_subjects(monkeypatch):
    calls = []

    monkeypatch.setattr(
        guard.symlink_index,
        "_under_roots",
        lambda path, roots: path.startswith(roots[0]),
    )
    monkeypatch.setattr(
        guard.symlink_index,
        "find_hits",
        lambda paths, roots, cache, wait, **kwargs: (
            calls.append((tuple(paths), tuple(roots), cache, wait, kwargs))
            or ["link hit"]
        ),
    )
    monkeypatch.setattr(
        guard.symlink_index,
        "_drop_moving",
        lambda hits, paths: [hit for hit in hits if hit != "moving"],
    )
    impact = guard.inspect_paths(
        ["/vd/source", "/outside/file"],
        ("/vd",),
        "cache",
        lambda paths: ["/clips/source_clip.mp4"],
        0.25,
    )

    assert calls[0][:4] == (("/vd/source",), ("/vd",), "cache", 0.25)
    assert impact.clips == ("/clips/source_clip.mp4",)
    assert impact.links == ("link hit",)
    assert impact.available and impact.needs_confirmation


def test_empty_vd_subjects_do_not_force_an_index_scan(monkeypatch):
    monkeypatch.setattr(guard.symlink_index, "_under_roots", lambda *_: False)
    monkeypatch.setattr(
        guard.symlink_index,
        "find_hits",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("unexpected scan")
        ),
    )
    impact = guard.inspect_paths(["/outside/file"], ("/vd",), object(), lambda _: [], 1)
    assert impact.available and not impact.needs_confirmation


def test_paste_target_helpers_keep_skip_rules_in_vdbm_core(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    regular = tmp_path / "regular"
    regular.write_text("x")
    dangling = target / "dangling"
    dangling.symlink_to(tmp_path / "missing")
    (target / "regular").symlink_to(regular)

    duplicates = guard.duplicate_destinations(
        [str(regular)], str(target), os.path.samefile
    )
    assert duplicates == [str(regular)]

    found = guard.dangling_overwrite_targets(
        [str(tmp_path / "dangling")],
        str(target),
        copy=True,
        overwrite=True,
        append=False,
        is_directory=lambda path: path == str(target),
        is_symlink=os.path.islink,
        is_dangling=lambda path: not os.path.exists(path),
    )
    assert found == [str(dangling)]
    assert (
        guard.dangling_overwrite_targets(
            [str(tmp_path / "dangling")],
            str(target),
            copy=False,
            overwrite=True,
            append=False,
            is_directory=lambda _path: True,
            is_symlink=lambda _path: True,
            is_dangling=lambda _path: True,
        )
        == []
    )


def test_policy_store_retains_answers_across_reset_then_consumes_them():
    policy = guard.PolicyStore()
    policy.set(("/vd/a",), "U", remember=True)
    assert policy.fresh(("/vd/a", "/vd/b")) == ["/vd/b"]

    policy.reset(10, now=100)
    assert policy.restore_recent(("/vd/a", "/vd/b"), 10, now=109) == ["/vd/b"]
    assert policy.consume(("/vd/a", "/vd/b")) == {"/vd/a": "U", "/vd/b": ""}
    assert policy.answered == {}

    policy.set(("/vd/a",), "R", remember=True)
    policy.reset(10, now=200)
    assert policy.restore_recent(("/vd/a",), 10, now=211) == ["/vd/a"]


def test_active_move_policy_keeps_only_update_and_replace():
    assert guard.active_move_policies({"/a": "", "/b": "y", "/c": "U", "/d": "R"}) == {
        "/c": "U",
        "/d": "R",
    }
