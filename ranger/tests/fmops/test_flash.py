"""Flashed-set history, option parsing and next-entry choice."""

import pytest

from fmops.flash import MERGE, FlashHistory, parse_select, pick_next


def test_burst_within_merge_window_is_one_set_and_later_flash_is_a_new_one():
    history = FlashHistory()
    history.record("/d", ["/d/a"], 0.0)
    history.record("/d", ["/d/b"], MERGE / 2)  # same paste, next scan tick
    history.record("/d", ["/d/c"], 10.0)
    assert history.get("/d") == {"/d/c"}
    assert history.get("/d", 1) == {"/d/a", "/d/b"}
    assert history.get("/d", 2) is None and history.get("/other") is None


def test_same_set_flashed_again_is_not_duplicated():
    history = FlashHistory()
    history.record("/d", ["/d/a"], 0.0)
    history.record("/d", ["/d/a"], 10.0)
    assert history.get("/d", 1) is None


@pytest.mark.parametrize(
    ("tokens", "quantifier", "expected"),
    [
        ([], None, ("select", 0)),
        (["-s"], None, ("select", 0)),
        ([], 2, ("select", 2)),  # <count> + default = older set
        (["-f"], 3, ("filter", 0)),  # count ignored for filter
        (["-F"], None, ("unfilter", 0)),
        (["-n"], 3, ("next", 0)),  # count belongs to pick_next
        (["-h1"], None, ("select", 1)),
        (["-nh", "2"], None, ("next", 2)),
    ],
)
def test_parse_select(tokens, quantifier, expected):
    spec = parse_select(tokens, quantifier)
    assert (spec.action, spec.back) == expected


@pytest.mark.parametrize("tokens", [["-f", "-n"], ["-h"], ["-h12"], ["-x"], ["a"]])
def test_parse_select_rejects_misuse(tokens):
    with pytest.raises(ValueError):
        parse_select(tokens)


def test_pick_next_wraps_and_count_picks_nth_flashed_in_view_order():
    order = ["a", "b", "c", "d"]
    flashed = {"b", "d"}
    assert pick_next(order, flashed, "a") == "b"
    assert pick_next(order, flashed, "b") == "d"
    assert pick_next(order, flashed, "d") == "b"  # wrap
    assert pick_next(order, flashed, "c", count=1) == "b"
    assert pick_next(order, flashed, "c", count=9) == "d"  # clamped
    assert pick_next(order, {"zz"}, "a") is None
