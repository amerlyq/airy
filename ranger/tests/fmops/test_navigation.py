"""Filesystem path selection used by the Ranger ``cda`` adapter."""

import os

from fmops.navigation import (
    newest_entry,
    newest_today,
    parse_path_aliases,
    resolve_cd_target,
    rotate_from,
    strip_editor_location,
)


def test_rotate_from_starts_at_current_item_and_wraps():
    assert rotate_from(["a", "b", "c"], "b") == ["b", "c", "a"]


def test_parse_path_aliases_ignores_comments_and_sorts_by_alias():
    text = "z /last path # note\n# skip\na /first\nmalformed\n"

    assert parse_path_aliases(text) == [("a", "/first"), ("z", "/last path")]


def test_strip_editor_location_preserves_colons_without_numeric_suffix():
    assert strip_editor_location("/tmp/a:b.txt:12:4:") == "/tmp/a:b.txt"
    assert strip_editor_location("/tmp/a:b.txt") == "/tmp/a:b.txt"


def test_newest_entry_retains_empty_nested_directory(tmp_path):
    source = tmp_path / "dated"
    (source / "empty").mkdir(parents=True)
    (source / "leaf.txt").write_text("x")
    (source / "ignored.pyc").write_text("x")

    found = newest_entry(str(source))

    assert str(source / "leaf.txt") in found
    assert str(source / "empty") in found
    assert str(source / "ignored.pyc") not in found


def test_newest_today_date_mode_selects_newest_leaf(tmp_path):
    old_dir = tmp_path / "2026-12-15-old"
    new_dir = tmp_path / "2026-12-16-new"
    old_dir.mkdir()
    new_dir.mkdir()
    old_file = old_dir / "old.txt"
    new_file = new_dir / "new.txt"
    old_file.write_text("old")
    new_file.write_text("new")
    os.utime(old_file, (1_000_000_000, 1_000_000_000))

    assert newest_today(str(tmp_path), "2026-12-") == str(new_file)


def test_newest_today_recursive_mode_skips_bytecode_and_empty_tree_is_safe(tmp_path):
    nested = tmp_path / "nested"
    nested.mkdir()
    newest = nested / "latest.txt"
    newest.write_text("latest")
    (tmp_path / "cache.pyc").write_text("bytecode")

    assert newest_today(str(tmp_path), "", recursive=True) == str(newest)
    empty = tmp_path / "empty"
    empty.mkdir()
    assert newest_today(str(empty), "", recursive=True) == str(empty)


def test_resolve_cd_target_resolves_relative_and_editor_path(tmp_path):
    target = tmp_path / "file.txt"
    target.touch()

    assert resolve_cd_target("file.txt:8:2:", str(tmp_path)) == str(target)


def test_resolve_cd_target_follows_relative_symlink_text(tmp_path):
    target = tmp_path / "target"
    link = tmp_path / "link"
    target.mkdir()
    link.symlink_to("target")

    assert resolve_cd_target("link", str(tmp_path), "l") == str(target)
