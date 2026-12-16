"""Portable persistence rules for scaffold path lists."""

from fmops.scaffold import add_paths, load_path_lists, remove_paths


def test_load_path_lists_creates_missing_files_and_keeps_paths(tmp_path):
    first = tmp_path / "state" / "one"
    second = tmp_path / "state" / "two"
    first.parent.mkdir()
    first.write_text("/one\n/two\n")

    assert load_path_lists(str(first), str(second)) == (["/one", "/two"], [])
    assert second.read_text() == ""


def test_add_paths_skips_duplicates_and_reports_changes(tmp_path):
    path = tmp_path / "scaffolds"
    path.write_text("/one\n")

    assert add_paths(str(path), ("/one", "/two")) is True
    assert add_paths(str(path), ("/two",)) is False
    assert path.read_text() == "/one\n/two\n"


def test_remove_paths_removes_all_occurrences_across_lists(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.write_text("/one\n/one\n/two\n")
    second.write_text("/two\n/three\n")

    assert remove_paths((str(first), str(second)), ("/one", "/two")) is True
    assert first.read_text() == "\n"
    assert second.read_text() == "/three\n"
