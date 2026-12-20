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


# --- :tfilter_undo depth/selection/-a/-u core (undo_dir, parse_undo, spans, prune_walk) ---


from integ.treefilter import layers_for_all, parse_undo, prune_walk, undo_dir  # noqa: E402


def _layer(root, *allowed, full=()):
    return FilterSession(root, set(allowed), set(full), "x")


def test_parse_undo_flags_and_misuse():
    assert parse_undo([]).depth == 0
    spec = parse_undo(["-sd1"])
    assert (spec.selection, spec.depth) == (True, 1)
    assert parse_undo(["-dr"]).depth is None
    assert parse_undo(["-d", "3"]).depth == 3
    assert parse_undo(["-a", "-s"]).selection is False  # -a ignores -s
    assert parse_undo(["-A"]).action == "clear"
    for bad in (["-A", "-s"], ["-f", "-F"], ["-d9x"], ["-z"], ["x"]):
        with pytest.raises(ValueError):
            parse_undo(bad)


def test_undo_depth_zero_toggles_one_dir_and_root_drops_newest_layer():
    layer = _layer("/r", "/r/a", "/r/a/b")
    stack = [layer]
    assert undo_dir(stack, "/r/a", 0)
    assert not live(layer, "/r/a") and live(layer, "/r/a/b")
    assert undo_dir(stack, "/r/a", 0)  # toggles back
    assert live(layer, "/r/a")
    assert undo_dir(stack, "/r", 0) and stack == []


def test_undo_depth_window_and_recursive_use_spans_without_enumeration():
    layer = _layer("/r", "/r/a", "/r/a/b", "/r/a/b/c")
    stack = [layer]
    undo_dir(stack, "/r/a", 1)
    assert [live(layer, p) for p in ("/r/a", "/r/a/b", "/r/a/b/c")] == [
        False,
        False,
        True,
    ]
    undo_dir(stack, "/r/a", 1)  # repeated: restored
    assert all(live(layer, p) for p in ("/r/a", "/r/a/b", "/r/a/b/c"))
    undo_dir(stack, "/r/a", None)
    assert not any(live(layer, p) for p in ("/r/a", "/r/a/b", "/r/a/b/c"))
    assert live(layer, "/r") and stack == [layer]


def test_undo_recursive_drops_layers_rooted_below_and_levels_limit_it():
    above, deep, deeper = _layer("/r"), _layer("/r/a/b"), _layer("/r/a/b/c/d")
    stack = [above, deep, deeper]
    undo_dir(stack, "/r/a", 2)  # window: /r/a .. /r/a/b/c  -> `deep` (1 below) dropped
    assert stack == [above, deeper]
    undo_dir(stack, "/r/a", None)
    assert stack == [above]


def test_layers_for_all_is_bounded_by_boundary():
    mine, below, other = _layer("/r"), _layer("/r/a/x"), _layer("/q")
    assert layers_for_all([mine, below, other], "/r/a") == [mine, below]


def test_session_shows_whole_matched_dir_in_flat_listing():
    layer = _layer("/r", "/r/m", full=["/r/m"])
    assert layer.allows("/r/m") and layer.allows("/r/m/deep/file")
    assert not layer.allows("/r/other")


def test_prune_walk_skips_rejected_names_and_unfiltered_dirs():
    layer = _layer("/r", "/r/a", "/r/a/f")
    dirs, files = ["a", "z"], ["f", "g"]
    prune_walk(lambda d: [layer], "/r", dirs, files)
    assert (dirs, files) == (["a"], [])
    dirs, files = ["z"], ["g"]
    prune_walk(lambda d: [], "/r", dirs, files)  # no live layer: untouched
    assert (dirs, files) == (["z"], ["g"])
