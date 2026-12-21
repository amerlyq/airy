"""Pytest coverage for plugin behavior that requires a fresh Ranger process."""

from pathlib import Path
import importlib

import pytest


@pytest.mark.integration
def test_vd_plugins_full_integration(run_isolated_test_module):
    result = run_isolated_test_module(Path(__file__))
    assert result.returncode == 0, result.stdout


def _run_isolated_case():
    """Process-isolated integration scenario for pasteflow, vdguard, vdconf, vdsym, and vddangling."""

    import sys
    import threading
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import importlib

    globals().update(
        {
            key: value
            for key, value in vars(
                importlib.import_module("pasteflow_test_support")
            ).items()
            if not key.startswith("__")
        }
    )

    # load like ranger: alphabetical, as plugins.<name>
    fm = None
    root = tempfile.mkdtemp()
    data = os.path.join(root, "data")
    view = os.path.join(root, "view")
    other = os.path.join(root, "data2")
    for d in (data, view, other, os.path.join(data, "sub")):
        os.makedirs(d)
    fm = make_fm(data)
    fm.execute_command = lambda *a, **k: None
    fm.bookmarks = types.SimpleNamespace(update_path=lambda *a: None)
    fm.tags.update_path = lambda *a: None
    links = importlib.import_module("plugins.vdlinks")
    mods = {
        "pasteflow": importlib.import_module("plugins.pasteflow"),
        "rhooks": importlib.import_module("plugins.rhooks"),
        "vdconf": links.vdconf,
        "vddangling": links.dangling,
        "vdguard": links.guard,
        "vdsym": links.symlink,
        "vdutil": links.util,
    }
    vd, guard, dang, C, pf = (
        mods["vdsym"],
        mods["vdguard"],
        mods["vddangling"],
        mods["vdconf"],
        mods["pasteflow"],
    )
    vd.vdsym.data_roots = (data, other)
    vd.vdsym.view_root = view
    C.DASHBOARD_ROOT = os.path.join(root, "dash")
    C.RECOVERY_LOG = os.path.join(root, "rec.log")
    C.WARM_ON_CD = False
    ui = fm.ui
    con = ui.console

    def mk(path, text="x"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").write(text)
        return path

    def load(d):
        dd = fm.get_directory(d)
        dd.load_content(schedule=False)
        return dd

    def goto(d):
        dd = load(d)
        fm.thistab.thisdir = dd
        fm.thistab.pathway = (dd,)
        fm.thistab.path = dd.path
        return dd

    def point(dd, name):
        dd.move_to_obj(os.path.join(dd.path, name))

    def cur():
        return fm.thisdir.files[fm.thisdir.pointer].basename

    def ok(condition, message):
        assert condition, message
        print("PASS " + message)

    # ---- core cache + search --------------------------------------------------- #
    f1 = mk(os.path.join(data, "x.mp4"), "video")
    os.symlink("../data/x.mp4", os.path.join(view, "x.mp4"))
    os.symlink(f1, os.path.join(view, "abs_x.mp4"))
    vd._cache.ensure(vd.vdsym.roots(), "validate")
    hits = vd.find_hits([f1])
    ok(
        sorted(os.path.basename(h.link) for h in hits) == ["abs_x.mp4", "x.mp4"],
        "find_hits sees both links",
    )
    cmd = vd.vdsym("vdsym -n x.mp4")
    cmd.fm = fm
    ok(os.path.join(data, "x.mp4") in cmd._matches(), "vdsym _matches finds file")

    # ---- :vdsym.execute preflight chain (dangling baseline then new dangling prompt) ---- #
    sel = []
    fm.select_file = lambda p: sel.append(p)
    vd._cache.dirs.clear()
    vd._cache.views.clear()
    vd._cache.rootver.clear()
    query_threads = []
    original_query_data = vd.vdsym._query_data

    def track_query_data(command, flags, names):
        query_threads.append(threading.get_ident())
        return original_query_data(command, flags, names)

    vd.vdsym._query_data = track_query_data
    preflight_threads = []
    original_compare = dang._compare

    def track_compare(*args, **kwargs):
        preflight_threads.append(threading.get_ident())
        return original_compare(*args, **kwargs)

    dang._compare = track_compare
    ui_thread = threading.get_ident()
    c1 = vd.vdsym("vdsym -b -q x.mp4")
    c1.fm = fm  # -q only refreshes; first check = baseline, no prompt
    c1.execute()
    assert fm.loader.has_work()
    pump(fm)
    assert query_threads and all(thread != ui_thread for thread in query_threads)
    assert preflight_threads and all(
        thread != ui_thread for thread in preflight_threads
    )
    ok(not con.asked, "preflight: baseline silent")
    os.symlink("../data/gone.mp4", os.path.join(view, "gone.mp4"))
    c2 = vd.vdsym("vdsym -q x.mp4")
    c2.fm = fm
    con.answers[:] = ["c"]
    dang._mon.validated = None
    c2.execute()
    pump(fm)
    ok(
        con.asked and "newly dangling" in con.asked[-1],
        "preflight: new dangling link prompts",
    )
    con.asked.clear()
    os.unlink(os.path.join(view, "gone.mp4"))
    dang._mon.known = set()

    # ---- guard: cut without prompt; ask at paste (U = update links) ---- #
    d = goto(data)
    point(d, "x.mp4")
    con.answers[:] = ["U"]
    fm.cut()
    pump(fm)
    ok(not con.asked, "cut does not prompt")
    sub = os.path.join(data, "sub")
    goto(sub)
    fm.paste()
    pump(fm)
    ok(
        any("2 symlinks" in a and "move?" in a for a in con.asked),
        "paste prompts about 2 symlinks",
    )
    new = os.path.join(sub, "x.mp4")
    ok(os.path.exists(new) and not os.path.exists(f1), "file moved")
    l = os.path.join(view, "x.mp4")
    la = os.path.join(view, "abs_x.mp4")
    ok(
        os.path.realpath(l) == os.path.realpath(new)
        and os.readlink(l) == "../data/sub/x.mp4",
        "relative link re-pointed: " + os.readlink(l),
    )
    ok(
        os.path.realpath(la) == os.path.realpath(new),
        "absolute link re-pointed: " + os.readlink(la),
    )
    ok(cur() == "x.mp4", "jump after guarded move")

    # ---- guard: cancel at paste time unmarks ---------------------------------------- #
    con.asked.clear()
    d = goto(sub)
    cancel_file = mk(os.path.join(sub, "cancel.mp4"))
    os.symlink(cancel_file, os.path.join(view, "cancel.mp4"))
    point(d, "cancel.mp4")
    con.answers[:] = ["c"]
    fm.cut()
    pump(fm)
    ok(bool(fm.copy_buffer) and fm.do_cut, "cut leaves buffer until paste")
    goto(other)
    fm.paste()
    pump(fm)
    ok(any("move?" in a for a in con.asked), "paste asks before cancel")
    ok(
        bool(fm.copy_buffer)
        and fm.do_cut
        and os.path.exists(cancel_file)
        and not os.path.exists(os.path.join(other, "cancel.mp4")),
        "cancel at paste leaves buffer and source",
    )
    os.unlink(os.path.join(view, "cancel.mp4"))

    # ---- guard: cut WITHOUT hook prompt (buffer set directly) -> prompt at paste, R = replace ---- #
    con.asked.clear()
    guard._POLICY.clear()
    d = goto(sub)
    sd = load(sub)
    fm.copy_buffer = {f for f in sd.files_all if f.basename == "x.mp4"}
    fm.do_cut = True
    con.answers[:] = ["R"]
    tgt = goto(other)
    fm.paste()
    pump(fm)
    ok(any("move?" in a for a in con.asked), "paste-time move prompt")
    ok(os.path.exists(os.path.join(other, "x.mp4")), "moved to other root")
    links = sorted(os.listdir(view))
    print("   view after R:", links)
    ok(
        all(
            os.path.realpath(os.path.join(view, n))
            == os.path.join(os.path.realpath(other), "x.mp4")
            for n in links
        ),
        "links follow (R)",
    )

    # ---- dup-link filtering: copy ---------------------------------------------------- #
    tgtfile = mk(os.path.join(data, "t.bin"))
    os.symlink(tgtfile, os.path.join(view, "dup"))
    os.makedirs(os.path.join(root, "view2"))
    os.symlink(tgtfile, os.path.join(root, "view2", "dup"))
    vd2 = load(view)
    fm.copy_buffer = {f for f in vd2.files_all if f.basename == "dup"}
    fm.do_cut = False
    goto(os.path.join(root, "view2"))
    fm.notes.clear()
    fm.paste()
    pump(fm)
    ok(
        any("same target" in n for n, _ in fm.notes)
        and sorted(os.listdir(os.path.join(root, "view2"))) == ["dup"],
        "copy skips duplicate link",
    )

    # ---- paste_symlink: dup + normal, with jump --------------------------------------- #
    os.chdir(os.path.join(root, "view2"))
    sd = load(data)
    fm.copy_buffer = {f for f in sd.files_all if f.basename == "t.bin"}
    fm.notes.clear()
    fm.paste_symlink()
    pump(fm)
    ok(
        sorted(os.listdir(os.path.join(root, "view2"))) == ["dup", "t.bin"]
        and cur() == "t.bin",
        "paste_symlink creates + jumps",
    )
    fm.notes.clear()
    fm.paste_symlink()
    pump(fm)
    ok(
        any("same target" in n for n, _ in fm.notes)
        and sorted(os.listdir(os.path.join(root, "view2"))) == ["dup", "t.bin"],
        "paste_symlink skips duplicate",
    )

    # ---- leave_symlink -------------------------------------------------------------- #
    con.asked.clear()
    guard._POLICY.clear()
    a = mk(os.path.join(data, "ls.txt"))
    d = goto(data)
    fm.copy_buffer = {f for f in load(data).files_all if f.basename == "ls.txt"}
    fm.do_cut = True
    guard._POLICY[a] = "y"
    goto(other)
    fm.paste(leave_symlink=True)
    pump(fm)
    ok(
        os.path.islink(a) and os.path.exists(os.path.join(other, "ls.txt")),
        "leave_symlink: source link left: "
        + (os.readlink(a) if os.path.islink(a) else "-"),
    )
    fm.copy_buffer = {f for f in load(other).files_all if f.basename == "ls.txt"}
    fm.do_cut = False
    fm.notes.clear()
    fm.paste(leave_symlink=True)
    ok(any("requires cut" in n for n, _ in fm.notes), "leave_symlink needs cut")

    # ---- dangling overwrite job ---------------------------------------------------- #
    od = os.path.join(root, "ow")
    os.makedirs(od)
    os.symlink("nowhere", os.path.join(od, "q.txt"))
    q = mk(os.path.join(data, "q.txt"), "real")
    fm.copy_buffer = {f for f in load(data).files_all if f.basename == "q.txt"}
    fm.do_cut = False
    goto(od)
    fm.paste(overwrite=True)
    pump(fm)
    ok(
        open(os.path.join(od, "q.txt")).read() == "real"
        and not os.path.islink(os.path.join(od, "q.txt"))
        and sorted(os.listdir(od)) == ["q.txt"],
        "overwrite over dangling link; no leftovers",
    )

    # ---- rename guard ------------------------------------------------------------------ #
    ren = mk(os.path.join(data, "r.txt"))
    os.symlink(ren, os.path.join(view, "r.txt"))
    d = goto(data)
    os.chdir(data)
    point(d, "r.txt")
    con.answers[:] = ["U"]
    con.asked.clear()
    rc = guard.rename("rename r2.txt")
    rc.fm = fm
    rc.execute()
    pump(fm)
    ok(
        os.path.exists(os.path.join(data, "r2.txt"))
        and os.path.realpath(os.path.join(view, "r.txt"))
        == os.path.realpath(os.path.join(data, "r2.txt")),
        "rename + re-point",
    )

    # ---- re-exec safety of everything ------------------------------------------------- #
    for n in ("rhooks", "pasteflow", "vdguard", "vddangling", "vdsym"):
        importlib.reload(mods[n])
        importlib.reload(mods[n])
    from ranger.core.actions import Actions

    ok(
        Actions.paste.__wrapped__.__qualname__ == "Actions.paste",
        "single wrapper level after reloads",
    )
    ok(len(pf._REG["guard"]) == 3, "guards not duplicated: %s" % list(pf._REG["guard"]))


if __name__ == "__main__":
    _run_isolated_case()
