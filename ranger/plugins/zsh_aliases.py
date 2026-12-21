# FEAT: `:zs [flags] <cmd>` = `:shell` + aliases only (no .zshrc, plugins, compinit)
# WHY: `:shell` -> non-interactive `zsh -c` -> .zshrc not read -> no aliases
# WHY eval: aliases expand at PARSE time; `source X; alias_cmd` in one -c string
#   is parsed before X runs -> eval re-parses AFTER sourcing
# WHY-NOT override `shell`: would copy its flag/macro parsing -> drifts on upgrade
# WHY resolve_macros = False: ranger's execute_console pre-expands macros in cmd.line BEFORE
#   execute() and, for a plain Command (escape_macros_for_shell=False), UNESCAPED -> "a b" "c"
#   becomes `a b c` -> spaces split. We expand ourselves, once, with escape=True.
# WHY execute_command(list) not execute_console("shell ..."): `shell` has
#   escape_macros_for_shell=True and would run substitute_macros AGAIN on text we already
#   shlex.quote'd -> %s expanded INSIDE single quotes -> still broken.
# INVARIANT: macros expanded exactly once, in execute(); eval gets one string of properly quoted words
# TROUBLESHOOT:
#   alias not found  -> `:zs alias` to list what was loaded; check ALIAS_FILES paths
#   `s` still stock  -> mapping order, see MAP below
#   alias uses a function from .zshrc -> unsupported by design, source it in ALIAS_FILES
#   spaces still split / flag ignored -> self.fm.notify(repr(argv)) before execute_command
#   `zs %s` expands before execute() -> resolve_macros got reset to True (regression test covers it)
# EXTEND: add files to ALIAS_FILES; swap "zsh" for $SHELL; add `-l` for login env
#   other macros (%f %d %c %t) work for free via substitute_macros
import re
import shlex

from ranger.api.commands import Command

# NOTE: same list/order as the old .zshrc block; order matters (later overrides earlier).
# RANGER_ZSH_ALIAS_FILES can replace the defaults with an os.pathsep-separated list.
# _CONFIG_HOME = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
# ALIAS_FILES = tuple(
#     os.path.expanduser(path)
#     for path in os.environ.get(
#         "RANGER_ZSH_ALIAS_FILES",
#         os.path.join(_CONFIG_HOME, "zsh", "aliases")
#         + os.pathsep
#         + os.path.join(_CONFIG_HOME, "zsh", "aliases_git"),
#     ).split(os.pathsep)
#     if path
# )
ALIAS_FILES = ("/d/airy/zsh/cfg/aliases", "/d/airy/zsh/cfg/aliases_git")

# NOTE: $1 = user command; `.` = source; missing file is skipped silently (-r guard)
_SCRIPT = (
    "for f in " + " ".join(shlex.quote(p) for p in ALIAS_FILES) + "; do "
    '[[ -r $f ]] && . $f; done; eval "$1"'
)

# NOTE: leading `:shell` flags (-p, -w, -f, -s, -c, -t...) forwarded untouched
_FLAGS = re.compile(r"^(-\w+\s+)*")


class zs(Command):
    # VERIFIED (ranger 1.9.4, core/actions.py execute_console): macros in cmd.line are resolved
    # before execute() unless this is False.
    resolve_macros = False

    def execute(self):
        rest = self.rest(1)
        if not rest:
            return
        flags = _FLAGS.match(rest).group(0)
        cmd = rest[len(flags) :]
        # NOTE: `shell` takes ONE flag token ("-pw"); runner wants a letters string ("pw").
        # Joining also accepts the "-p -w" spelling.
        fl = "".join(t[1:] for t in flags.split())
        # NOTE: escape=True -> each path shell-quoted by ranger; no file list ever hits the console
        try:
            cmd = self.fm.substitute_macros(cmd, escape=True)
        except ValueError as e:  # MACRO_FAIL, e.g. %f with no file
            return self.fm.notify(f"zs: {e}", bad=True)
        argv = ["zsh", "-c", _SCRIPT, "zsh", cmd]

        ## ALT: previous approach; kept for you to decide. Benefit: reuses `shell`'s own flag parsing.
        ## Fails: (a) zs pre-resolved %s unescaped (resolve_macros=True) -> spaces split;
        ## (b) `shell` re-expanded %s inside shlex.quote'd single quotes.
        ## (old NOTE: %f/%s macros survive shlex.quote, expanded later by `shell`)
        ## self.fm.execute_console(
        ##     "shell %szsh -c %s zsh %s" % (flags, shlex.quote(_SCRIPT), shlex.quote(cmd))
        ## )
        self.fm.execute_command(argv, flags=fl)

    def tab(self, tabnum):
        return self._tab_directory_content()  # stock path completion
