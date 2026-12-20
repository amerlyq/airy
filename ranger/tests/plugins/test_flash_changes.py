"""Change flash stage, pending queues, and directory signatures."""

from plugins import flash_changes


def test_flash_stage_expires_and_advances(tmp_path):
    path = str(tmp_path / "changed")
    flash_changes._STATE.flashes[path] = 10.0
    assert flash_changes._stage(path, 9.95) == 3
    assert flash_changes._stage(path, 10.0) is None
    assert path not in flash_changes._STATE.flashes


def test_queue_merges_names_and_signature_tracks_files(tmp_path):
    (tmp_path / "one").write_text("a")
    flash_changes._STATE.pending.clear()
    flash_changes._queue(str(tmp_path), ["one"])
    flash_changes._queue(str(tmp_path), ["two"])
    assert flash_changes._STATE.pending[str(tmp_path)] == {"one", "two"}
    signature = flash_changes._signature(str(tmp_path))
    assert set(signature) == {"one"}
    assert len(signature["one"]) == 3


def _flash_fm(files):
    from types import SimpleNamespace

    marked = []
    directory = SimpleNamespace(
        path="/d",
        files=files,
        pointed_obj=files[0],
        filter_stack=[],
        refilter=lambda: None,
        mark_all=lambda value: marked.clear(),
        mark_item=lambda item, value: marked.append(item.path),
    )
    jumped = []
    fm = SimpleNamespace(
        thisdir=directory,
        notify=lambda *_a, **_kw: None,
        select_file=jumped.append,
        ui=SimpleNamespace(redraw_main_column=lambda: None),
    )
    return fm, directory, marked, jumped


def _run(fm, line, quantifier=None):
    cmd = flash_changes.select_flashing(line, quantifier)
    cmd.fm = fm
    cmd.execute()


def test_select_flashing_selects_filters_and_steps_through_last_flashed_set(
    monkeypatch,
):
    from types import SimpleNamespace

    files = [SimpleNamespace(path="/d/" + n) for n in "abcd"]
    fm, directory, marked, jumped = _flash_fm(files)
    history = flash_changes.FlashHistory()
    monkeypatch.setattr(flash_changes._STATE, "history", history, raising=False)
    history.record("/d", ["/d/b"], 0.0)
    history.record("/d", ["/d/c", "/d/d"], 10.0)  # newest set

    _run(fm, "select_flashing")
    assert marked == ["/d/c", "/d/d"]
    marked.clear()
    _run(fm, "select_flashing -h1")
    assert marked == ["/d/b"]

    _run(fm, "select_flashing -f")
    assert [type(f).__name__ for f in directory.filter_stack] == ["_FlashedFilter"]
    assert directory.filter_stack[0](files[2]) and not directory.filter_stack[0](
        files[0]
    )
    _run(fm, "select_flashing -F")
    assert directory.filter_stack == []

    _run(fm, "select_flashing -n")  # cursor on a: first flashed after it
    assert jumped == ["/d/c"]


def test_scan_skips_console_typing_unwatched_dirs_and_rate_limits(
    monkeypatch, tmp_path
):
    from types import SimpleNamespace

    watched, left = str(tmp_path / "w"), str(tmp_path / "left")
    (tmp_path / "w").mkdir()
    (tmp_path / "left").mkdir()
    ui = SimpleNamespace(console=SimpleNamespace(visible=True))
    tab = SimpleNamespace(path=watched)
    fm = SimpleNamespace(tabs={1: tab}, thistab=tab, ui=ui)
    state = flash_changes._STATE
    monkeypatch.setattr(state, "fm", fm)
    monkeypatch.setattr(state, "next_scan", 0.0, raising=False)
    monkeypatch.setattr(state, "snapshots", {left: {}})
    calls = []
    monkeypatch.setattr(flash_changes, "_signature", lambda d: calls.append(d) or {})
    monkeypatch.setattr(flash_changes, "MODE", "any")

    flash_changes._scan()
    assert (
        calls == [] and left not in state.snapshots
    )  # console open: no scandir at all

    ui.console.visible = False
    flash_changes._scan()
    assert calls == [watched]  # only the dir a tab shows
    flash_changes._scan()
    assert calls == [watched]  # inside SCAN_INTERVAL: no rescan per keypress
