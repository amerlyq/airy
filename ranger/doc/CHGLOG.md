2026-12-20-Sun-W50 #1
=====================

I'll unpack the archive and read the treefilter, flash_changes and clips plugins first.

Still reading the code: treefilter, flash_changes and clips are done; next are the clip name logic, the `<c s>` cycling and the existing tests, then I start editing.

Status: I've read everything relevant and am starting the edits. First step is a baseline test run, then the clip-regex fix, the `<c s>` needle fix, `tfilter_undo` and `select_flashing`.

Status: `select_flashing` and its tests pass. Left: key mappings in `rc.conf`, regression tests for the clip and sticky-needle fixes, a full test run, then packaging the changed files.

Works as a unit test, so I'll add it to the suite and run everything.

Six failures in untouched paste/guard tests. I'll run the same tests on a pristine extract to see whether they predate my changes.

Patch: `ranger-fixes.patch`, apply with `patch -p1` from `/d/airy/ranger`. It touches 14 files and was dry-run against the original archive.

Tests: 323 pass, up from 291, with 32 new tests. 6 tests fail identically on the untouched archive here (`move_dedup`, `pasteflow_options`, `vd_plugins_full_integration`, `vddangling_reliability`, `vdguard_async_paste`, `vdguard_move`). That's probably the sandbox (ranger 1.9.4, py3.12), but I haven't confirmed that.

Nothing was tried inside a live ranger session. The fixes are covered by tests against fake `fm`/directory objects, and `:flat_inode` itself was never run.

## treefilter
```
:tfilter_undo                 → -d0 : cwd only (as before)
  -d1..9 / -dr                → +N levels / whole subtree; repeat = toggle back
  -s                          → bases = selected dirs; with -d0 releases just those
  -a                          → layers covering cwd + layers rooted below
  -A                          → clear all layers
  -u                          → re-run newest covering layer's fd/rg in place
  -f / -F                     → flatten / unflatten remaining entries
```
- `-dN` and `-dr` are stored as a subtree window per layer (`spans`), with no directory enumeration.
- `-dr` drops layers rooted inside the subtree. Layers rooted above it are released instead, since dropping them would be too much.
- `-f` is a ranger `flat -1` whose walk skips everything the layers reject. A last-layer undo auto-unflattens, because an unpruned flat walk would scan the entire tree.
- `-f` also lists ancestor dirs of matches, since they are real entries.
- `-u` keeps the layer's position and its releases. It only re-runs the original fd/rg commands, so it won't pick up scope changes.
- Maps added: `aA` (`-A`), `ad` (`-dr`), `aD` (`-dr -s`), `aR` (`-u`), `aF` (`-f`), `aB` (`-F`).

## select_flashing
- `pv` select, `pV` filter, `pu` unfilter, `cnv` next. `-hN`, and `<count>` before `pv`, pick an older flashed set.
- With `-n`, `<count>` picks the count-th flashed entry in view order.
- Flashes of one dir within 1 s merge into a single set (`MERGE` in `fmops/flash.py`), because a big paste lands over several scan ticks.

## FIXMEs
- **Clip `· ` on non-clips:** the cause was `CLIP_SUFFIX` matching any trailing `v\d+` (`…hmv2`, `…imv2`, `…w40uv489`). The token must now follow `_`. This also means a bare `v2.mp4` is no longer a clip.
- **`<c s>` cycling:** the jump lands on `6-some.mp4`, and the next press searched that new basename instead of `some`. The original needle is now kept while the cursor stays where the jump landed. I took your BET option, as it needed little code.
- **Exact-match CHECK:** I couldn't reproduce a non-exact match. The needle fix may cover it. If it still happens, probably the `numeric`/`n` flag path in `vdsym` (`_cache.pics`) is adding non-exact hits. Tell me if you see it again and I'll look there.

## Risks
- **Walk wrapper:** the pruned-walk wrapper around `ranger_directory.walklevel` can be dropped if `cmds/view.py` reloads after it (marked `ALT:BUG` in the code).
- **Old code:** the old `tfilter_undo.execute` body is kept commented under `## ALT:`.


2026-12-20-Sun-W50 #2
=====================

    OLD:BUG:PERF: in ranger with all my plugins cmdline input (typing or pasting to ":...") becomes very very slow after some time,
        or after specifically accessing VD roots and some of the plugins functionality. Find root cause and fix it.

