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


def test_flatten_walk_is_pruned_by_layers_and_unflatten_is_plain(monkeypatch, tmp_path):
    for rel in ("a/hit.txt", "a/miss.txt", "z/other.txt"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x")
    root = str(tmp_path)
    layer = treefilter._Session(root, {f"{root}/a", f"{root}/a/hit.txt"}, set(), "hit")
    monkeypatch.setattr(treefilter, "_stack", [layer])
    monkeypatch.setattr(treefilter, "_FLATTENED", {root})

    seen = [(r, sorted(d), sorted(f)) for r, d, f in treefilter._walklevel(root, -1)]
    assert seen == [(root, ["a"], []), (f"{root}/a", [], ["hit.txt"])]

    treefilter._FLATTENED.clear()  # unflattened dir: nothing is pruned
    plain = {r: sorted(f) for r, _, f in treefilter._walklevel(root, -1)}
    assert plain[f"{root}/a"] == ["hit.txt", "miss.txt"]
