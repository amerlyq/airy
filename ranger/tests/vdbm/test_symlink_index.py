"""Reusable VD indexing and backlink search work without Ranger imports."""

from vdbm.symlink_index import _Cache, find_hits, make_dashboard


def test_cache_indexes_links_and_resolves_backlinks(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    target = root / "clip.mp4"
    target.touch()
    link = root / "alias.mp4"
    link.symlink_to(target)

    cache = _Cache("test")
    cache._fd = lambda roots: None
    hits = find_hits([str(target)], [str(root)], cache)

    assert [(hit.link, hit.subject, hit.direct) for hit in hits] == [
        (str(link), str(target), True)
    ]
    assert str(link) in cache.ensure([str(root)]).index.find("clip.mp4", False, False)


def test_dashboard_core_tracks_sources_without_ranger(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    source = root / "a file"
    source.touch()
    destination = tmp_path / "dashboard"
    cache = _Cache("test")

    assert make_dashboard([str(source)], str(destination), cache) == str(destination)

    dashboard_links = list(destination.iterdir())
    assert len(dashboard_links) == 1
    assert dashboard_links[0].is_symlink()
    assert dashboard_links[0].readlink() == source
    assert str(root) in cache.visited
