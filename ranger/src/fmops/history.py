"""Bounded visit-history bookkeeping, independent of navigation hooks."""

from __future__ import annotations


## ALG: one jump records old and new, relative to the CURRENT index (not to the list end!):
# A → D: [A, D] @D
# D → S1: current is already D; [A, D, S1]
# S1 → S2: [A, D, S1, S2]
# S2 → A: [A, D, S1, S2, A], so [5/5]
# history-back steps S2, S1, D, A, one entry per jump
# <H> from D to A: [A, D, S1, S2, A] @A is not touched by add; jumping A → D again:
#   next entry already is D → just move index forward, nothing is appended
# ALT:BUG: dedup messes history chain when chained symlinks walk you back to starting dir
def record_visit(history, item, fork: str = "truncate") -> None:
    """Make ``item`` current: stay, retrace an existing forward entry, or fork.

    The caller supplies mutable history state with ``history``, ``index``, and ``maxlen``
    fields; transition rules also work with ordinary list-backed history objects.
    """
    items = history.history
    if not items:
        items.append(item)
        history.index = 0
        return
    history.index = max(0, min(history.index, len(items) - 1))
    if items[history.index] == item:
        return
    next_index = history.index + 1
    if next_index < len(items) and items[next_index] == item:
        history.index = next_index
        return
    if fork == "truncate":
        del items[next_index:]
    elif fork != "insert":
        raise ValueError(f"unknown visit-history fork policy: {fork!r}")
    items.insert(next_index, item)
    history.index = next_index
    if history.maxlen and len(items) > history.maxlen:
        del items[0]
        history.index -= 1


__all__ = ("record_visit",)
