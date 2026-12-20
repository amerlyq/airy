2026-12-20-Sun-W50
==================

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
