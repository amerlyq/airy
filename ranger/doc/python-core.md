# Reusable Python core

`src/` holds reusable behavior that does not import Ranger. The `plugins/` directory adapts
that behavior to Ranger commands, signals, UI objects, and monkey patches; see
[`plugin-architecture.md`](plugin-architecture.md) for a file-by-file inventory.

## `fmops`

| Module | Responsibility |
|---|---|
| `base_util` | Completion result typing, local date strings, and generic per-application runtime paths. |
| `dedup` | Merge duplicate directory trees using filesystem operations. |
| `diff` | Select comparison inputs and recognize `cmp -l` output mode. |
| `document` | Find or create a named document in nearby documentation directories. |
| `history` | Apply bounded visit-history transitions with truncate or insert behavior. |
| `navigation` | Parse path aliases, rotate directory listings, and resolve directory-jump paths. |
| `paste` | Own host-neutral paste request state, once-only callbacks, ordered guard execution, and filesystem snapshots; collision naming is supplied by the adapter. |
| `prompt` | Fit prompt text to a terminal width while retaining the action legend. |
| `rename` | Parse and update progress-counter names. |
| `scaffold` | Persist, append, and remove scaffold path lists. |
| `sorting` | Produce filename/time keys and query Linux birth time with a safe fallback. |
| `symlink` | Read, inspect, rewrite, and replace symlinks without Ranger state. |
| `yank` | Transform names using split, glob, and regular-expression rules. |

## `vdbm`

| Module | Responsibility |
|---|---|
| `clip_names` | Detect clip siblings, classify suffixes, and produce grouped order. |
| `config` | Host-configurable settings consumed by the VD adapters. |
| `dangling` | Bounded dangling-link checks, mount policy, candidate lookup, and repair rules. |
| `duration` | Parse media durations and form duration-based groups. |
| `guard` | Find VD-dependent clip/link impacts, plan paste checks, and retain cut answers through buffer resets. |
| `inocache` | Persistent SQLite cache keyed by inode/path identity. |
| `navigation` | Select and cycle among VD search results without Ranger file objects. |
| `move_transaction` | Stage, commit, and roll back symlink changes around filesystem moves. |
| `query` | Parse VD search options, query indexes, format highlighted results, and read dismiss-key policy. |
| `recovery_log` | Append operation records and rotate the previous recovery log. |
| `symlink_index` | Cache directory scans, build indexes/backlinks, and write filesystem dashboards. |
| `tree_size` | Own scan service, result/cache metrics, codec policy, generic entry filters, and size-command entry selection. |
| `vdprobe` | Probe media duration/codec metadata and expose the command-line entry point. |

See [`vdprobe.md`](vdprobe.md) for CLI formats, probe fallbacks, and scan policy.

## `integ`

| Module | Responsibility |
|---|---|
| `archive` | Archive encryption/compression, base64 transport, and stream handling. |
| `chattr` | Validate `chattr` requests, plan toggles, and parse `lsattr` results. |
| `clipboard` | Run text and byte `xco`/`xci` commands with adapter-selected failure policy. |
| `imv_ipc` | Classify images and build imv socket commands and open batches. |
| `ranger_macros` | Add Ranger date spellings to the action macro mapping. |
| `ranger_profiling` | Capture and report Ranger cProfile and line-trace sessions. |
| `search` | Build ripgrep and editor command arguments from normalized inputs. |
| `treefilter` | Plan fd/rg searches and maintain tree-scoped result filters. |

## Install and use

The package metadata accepts Python `>=3.12,<3.15`; Python 3.14 is the primary runtime.
Install the core into the interpreter used by Ranger:

```sh
python -m pip install .
```

Standalone callers can import the core directly:

```python
from vdbm.vdprobe import lookup

result, cache_hit = lookup("/path/to/media.mp4")
```

Ranger command, VD-link, and VD-media adapters load through the `cmds/`, `vdlinks/`, and
`vdmedia/` plugin packages. Small sort-key, xattr, linemode, and clipboard adapters share
`sorting.py`, `xattr.py`, `linemodes.py`, and `clipboard.py`. Shared settings, cache, probe, and
filesystem behavior are imported directly from `vdbm`, `fmops`, and `integ`. Run the probe CLI with
`python -m vdbm.vdprobe`.

Run the complete default suite with the same interpreter:

```sh
python -m pytest -q
```

Python 3.12 can install and load the shared modules. Keep Python-version-specific optional
features guarded at their adapter boundary so an unavailable feature disables only that path.

VD roots and persistent data paths are host-configurable: `VDBM_DATA_ROOTS` is an
`os.pathsep`-separated list; `VDBM_VIEW_ROOT`, `VDBM_DASHBOARD_ROOT`, `VDBM_CACHE_ROOT`, and
`VDBM_SAMEDUR_ROOT_GLOB` override their XDG defaults. `VDPROBE_ANIM_ROOT` enables the special
gallery scan rule. `RANGER_DUPLICATE_DASHBOARD` configures the `cg` key's duplicate dashboard.
`VDBM_WARM_ON_CD=1` opts into background scanning on first entry; default is off to avoid
startup contention when a configured root is large or remote. First `vdsym` queries and
backlink replacement scans run through Ranger's loader, so a cold or remote index does not
block input while it is being built or validated.
