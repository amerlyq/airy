"""Visit-history transitions shared by file-manager adapters."""

from types import SimpleNamespace

import pytest

from fmops.history import record_visit


def _history(paths, index, maxlen=100):
    return SimpleNamespace(history=list(paths), index=index, maxlen=maxlen)


def test_record_visit_retraces_forward_entry_without_growing_history():
    history = _history(("a", "b", "c"), 0)

    record_visit(history, "b")

    assert history.history == ["a", "b", "c"]
    assert history.index == 1


@pytest.mark.parametrize(
    ("fork", "expected"),
    [("truncate", ["a", "x"]), ("insert", ["a", "x", "b", "c"])],
)
def test_record_visit_fork_policy(fork, expected):
    history = _history(("a", "b", "c"), 0)

    record_visit(history, "x", fork)

    assert history.history == expected
    assert history.index == 1


def test_record_visit_obeys_history_capacity_and_rejects_bad_policy():
    history = _history(("a", "b"), 1, maxlen=2)

    record_visit(history, "c")

    assert history.history == ["b", "c"]
    assert history.index == 1
    with pytest.raises(ValueError, match="unknown visit-history fork policy"):
        record_visit(history, "d", "merge")
