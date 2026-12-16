"""Ranger adapter maps visible file objects into the integration core search plan."""

from types import SimpleNamespace

from plugins import treefilter


def test_search_plan_adapts_marked_ranger_entries(monkeypatch, tmp_path):
    marked = SimpleNamespace(
        path=str(tmp_path / "marked"), basename="marked", is_directory=False
    )
    visible = SimpleNamespace(
        path=str(tmp_path / "visible"), basename="visible", is_directory=False
    )
    directory = SimpleNamespace(
        marked_items=[marked], files=[visible], files_all=[marked, visible]
    )
    monkeypatch.setattr(treefilter.shutil, "which", lambda _tool: "fake-rg")
    fm = SimpleNamespace(thisdir=directory)

    jobs, names = treefilter._plan(fm, "rg", ["-i", "needle"])

    assert jobs[0][0][0] == "fake-rg"
    assert jobs[0][0][-1] == str(tmp_path / "marked")
    assert names is None
