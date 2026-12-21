"""The Ranger package adapter exposes checkout core modules without a prior install."""

from pathlib import Path

import pytest


@pytest.mark.integration
def test_core_bootstrap_without_pytest_src_path(run_isolated_test_module):
    result = run_isolated_test_module(Path(__file__))
    assert result.returncode == 0, result.stdout


def _run_isolated_case():
    import sys

    root = Path(__file__).resolve().parents[2]
    source = (root / "src").resolve()
    sys.path[:] = [
        entry for entry in sys.path if Path(entry or ".").resolve() != source
    ]
    sys.path.insert(0, str(root))

    import plugins  # noqa: F401  # importing registers the checkout core bootstrap

    assert str(source) in sys.path
    import fmops
    import fmops.paste
    import integ
    import vdbm
    import vdbm.guard
    import vdbm.tree_size

    assert fmops.__file__ is not None
    assert integ.__file__ is not None
    assert vdbm.__file__ is not None
    ranger_modules = sorted(
        name for name in sys.modules if name == "ranger" or name.startswith("ranger.")
    )
    assert not ranger_modules, (
        f"core bootstrap imported Ranger modules: {ranger_modules}"
    )


if __name__ == "__main__":
    _run_isolated_case()