I'll start by listing everything that runs on each keypress while the console is open, which is the rhooks tick handlers and any console/UI patches.

`loader.work()` runs on every iteration of the main loop, so every `rhooks.on_tick` handler runs once per keystroke, not every ~2 s as the rhooks docstring says. Now the two tick handlers.

I think the cause is `flash_changes._scan` running on every keypress, and I've fixed it in `ranger-fixes.patch`, which now holds all earlier fixes plus this one. The new test passes, and the full suite shows only the same 6 sandbox failures as before. I haven't confirmed the speedup in your live ranger.

```
keypress → Loader.work() → rhooks ticks (every main-loop pass, NOT "every ~2 s")
  └ flash_changes._scan (MODE="any")
      └ scandir + lstat of every entry in EVERY dir in tabs ∪ _STATE.snapshots
          └ snapshots never pruned → every dir ever visited is rescanned per key
```

- **Cost:** one 50k-entry dir takes about 96 ms to scan on a warm cache. Every VD root you browse adds that to each keystroke, which is why it degrades with use and after touching VD roots. Pasting into `:` repeats it per character.
- **Not the cause:** the `vddangling` tick is cheap (a deadline compare).

## Fix (`plugins/flash_changes.py`)
- `_scan` does nothing while the `:` console is visible.
- Snapshots are pruned to dirs that a tab shows.
- Scans are rate-limited to one per 0.5 s (`SCAN_INTERVAL`).
- The next gap is at least `cost / 0.05` (`SCAN_DUTY`), so slow or remote dirs back off to about 5% of wall time.
- Flash latency for external changes becomes up to about 0.5 s plus the idle poll.
- Changes in a dir you left no longer flash when you come back, since the snapshot is now fresh on return. The old line is kept as an `## ALT` comment.

## Test and caveat
The new test checks no scandir while the console is open, no scan of unwatched dirs, and no rescan inside the interval.

If it is still slow after this, run `:rprofile` while typing in `:`. I haven't audited `pasteflow` or the other `rhooks.on_tick`/`on_cd` handlers, and that profile would point at any remaining cause.

The `rhooks.py` docstring still says ticks fire "≥ every ~2 s while idle". That is misleading, so tell me if you want it corrected.


2026-12-20-Sun-W50 #3
=====================

Checking the real ranger source for `execute_command`, `substitute_macros` and `shell`'s flag parsing.

Verifying against ranger 1.9.4 found that my earlier fix wouldn't work. I'm installing pytest and running the new tests now.

The failure is in my test, not the plugin: the `'<%s>'` printf format was itself expanded as a macro. I'll escape it as `%%s`.

My previous version would not have fixed the bug. I checked against ranger 1.9.4 source, and both updated files are in the cards. All 10 tests pass, including an end-to-end run through real zsh.

**What was wrong**
- `execute_console` pre-expands macros in `cmd.line` before `execute()` runs, unless `resolve_macros = False`.
- For a plain `Command` that expansion is unescaped, so `a b` and `c` arrive as `a b c`. That was the real bug.
- My earlier claim (`shell` re-expanding `%s` inside the quoted string) was also true, but it was secondary.

**The fix**
- `zs.resolve_macros = False`, so `%s` stays literal until `execute()`.
- `execute()` then calls `substitute_macros(escape=True)` once and `execute_command(argv, flags=...)` with a list.

**Checked against ranger source**
- `execute_command` just calls `run(cmd, **kw)`. A list means `shell=False`, and `flags` is a letters string, so my use was correct.
- `shell` actually takes one flag token (`-pw`). My join handles both `-pw` and `-p -w`.
- `ValueError` on macro failure (e.g. `%f` with no file) is now caught and sent to `notify`.

**Tests**
- The old test is kept commented as `## ALT`, since it asserted the superseded `execute_console("shell ...")` call.
- New tests cover:
  - flag forwarding
  - an empty command
  - a regression guard on `resolve_macros`
  - the real `execute_console` path with spaces, a quote and `$(...)` in file names
  - `%%` escaping
  - macro failure
  - real zsh: one argv item per file

**Gotchas**
- Any literal `%s` in your command now expands, e.g. `printf '<%s>'` needs `%%s`.
- Tests assume `plugins.zsh_aliases` is importable and `ranger` is installed.
