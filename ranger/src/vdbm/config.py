"""vdconf: every setting of the VD plugins in one place (vdsym, vddangling, vdguard).

Plugins read `C.NAME` at call time, so `:eval` / a reload of this file changes behavior without
restarting (except default-argument values, which are bound at import).
Roots are configured through environment variables so the plugin works across hosts.
"""

from __future__ import annotations

import os

from .clip_names import CLIP_SUFFIX_PATTERN as CLIP_SUFFIX  # noqa: F401

# _XDG_DATA_HOME = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
# DASHBOARD_ROOT = os.path.expanduser(
#     os.environ.get(
#         "VDBM_DASHBOARD_ROOT",
#         os.path.join(_XDG_DATA_HOME, "ranger", "vdbm", "dashboards"),
#     )
# )
# VIEW_ROOT = os.path.expanduser(
#     os.environ.get(
#         "VDBM_VIEW_ROOT", os.path.join(_XDG_DATA_HOME, "ranger", "vdbm", "view")
#     )
# )
# DATA_ROOTS = tuple(
#     os.path.expanduser(root)
#     for root in os.environ.get("VDBM_DATA_ROOTS", "").split(os.pathsep)
#     if root
# )
# SAMEDUR_ROOT_GLOB = os.path.expanduser(
#     os.environ.get(
#         "VDBM_SAMEDUR_ROOT_GLOB",
#         os.path.join(_XDG_DATA_HOME, "ranger", "vdbm", "same-dur*"),
#     )
# )
# RECOVERY_LOG = os.path.join(
#     os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
#     "vdsym",
#     "moves.log",
# )

DASHBOARD_ROOT = "/t/bnm"
VIEW_ROOT = "/media/lexar/irome_view"
DATA_ROOTS = (
    "/media/lexar/vd",
    "/media/lexar/cache_vd",
    "/media/lexar/vd_ssdt5",
    "/media/lexar/irome",
)
SAMEDUR_ROOT_GLOB = "/t/dups/same-dur*"
RECOVERY_LOG = "/media/lexar/irome_db/vdbm/moves.log"


# Cache freshness before a :vdsym search.
#
# "validate" stat-walks every cached directory.
# It rescans only directories whose mtime changed.
# This catches changes made outside ranger.
# It is reliable when directory mtimes are reliable.
# It costs one stat per cached directory.
# It is the default.
#
# "visited" remembers each VD directory reached by ranger's cd signal.
# It remembers both the displayed spelling and realpath spelling.
# The next visited-mode search rescans each remembered directory subtree.
# Dashboard creation also remembers source directories plus symlink target directories.
# This cheaply catches work done during this ranger session.
# It can miss external changes in unvisited directories.
# It can miss a symlinked directory when ranger keeps an outside symlink-leaf spelling.
#
# "none" trusts the index except that gone matched paths are filtered out.
# "rescan" rebuilds every root from scratch.
#
# --modifiers=norefresh forces "none".
# --action=refresh forces "validate".
# --action=rescan forces "rescan".
REFRESH = "validate"
WARM_ON_CD = os.environ.get("VDBM_WARM_ON_CD", "").lower() in ("1", "true", "yes")
DELETE_SCANS_DIRS = True  # :delete also looks for links into directories being deleted


# Pictures live in "<dnum>" or "<dnum>-*" dirs directly under a parent named like one of these
# (the first "*" is the date prefix). Those dirs are never listed; for a needle "<dnum>-<idx>"
# the files "<dnum>-<idx>.<ext>" with 0..PICS_ZEROES zeroes before <idx> are probed instead.
# CHG(gallery kinds): pics | apics | manga | cos (vdserver GALLERY_KINDS / dl-pics), each plain and with an artist suffix. Same kinds as vdserver.is_gallery_dir.
#   RISK: "*-*-<kind>" also matches sorter dirs like '<date>-ph-<artist>-cos'; harmless unless such a dir holds '<dnum>' subdirs. manga is shared with the sorter kind "manga":
#   drop the two manga patterns to treat manga dirs as normal dirs again.
PICS_PARENTS = (
    "*-*-pics",
    "*-*-pics-*",
    "*-*-apics",
    "*-*-apics-*",
    "*-*-manga",
    "*-*-manga-*",
    "*-*-cos",
    "*-*-cos-*",
)
PICS_EXTS = ("mp4", "webp", "gif")
PICS_ZEROES = 3


LOCK_WAIT = (
    3.0  # s a guard waits for the cache lock (warm-up running) before asking blind
)


PRINT_BEFORE_PROMPT = (
    True  # page the symlink list before a move prompt (recovery on cancel/crash)
)


# "any" accepts the next key.
# Any other string accepts only its characters.
# Use "\n yqc" for Enter, space, y, q or c.
PRINT_DISMISS_KEYS = "any"


# Print-match emphasis is bold yellow.
# "rest" emphasizes matching basenames except for the search term.
# "needle" emphasizes the search term instead.
PRINT_HIGHLIGHT = "rest"


RACY_NS = 2_000_000_000  # dirs modified < 2s before their scan are re-read next time


# Dangling symlinks: bulkrename, shell mv / rm and other tools can't be hooked, so they are
# caught afterwards. Every :vdsym that refreshes compares the links that dangle now with the
# previous check and, before doing its job, tells you about new ones. If you then stop using
# vdsym, a ranger timer repeats the comparison once after DANGLING_QUIET s without VD activity.
DANGLING_MONITOR = True
DANGLING_QUIET = 30.0


# --------------------------------------------------------------------------- #
# prompts at cut / paste (vdguard)
# --------------------------------------------------------------------------- #

# Ask about symlinks / clips right at :cut (dd) so the answer is known before you move on.
# False: ask only at paste (pp).
## ALT: PROMPT_ON_CUT = True -- the answer is known before you move on, but update/replace
##      cannot be applied before the destination is known, and the prompt blocks cd-ing there.
PROMPT_ON_CUT = False

# "y" (leave links) at a move prompt: True = the links that will dangle are "knowingly left",
# i.e. NOT reported by the dangling monitor / /t/dangling dashboard; False = still reported.
ACK_LEFT_LINKS = False

# Scan for links in a background thread: "scanning..." shows at once, the prompt follows when
# the scan is done (a slow / remote root no longer freezes ranger at dd or pp).
ASYNC_SCAN = True

# --------------------------------------------------------------------------- #
# dangling monitor (vddangling): cost control
# --------------------------------------------------------------------------- #

# Directory holding one symlink per dangling link; the notification
# shows its path, :dangling opens it.
DANGLING_DASHBOARD = "/t/dangling"

# s the background / pre-flight check may spend statting links; links not answered in time are
# skipped (their mount is left alone for DANGLING_SLOW_SKIP s) instead of freezing ranger.
DANGLING_BUDGET = 6.0
DANGLING_PREFLIGHT_BUDGET = 3.0  # same, but when :vdsym waits for it on the main thread
DANGLING_WORKERS = 8  # parallel stats (hung NFS stats park in daemon threads)
DANGLING_SLOW_SKIP = 600.0

# Links whose TARGET lives on one of these filesystems are checked at most every
# DANGLING_REMOTE_EVERY s (an NFS stat can take seconds). :dangling always checks everything.
DANGLING_REMOTE_FS = ("nfs", "nfs4", "cifs", "smb3", "fuse.sshfs", "fuse.rclone")
DANGLING_REMOTE_EVERY = 900.0

# Periodic checks trust the cached link index; every DANGLING_REVALIDATE s one also stat-walks
# the cached directories (finds links created / removed behind ranger's back).
DANGLING_REVALIDATE = 1800.0
