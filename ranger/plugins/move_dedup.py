"""Ranger command adapter for ``fmops.dedup.merge_directories``.

Usage: ``:move_dedup``; bind with ``map <key> move_dedup``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import ranger.api.commands

from fmops.dedup import merge_directories, supports_path_move


class move_dedup(ranger.api.commands.Command):
    """:move_dedup moves current directory content into the next tab."""

    def execute(self):
        if not supports_path_move():
            version = f"{sys.version_info.major}.{sys.version_info.minor}"
            self.fm.notify(
                f"move_dedup requires Python ≥ 3.14 "
                f"(pathlib.Path.move/copy); running {version}",
                bad=True,
            )
            return

        source = Path(self.fm.thisdir.path)
        destination = self._next_tab_path()
        if destination is None:
            return
        destination = Path(destination)
        if source.resolve() == destination.resolve():
            self.fm.notify("Source and destination are the same directory.", bad=True)
            return

        self.fm.notify(f"move_dedup: {source}  →  {destination}")
        counts = merge_directories(source, destination)
        self.fm.thisdir.load_content()
        for tab in self.fm.tabs.values():
            tab.load_content()
        self.fm.notify(
            f"Done — moved {counts.unique_moved} unique, "
            f"removed {counts.identical_removed} identical, "
            f"suffixed {counts.conflicts_suffixed} conflicting."
        )

    def _next_tab_path(self):
        """Return next tab path, wrapping around; None when no other tab exists."""
        tabs = self.fm.tabs
        sorted_keys = sorted(tabs)
        if len(sorted_keys) < 2:
            self.fm.notify("No other tab open — open a second tab first.", bad=True)
            return None
        current_index = sorted_keys.index(self.fm.current_tab)
        next_key = sorted_keys[(current_index + 1) % len(sorted_keys)]
        return tabs[next_key].path
