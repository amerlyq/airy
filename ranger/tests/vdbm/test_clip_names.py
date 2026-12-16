"""Clip-name classification and sibling lookup core tests."""

from vdbm.clip_names import find_clip_siblings


def test_find_clip_siblings_matches_suffix_chains_and_excludes_selected(tmp_path):
    original = tmp_path / "movie.mp4"
    original.touch()
    clip = tmp_path / "movie_00m33s6_prev12.mp4"
    clip.touch()
    unrelated = tmp_path / "movie_notes.mp4"
    unrelated.touch()

    assert find_clip_siblings([str(original)]) == [str(clip)]
