"""VD move transactions update links without Ranger objects or callbacks."""

from types import SimpleNamespace

from vdbm.move_transaction import MoveTransaction
from vdbm.symlink_index import _Hit


class Cache:
    def __init__(self):
        self.visited = set()
        self.touched = []

    def touch(self, paths):
        self.touched.extend(paths)


def test_staged_move_transaction_repairs_link_after_file_lands(tmp_path):
    old = tmp_path / "old.mp4"
    new = tmp_path / "new.mp4"
    link = tmp_path / "view.mp4"
    old.write_text("video")
    link.symlink_to(old)
    cache = Cache()
    notices = []
    recoveries = []
    arms = []
    hit = _Hit(str(link), str(old), "", True)
    transaction = MoveTransaction(
        {str(old): str(new)},
        {str(old): "U"},
        [hit],
        dashboard_root=str(tmp_path / "dashboards"),
        cache=cache,
        arm_monitor=lambda: arms.append(True),
        recovery=lambda *args: recoveries.append(args),
        notify=lambda *args, **kwargs: notices.append((args, kwargs)),
        root_for_path=lambda path: str(tmp_path) if str(tmp_path) in path else None,
        recovery_log="/tmp/recovery.log",
    )

    assert transaction.stage()
    old.rename(new)
    transaction.finish()

    assert link.is_symlink()
    assert link.resolve() == new
    assert arms == [True]
    assert cache.touched
    assert notices == [(("symlinks: 1 updated, 0 replaced",), {"bad": False})]
    assert recoveries[0][0] == "staged 1 symlink(s)"
