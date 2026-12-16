import os

import ranger.api
from fmops.navigation import parse_path_aliases
from ranger.core.fm import FM

old_hook_init = ranger.api.hook_init


def get_colorscheme(fm: FM) -> str:
    try:
        fpath = os.path.expanduser("~/.config/airy/theme")
        with open(fm.confpath(fpath), "r") as f:
            theme = f.readline()
    except OSError:
        theme = "dark"

    theme = {"dark": "solarized", "light": "solarized"}.get(theme, "solarized")

    if "256color" not in os.getenv("TERM"):
        theme = "default"
    return str(theme)


def aura_pathes(fm: FM) -> None:
    ## Generate key bindings for fast directory jumping
    fpathes = "/d/airy/airy/pathes"
    # fpathes = os.path.expanduser(
    #     os.environ.get("RANGER_PATH_ALIASES", "~/.config/airy/pathes")
    # )
    try:
        with open(fm.confpath(fpathes), "r") as f:
            pathes = f.read()
    except OSError:
        return fm.notify(fpathes, bad=True)

    # FIXME: allow ".#"
    for alias, path in parse_path_aliases(pathes):
        # ERR: ranger sorts by 2nd column by default... Qs: How to alterate?
        fm.execute_console("map " + alias + " cda " + path)


def hook_init(fm: FM) -> None:
    old_hook_init(fm)
    # fm.execute_console("set colorscheme " + get_colorscheme(fm))
    aura_pathes(fm)

    # DISABLED: I already have two sets: <F1>..<F9> and <A-1>..<A-9>
    # for fmt in ("\{0}", "<a-{0}>"):
    #     for i in range(9):
    #         fm.execute_console(("map " + fmt + " tab_open {0}").format(i+1))


ranger.api.hook_init = hook_init
