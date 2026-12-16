"""Selection and comparison mode parsing are independent of Ranger tabs."""

from types import SimpleNamespace

from fmops.diff import is_cmp_list, pick_selection


def test_comparison_selection_uses_cursor_or_marks_by_scope():
    a = SimpleNamespace(path="/a")
    b = SimpleNamespace(path="/b")
    x = SimpleNamespace(path="/x")

    assert pick_selection([], a, [], x, True) == [a, x]
    assert pick_selection([b], a, [], x, False) == [b, a]
    assert pick_selection([], a, [x], x, True) == [a, x]


def test_cmp_list_detects_only_verbose_byte_listing_modes():
    assert is_cmp_list(["cmp", "-l", "a", "b"])
    assert is_cmp_list(["cmp", "--verbose"])
    assert not is_cmp_list(["cmp", "-s", "a", "b"])
