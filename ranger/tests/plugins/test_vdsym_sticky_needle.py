"""`cs` (vdsym rotate from basename) keeps its needle while the cursor stays where it landed."""

from types import SimpleNamespace

from plugins.vdlinks import symlink

LINE = "vdsym --action=jump,rotate --source=basename"


def _cmd(fm, line=LINE):
    cmd = symlink.vdsym(line)
    cmd.fm = fm
    return cmd


def test_rotation_continues_with_original_needle_until_cursor_moves():
    fm = SimpleNamespace(thisfile=SimpleNamespace(basename="some", path="/v/some"))
    assert _cmd(fm)._names() == ["some"]

    # a jump landed on a differently named target: next press must still search "some"
    symlink._STICKY[id(fm)] = ("/d/2026-hmv/6-some.mp4", ["some"])
    fm.thisfile = SimpleNamespace(basename="6-some.mp4", path="/d/2026-hmv/6-some.mp4")
    assert _cmd(fm)._names() == ["some"]

    # cursor moved elsewhere (any other key): plain basename again
    fm.thisfile = SimpleNamespace(basename="other.mp4", path="/d/other.mp4")
    assert _cmd(fm)._names() == ["other.mp4"]
    symlink._STICKY.pop(id(fm), None)


def test_non_rotating_search_never_uses_sticky_needle():
    fm = SimpleNamespace(
        thisfile=SimpleNamespace(basename="6-some.mp4", path="/d/6-some.mp4")
    )
    symlink._STICKY[id(fm)] = ("/d/6-some.mp4", ["some"])
    assert _cmd(fm, "vdsym --action=jump --source=basename")._names() == ["6-some.mp4"]
    symlink._STICKY.pop(id(fm), None)
