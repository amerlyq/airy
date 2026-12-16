"""Grouped Ranger adapters expose their commands to Ranger's plugin loader."""

from ranger.api.commands import Command


def _ranger_command_names(module):
    return {
        value.__name__
        for value in vars(module).values()
        if isinstance(value, type)
        and issubclass(value, Command)
        and value is not Command
    }


def test_command_package_exports_commands_for_ranger_loader():
    import plugins.cmds as commands

    actual = _ranger_command_names(commands)
    expected = {
        "actualee",
        "ag",
        "avfs_left",
        "avfs_right",
        "cda",
        "cd_gitroot",
        "cd_realdir",
        "cd_samedur",
        "cd_samedur_ji",
        "cd_shelldir",
        "console",
        "doc",
        "edit",
        "flat_inode",
        "link_orig",
        "mkdir",
        "mkdircd",
        "mvsel",
        "nrenum",
        "paste_flatlink",
        "paste_relink",
        "reload_rc",
        "rename_clipboard",
        "sort_reset",
        "toggle_preview_images",
        "touch",
        "unfilter",
    }
    missing = expected - actual
    assert not missing, f"Ranger command loader would miss: {sorted(missing)}"


def test_feature_adapters_export_their_commands():
    import plugins.clipboard as clipboard
    import plugins.vdlinks as vdlinks
    import plugins.vdmedia as vdmedia
    import plugins.xattr as xattr

    assert _ranger_command_names(vdlinks) >= {
        "vdsym",
        "dangling",
        "delete",
        "rename",
        "trash",
    }
    assert _ranger_command_names(vdmedia) >= {
        "clip_sorting",
        "group_clips",
        "view_duration",
        "dcsize",
    }
    assert _ranger_command_names(xattr) >= {"xattr"}
    assert _ranger_command_names(clipboard) >= {"yank_as"}


def test_combined_sorting_and_xattr_modules_load_all_adapters():
    import plugins.sorting as sorting
    import plugins.xattr as xattr

    assert callable(sorting.sort_by_birthtime), "birth-time sort adapter did not load"
    assert callable(sorting.sort_suffix), "similar-name sort adapter did not load"
    assert issubclass(xattr.xattr, Command), "xattr command adapter did not load"
    assert xattr.XAttrLinemode.name == "xattr", "xattr linemode adapter did not load"
