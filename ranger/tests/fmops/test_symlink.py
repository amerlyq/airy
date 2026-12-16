"""Filesystem-only symlink equivalence and notification policy."""

from fmops.symlink import (
    duplicate_link_note,
    link_targets_path,
    relative_if_inside,
    relative_link_target,
    resolve_link_source,
    same_link_target,
)


def test_same_link_target_handles_dangling_links(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.symlink_to("missing")
    second.symlink_to("missing")

    assert same_link_target(str(first), str(second))
    assert link_targets_path(str(first), str(tmp_path / "missing"))
    assert not link_targets_path(str(tmp_path / "missing"), str(first))


def test_duplicate_link_note_uses_singular_or_plural_count():
    assert duplicate_link_note(1) == "symlink with same target already exists"
    assert duplicate_link_note(2) == "2 symlinks with same target already exist"


def test_resolve_link_source_handles_links_and_symlinked_parents(tmp_path):
    target = tmp_path / "target.txt"
    target.touch()
    link = tmp_path / "link.txt"
    link.symlink_to("target.txt")

    assert resolve_link_source(str(link)) == str(target)

    real_dir = tmp_path / "real"
    real_dir.mkdir()
    child = real_dir / "child.txt"
    child.touch()
    alias = tmp_path / "alias"
    alias.symlink_to(real_dir, target_is_directory=True)

    assert resolve_link_source(str(alias / "child.txt")) == str(child)


def test_relative_symlink_helpers_preserve_existing_copy_rules(tmp_path):
    source_dir = tmp_path / "source"
    destination = tmp_path / "destination"
    source_dir.mkdir()
    destination.mkdir()
    target = source_dir / "target"
    target.touch()
    link = source_dir / "link"
    link.symlink_to("target")

    assert relative_if_inside(str(target), str(tmp_path)) == "source/target"
    assert relative_if_inside(str(target), str(destination)) == str(target)
    assert relative_link_target(str(link), str(destination)) == "../source/target"
