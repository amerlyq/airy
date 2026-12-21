"""Context colors for workflow directories, clips, and links."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import ranger.gui.context as ranger_context
from colorschemes.airy import Scheme
from ranger.gui.color import default_colors

from plugins import airy_colorscheme as colors


def test_workflow_directory_and_suffix_colors_are_added():
    cases = [
        ("arc", "wf_log"),
        ("todo", "wf_todo"),
        ("&ref", "wf_ref"),
        ("_gen", "wf_gen"),
        ("#misc", "wf_misc"),
    ]
    for name, color in cases:
        _, result = colors.new_hook_before_drawing(
            SimpleNamespace(
                basename=name, is_file=False, is_directory=True, is_link=False
            ),
            [],
        )
        assert color in result
    file = SimpleNamespace(
        basename="episode.nou",
        is_file=True,
        is_directory=False,
        is_link=False,
        video=False,
    )
    assert "ext_nou" in colors.new_hook_before_drawing(file, [])[1]


def test_clip_color_identifies_v32_variant():
    file = SimpleNamespace(
        basename="scene_v32_v1.mp4",
        is_file=True,
        is_directory=False,
        is_link=False,
        video=True,
    )
    assert "clip_v32" in colors.new_hook_before_drawing(file, [])[1]


def test_rnvimr_bare_import_registers_color_context_keys():
    source = Path(__file__).resolve().parents[2] / "src"
    original_path = list(sys.path)
    module_name = "airy_colorscheme_rnvimr_test"
    try:
        sys.path[:] = [
            entry for entry in sys.path if Path(entry or ".").resolve() != source
        ]
        spec = importlib.util.spec_from_file_location(
            module_name,
            Path(__file__).resolve().parents[2] / "plugins" / "airy_colorscheme.py",
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        assert all(key.name in ranger_context.CONTEXT_KEYS for key in module.CustomKeys)
        assert all(
            hasattr(ranger_context.Context, key.name) for key in module.CustomKeys
        )

        context = ranger_context.Context(("file", "good"))
        assert Scheme().use(context) == default_colors
    finally:
        sys.modules.pop(module_name, None)
        sys.path[:] = original_path
