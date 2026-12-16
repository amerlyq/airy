"""Core search planning and tree-scoped filter behavior for fd/rg integrations."""

import pytest

from integ.treefilter import (
    FilterSession,
    SearchEntry,
    applicable,
    live,
    plan_search,
    result_allowed,
    scan_flags,
    tree_paths,
    within,
)


def test_path_scope_uses_component_boundaries():
    assert within("/root/a/file", "/root/a")
    assert within("/root/a", "/root/a")
    assert not within("/root/ab/file", "/root/a")


@pytest.mark.parametrize(
    ("tool", "tokens", "depth"),
    [
        ("fd", ["--max-depth", "2", "needle"], True),
        ("fd", ["-e", "mp4", "needle"], False),
        ("rg", ["--maxdepth=3", "needle"], True),
        ("rg", ["-i", "needle"], False),
    ],
)
def test_scan_flags_keep_depth_and_pattern_options(tool, tokens, depth):
    assert scan_flags(tool, tokens) is depth


@pytest.mark.parametrize(
    ("tool", "flag"),
    [("fd", "--exec"), ("fd", "-0"), ("rg", "--json"), ("rg", "-h")],
)
def test_scan_flags_reject_output_modes_that_break_result_parsing(tool, flag):
    with pytest.raises(ValueError, match="not supported"):
        scan_flags(tool, [flag])


def test_rg_plan_uses_marked_paths_when_the_arguments_fit():
    root = "/tmp/scope"
    marked = SearchEntry(root + "/marked", "marked", False)
    jobs, names = plan_search(
        "rg",
        ["needle"],
        [marked],
        [SearchEntry(root + "/visible", "visible", False)],
        2,
        executable="rg",
    )

    assert jobs[0][0][-1] == marked.path
    assert names is None


def test_rg_plan_falls_back_to_root_and_restricts_matches_when_paths_are_long():
    root = "/tmp/scope"
    visible = SearchEntry(root + "/visible", "visible", False)
    jobs, names = plan_search(
        "rg",
        ["needle"],
        [],
        [visible],
        2,
        executable="rg",
        arg_bytes=1,
    )

    assert jobs[0][0][-1] == "."
    assert names == {"visible"}


def test_tree_paths_and_nested_sessions_restrict_results_to_allowed_ancestors():
    root = "/tmp/treefilter"
    matched = root + "/sub/match.txt"
    allowed = tree_paths(root, [matched])
    layer = FilterSession(
        root=root,
        allowed=allowed,
        full=set(),
        label="needle",
    )

    assert live(layer, root)
    assert live(layer, root + "/sub")
    assert live(layer, root + "/other")
    assert applicable([layer], root) == [layer]
    assert result_allowed(matched, root, None, [layer])
    assert not result_allowed(root + "/sub/other.txt", root, None, [layer])

    layer.full.add(root + "/sub")
    assert not live(layer, root + "/sub")
    assert result_allowed(root + "/sub/other.txt", root, None, [layer])
    layer.released.add(root)
    assert not live(layer, root)
