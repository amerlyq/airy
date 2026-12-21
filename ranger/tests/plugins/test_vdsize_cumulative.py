"""Ranger loader and filter-stack adaptation for the VDBM size core."""

from types import SimpleNamespace

from plugins.vdmedia import size as dcsize

from vdbm.tree_size import SizeFilter


def test_ranger_loader_dispatches_core_results_and_finishes(monkeypatch):
    entry = SimpleNamespace(path="/synthetic/tree")
    results = []
    finished = []
    monkeypatch.setattr(dcsize._SIZES, "tree", lambda *_args: (3, 12))

    loader = dcsize._DcsizeLoader(
        fm=None,
        todo=[entry],
        mode="file",
        on_result=lambda item, result: results.append((item, result)),
        on_finish=lambda: finished.append(True),
    )
    list(loader.load_generator)

    assert results == [(entry, (3, 12))]
    assert finished == [True]


def test_filter_stack_adapter_reuses_and_updates_core_filter():
    from plugins.vdmedia.size import _set_filter

    directory = SimpleNamespace(filter_stack=[])
    _set_filter(directory, "file", hide_empty=True)
    first = directory.filter_stack[0]
    assert isinstance(first, SizeFilter)
    _set_filter(directory, "video", hide_empty=False)

    assert directory.filter_stack == [first]
    assert (first.mode, first.hide_empty) == ("video", False)
