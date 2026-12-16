"""Pure mount, target, bounded-stat, and comparison operations for vdbm checks."""

import threading
from types import SimpleNamespace

from vdbm.dangling import (
    MonitorState,
    MountTableCache,
    acknowledge,
    compare_dangling_links,
    candidate_targets,
    mount_for,
    probe_dangling,
    read_mount_table,
    repoint_unique_links,
    target_path,
)


def test_monitor_state_and_acknowledge_are_core_owned():
    state = MonitorState(known={"/view/old"})

    acknowledge(state, ["/view/new"])

    assert state.known == {"/view/old", "/view/new"}


def test_mount_table_cache_reuses_recent_snapshot(tmp_path):
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text("36 25 0:32 / /mnt rw - ext4 /dev/test rw\n")
    cache = MountTableCache()

    first = cache.get(str(mountinfo))
    mountinfo.write_text("")
    second = cache.get(str(mountinfo))

    assert first == second == [("/mnt", "ext4")]


def test_mount_table_unescapes_paths_and_prefers_longest_prefix(tmp_path):
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text("36 25 0:32 / /mnt/media\\040disk rw - nfs server:/share rw\n")

    mounts, _cached_at = read_mount_table([], -1e9, str(mountinfo))

    assert mounts == [("/mnt/media disk", "nfs")]
    assert mount_for("/mnt/media disk/file", mounts) == ("/mnt/media disk", "nfs")


def test_target_path_resolves_relative_link_text(tmp_path):
    link = tmp_path / "view" / "item"
    link.parent.mkdir()

    assert target_path(str(link), lambda _path: "../data/file") == str(
        tmp_path / "data" / "file"
    )


def test_probe_dangling_returns_each_answer_with_bounded_worker_count():
    result = probe_dangling(
        ["dangling", "live"],
        budget=1,
        workers=1,
        is_dangling=lambda path: path == "dangling",
    )

    assert result == {"dangling": True, "live": False}


def test_compare_updates_baseline_and_reports_only_new_links():
    links = {"/data/one", "/data/two"}

    class Cache:
        lock = threading.RLock()

        @staticmethod
        def ensure(_roots, _mode, _kind):
            return SimpleNamespace(index=SimpleNamespace(links=links))

    state = SimpleNamespace(validated=None, slow={}, remote_at={}, known=None, total=0)
    answers = {"/data/one": False, "/data/two": False}
    kwargs = dict(
        dashboard_root="/dashboard",
        revalidate_seconds=10,
        remote_filesystems=("nfs",),
        remote_interval=30,
        slow_skip_seconds=60,
        mount_for_target=lambda _path: ("/", "local"),
        target_for_link=lambda link: link,
        probe=lambda paths, _budget: {path: answers[path] for path in paths},
    )

    assert compare_dangling_links(Cache(), ["/data"], state, 1, 1, **kwargs) == (
        [],
        [],
        True,
    )
    answers["/data/two"] = True
    assert compare_dangling_links(Cache(), ["/data"], state, 1, 1, **kwargs) == (
        ["/data/two"],
        ["/data/two"],
        False,
    )


def test_candidate_lookup_excludes_symlinks_and_gone_paths():
    index = SimpleNamespace(
        names={"target": ["/data/target", "/data/alias", "/data/gone"]},
        links={"/data/alias"},
    )
    result = candidate_targets(
        ["/view/missing"],
        index,
        lambda _link: "../data/target",
        lambda path: path.endswith("gone"),
    )

    assert result == {"/view/missing": ["/data/target"]}


def test_repoint_unique_links_returns_failures_without_aborting_batch():
    writes = []

    def swap(path, text):
        if path.endswith("bad"):
            raise OSError("read only")
        writes.append((path, text))

    count, problems = repoint_unique_links(
        {"/a": ["/target"], "/bad": ["/target"]},
        lambda _path: "old",
        lambda link, _old, target, _rest: f"{link}:{target}",
        swap,
    )

    assert count == 1
    assert writes == [("/a", "/a:/target")]
    assert problems == ["/bad: read only"]
