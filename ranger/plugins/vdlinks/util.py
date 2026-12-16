"""vdutil: Ranger-facing display and background-work helpers for VD plugins.

Pure filesystem and symlink operations live in fmops.symlink and are re-exported here.
"""

# ruff: noqa: F401 -- fmops helpers are re-exported for sibling adapters.

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Iterable
from vdbm.recovery_log import append_recovery_log
from fmops.prompt import fit_prompt_text

from vdbm import config as C

_LOG = logging.getLogger("ranger.vdsym")


try:
    from fmops.symlink import (
        _brief,
        _dangling,
        _gone,
        _hops,
        _link_text,
        _norm,
        _safe_readlink,
        _swap_link,
        replace_link,
    )
except ModuleNotFoundError as error:
    if error.name != "fmops":
        raise
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from fmops.symlink import (
        _brief,
        _dangling,
        _gone,
        _hops,
        _link_text,
        _norm,
        _safe_readlink,
        _swap_link,
        replace_link,
    )


def _recovery(op: str, lines: Iterable[str]) -> None:
    """Append what is about to happen, so a crash / cancel / error can be undone by hand."""
    try:
        append_recovery_log(C.RECOVERY_LOG, op, lines)
    except OSError as error:
        _LOG.warning("cannot write %s: %s", C.RECOVERY_LOG, error)


# --------------------------------------------------------------------------- #
# prompts / background work (shared by vdguard and vddangling)
# --------------------------------------------------------------------------- #


def fit_text(
    fm, prefix: str, name: str, tail: str, short_tail: str | None = None
) -> str:
    """Ranger adapter: get terminal width, then delegate prompt layout to the core."""
    try:
        width = int(fm.ui.termsize[1])
    except Exception:  # noqa: BLE001 - no UI (tests): do not cut
        width = 10_000
    return fit_prompt_text(width, prefix, name, tail, short_tail)


def run_async(fm, work, then, name: str = "vd") -> None:
    """work() in a daemon thread; then(result) back on ranger's main thread (polled by the
    loader, so no locking in `then`). result is None when work() raised (traceback logged)."""
    import threading

    from ranger.core.loader import Loadable

    box: list = []

    def target() -> None:
        try:
            box.append(work())
        except Exception:  # noqa: BLE001
            _LOG.exception("vdsym: background %s failed", name)
            box.append(None)

    threading.Thread(target=target, name=name, daemon=True).start()

    def poll():
        while not box:
            time.sleep(0.01)  # the loader calls us in a loop: do not spin
            yield
        then(box[0])

    fm.loader.add(Loadable(poll(), name), append=True)
