# Ranger plugin inventory

Inventory covers 44 regular files and 2 optional directory symlinks under `plugins/`, excluding
generated `__pycache__` files. Reusable file-manager operations live in `src/fmops/`; external-tool
integrations live in `src/integ/`; virtual-database behavior lives in `src/vdbm/`. Plugin files
adapt those modules to Ranger commands, hooks, UI, state, and API patches.

Ranger loads each plugin subdirectory as a package and scans its exported command classes. The
command, VD-link, and VD-media adapters share package entry points. Small related adapters for
sorting, xattr, linemodes, and clipboard commands share one file per function family.

## Files

| File | What it provides | Core ownership |
|---|---|---|
| `__init__.py` | Adds this checkout's `src/` packages to Ranger's import path. | Ranger import bootstrap. |
| `airy_colorscheme.py` | Adds workflow, annex, clip, and custom extension color contexts through Ranger draw hooks. | Clip suffix/tag rules: `vdbm.clip_names`. |
| `clipboard.py` | Adds `fm.get_clipboard*`, `fm.set_clipboard`, and `:yank_as`. | Clipboard process calls: `integ.clipboard`; name transforms: `fmops.yank`; Ranger FM bindings and command. |
| `cmds/` | Groups Ranger command adapters for `:actualee`, `:ag`, AVFS navigation, directory jumps, console/file creation, `:doc`, renaming, view state, and file transfer. Exports all command classes from its package initializer. | `*.py` adapt `fmops.navigation`, `fmops.document`, `fmops.rename`, `fmops.symlink`, `integ.search`, and Ranger commands, selection, loaders, and callbacks. |
| `diff_frontend.py` | Adds `:df`, selecting files across tabs and constructing comparison commands/fallbacks. | `fmops.diff`; Ranger tabs, command execution, and duration groups. |
| `directory_signal_scope.py` | Restricts Ranger directory signal callbacks to paths matching the changed local setting. | Ranger `Directory` signal patch. |
| `enca_deca.py` | Adds encrypt/compress and decrypt/decompress commands, selection handling, and clipboard prompts. | Pipeline stages and transport encoding: `integ.archive`; byte clipboard calls: `integ.clipboard`. |
| `flash_changes.py` | Fades changed or pasted browser entries, controls redraw/animation polling, and adds `:select_flashing` (select/filter/step through the last flashed set). | Filesystem snapshot: `fmops.paste.directory_signature`; flashed-set history and option rules: `fmops.flash`; Ranger color/UI hooks. |
| `gen_maps_and_opts.py` | Loads user path aliases and generates Ranger key maps during initialization. | Alias parsing/order: `fmops.navigation`; Ranger startup and console commands. |
| `history_navi.py` | Distinguishes normal steps from jumps, records per-tab history, and patches Ranger navigation/title display. | History transition rule: `fmops.history`. |
| `image_preview_imv2.py` | Synchronizes Ranger selection and imv navigation, with process/socket lifecycle management. | IPC commands, image classification, and batching: `integ.imv_ipc`. |
| `linemodes.py` | Registers byte-size, hex-size, links, timestamps, permission, and birth-time cross-reference linemodes. | Display adapters over Ranger file objects. |
| `macro_date.py` | Adds date spellings to Ranger action macros. | `integ.ranger_macros`. |
| `move_dedup.py` | Adds `:move_dedup` to merge selected directories into the current directory. | `fmops.dedup`. |
| `overview.py` | Adds opt-in j/k traversal across sibling directory contents. | Ranger directory traversal and commands. |
| `pasteflow.py` | Adapts Ranger copy/cut/paste methods, loaders, and directory signals to shared request and guard-chain primitives. | Request state, callback completion, guard ordering, and directory snapshots: `fmops.paste`; Ranger collision naming and paste API. |
| `ranger_loader_stdout_fix.py` | Applies a version-checked source patch to one Ranger command-loader expression. | Ranger `CommandLoader.generate` integration. |
| `_ranger_support.py` | Provides Ranger runtime-path mapping and structural types shared by command adapters. | `fmops.base_util.runtime_file`; Ranger API protocols. |
| `rhooks.py` | Shares reload-safe state and coordinates idempotent patches, cd callbacks, and idle ticks. | Ranger lifecycle and monkey-patch integration. |
| `rprofile.py` | Adds `:rprofile` commands for cProfile and line-trace capture/reporting. | `integ.ranger_profiling`. |
| `scaffold.py` | Adds scaffold add/remove commands, sort priority, color contexts, and startup key maps. | Path-list persistence: `fmops.scaffold`. |
| `sorting.py` | Registers birth-time, suffix, reverse-name, name-length, and change-time sort keys. | Adapts the shared `fmops.sorting` algorithms. |
| `treefilter.py` | Adds async fd/rg tree filters, process handling, Ranger directory patches, and `:tfilter_undo` (depth/selection/all/update/flatten). | Search planning, session, undo-window and flat-walk pruning rules: `integ.treefilter`. |
| `unused/hide_files.py` | Optional patch that hides selected system directories unless Ranger's hidden-file view is enabled. | Ranger `accept_file` integration. |
| `vdlinks/` | Groups Ranger adapters for symlink search/replacement, dangling-link monitoring, guarded moves/deletes/pastes, and their shared recovery, prompt, and loader callbacks. Exports `:vdsym`, `:dangling`, `:delete`, `:trash`, and `:rename`. | `symlink.py`, `dangling.py`, `guard.py`, and `util.py` adapt `vdbm.symlink_index`, `vdbm.query`, `vdbm.dangling`, `vdbm.guard`, `vdbm.move_transaction`, `fmops.symlink`, and `fmops.prompt`. |
| `vdmedia/` | Groups clip sorting/display, duration sorting/linemodes, and cumulative-size commands. Exports `:group_clips`, `:clip_sorting`, `:view_duration`, and `:dcsize`. | `clips.py`, `duration.py`, and `size.py` adapt `vdbm.clip_names`, `vdbm.vdprobe`, `vdbm.duration`, and `vdbm.tree_size`. |
| `xattr.py` | Registers the `:xattr` command and `xattr` linemode together. | Adapts validation, `chattr` argv, toggles, and `lsattr` from `integ.chattr`. |
| `zsh_aliases.py` | Adds `:zs`, sourcing configured zsh alias files before running a command. | Ranger shell command adapter. |

## Symlinks

| Link | Target | Current state |
|---|---|---|
| `ranger-archives` | `../ranger-archives` | Dangling until the optional sibling checkout exists. |
| `ranger_devicons` | `../ranger_devicons` | Dangling until the optional sibling checkout exists. |

Plugin modules remain adapters where behavior depends on Ranger classes, `Command` parsing, UI
prompts, loaders, or signals. Filesystem algorithms, parsers, policies, and report generation now
live in the reusable core modules above. The former top-level `base_util.py`, `vdconf.py`,
`inocache.py`, and `vdprobe.py` forwarding files are gone; shared behavior is imported directly
from `src/`, while Ranger-only VD helpers from `vdutil.py` live in `vdlinks/util.py`.
