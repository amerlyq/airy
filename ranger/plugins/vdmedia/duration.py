import os

from ranger.container.directory import Directory
from ranger.container.fsobject import FileSystemObject
from vdbm import duration as _duration_core
from vdbm import vdprobe
from . import clips

try:
    from ranger.api import register_linemode
    from ranger.api.commands import Command
    from ranger.core.filter_stack import stack_filter
    from ranger.core.linemode import DEFAULT_LINEMODE, LinemodeBase
    from ranger.core.shared import FileManagerAware
    import ranger.gui.context as gui_context
    import ranger.gui.widgets.browsercolumn as browsercolumn
except Exception:
    pass
else:
    _st = _duration_core.followed_file_stat

    def get_duration_mediainfo(path: str, st=None) -> int:
        """
        Duration in milliseconds (vdprobe: native parse + inode-keyed cache).
        Returns: -1 if not media, 1 if zero, otherwise duration in ms.
        """
        return _duration_core.positive_duration(path, st, vdprobe.duration)

    Directory.sort_dict["duration"] = lambda x: get_duration_mediainfo(x.path, _st(x))

    def duration_groups(files, tolerance=500):
        files = tuple(files)
        paths = list(dict.fromkeys(f.path for f in files if not f.is_directory))
        return _duration_core.group_by_duration(files, vdprobe.many(paths), tolerance)

    class view_duration(Command):
        """:view_duration [on|off|toggle] [grayout]

        on : sort by duration (reverse), use duration linemode, filter duration pairs
        grayout: keep unpaired files visible in dim gray
        off: back to natural sort + devicons, clear filter_stack
        """

        def execute(self):
            fm = self.fm
            mode = self.arg(1) or "toggle"
            grayout = len(self.args) > 2 and self.arg(2) == "grayout"
            extras = self.args[3:]
            clip_sorting = bool(extras)
            restore_filter = False
            if (
                mode not in ("on", "off", "toggle")
                or (
                    clip_sorting
                    and (
                        extras[0] != "clip_sorting"
                        or any(
                            item not in ("group", "decorate", "group+decorate")
                            for item in extras[1:]
                        )
                    )
                )
                or (len(self.args) > 2 and not grayout)
            ):
                return fm.notify(
                    "Usage: view_duration [on|off|toggle] [grayout] [clip_sorting [group] [decorate] [group+decorate]]",
                    bad=True,
                )
            duration_filter = next(
                (
                    item
                    for item in fm.thisdir.filter_stack
                    if isinstance(item, DurationFilter)
                ),
                None,
            )
            if mode == "toggle":
                if (
                    duration_filter is not None
                    and fm.thisdir.settings.sort != "duration"
                ):
                    # Keep the active filter mode while restoring its required sort.
                    mode = "on"
                    grayout = duration_filter.grayout
                    restore_filter = True
                elif duration_filter is not None:
                    mode = "off"
                else:
                    mode = "on"
            elif mode == "on":
                if (
                    duration_filter is not None
                    and fm.thisdir.settings.sort != "duration"
                ):
                    # First explicit activation after external sort change restores sort only.
                    grayout = duration_filter.grayout
                    restore_filter = True
                else:
                    restore_filter = False
            else:
                restore_filter = False
            path = fm.thisdir.path
            entering_duration = mode == "on" and duration_filter is None
            leaving_duration = mode == "off" and duration_filter is not None
            if entering_duration or leaving_duration:
                if entering_duration:
                    clips.enter_duration_view(path)
                else:
                    clips.leave_duration_view(path)
            if mode == "off":
                commands = (
                    "filter_stack clear",
                    "setlocal sort=natural",
                    "setlocal sort_reverse=False",
                    f"default_linemode path={path} devicons",  # FIXME: path is a regex, not escaped (as before)
                    "linemode devicons",
                )
            else:
                commands = (
                    "setlocal sort=duration",
                    "setlocal sort_reverse=True",
                    f"default_linemode path={path} duration",
                    "linemode duration",
                )
            for command in commands:
                fm.execute_console(command)
            if mode == "on" and not restore_filter:
                fm.thisdir.filter_stack[:] = [
                    item
                    for item in fm.thisdir.filter_stack
                    if not isinstance(item, DurationFilter)
                ]
                fm.thisdir.filter_stack.append(DurationFilter("", grayout=grayout))
            fm.thisdir.refilter()
            fm.thisdir.sort()
            if (
                clip_sorting
                and not restore_filter
                and not (entering_duration or leaving_duration)
            ):
                fm.execute_console("clip_sorting " + mode + " " + " ".join(extras[1:]))
            if entering_duration or leaving_duration:
                for file in fm.thisdir.files_all or []:
                    file.display_data.clear()
            fm.ui.redraw_main_column()

    @register_linemode
    class DurationLinemode(LinemodeBase):
        name = "duration"

        def filetitle(self, f: FileSystemObject, metadata: object) -> str:
            # Keep the configured devicon title in duration view; clip_grouping replaces its
            # icon with the tree marker only for names recognized as clips.
            devicons = f.linemode_dict.get("devicons")
            if devicons is not None and devicons is not self:
                return devicons.filetitle(f, metadata)
            return f.relative_path

        def infostring(self, f: FileSystemObject, metadata: object) -> str:
            ## FAIL: mimetype is empty for .mp4_*
            # if not f.is_file or not (f.video or f.audio):
            if not (f.is_file and (f.video or f.audio or ".mp4" in f.basename)):
                return self._get_default_infostring(f, metadata)

            ms = get_duration_mediainfo(f.path, _st(f))
            if ms <= 0:
                return self._get_default_infostring(f, metadata)
                # if ms < 0:
                #     return "ERR"
                # if ms == 0:
                #     return "ZERO"
            if ms <= 1:
                return "WTF"
            s, ms = divmod(ms, 1000)
            m, s = divmod(s, 60)
            sz = f"({f.size / 1024 / 1024:.1f}M) "
            return sz + (f"{m}:" if m else "") + f"{s:02d}.{ms:03d}"

        def _get_default_infostring(self, f: FileSystemObject, metadata: object) -> str:
            # OR: return DefaultLinemode().infostring(f, metadata)

            # 1. Fetch default mode string (usually "filename" or whatever DEFAULT_LINEMODE is)
            default_mode_name = DEFAULT_LINEMODE

            # Avoid recursion if DEFAULT_LINEMODE happens to be set to "duration"
            if default_mode_name == self.name:
                default_mode_name = "filename"

            # 2. Retrieve instance from file's linemode dictionary
            fallback_linemode = f.linemode_dict.get(default_mode_name)
            if fallback_linemode:
                return fallback_linemode.infostring(f, metadata)

            return ""

    @stack_filter("duration")
    class DurationFilter(FileManagerAware):
        def __init__(self, arg, grayout=False):
            self.tol = int(arg) if arg else 500
            self.grayout = grayout
            self._cache = {}  # dirpath -> (len(files_all), set(paired paths))

        def _scan(self, files):
            return _duration_core.paired_paths(files, vdprobe.many, self.tol)

        def paired(self, directory, f):
            d = directory.path
            files = self.fm.get_directory(d).files_all or []
            hit = self._cache.get(d)
            if hit is None or hit[0] != len(files):  # rescan if listing changed
                hit = self._cache[d] = (len(files), self._scan(files))
            return f.path in hit[1]

        def attached_to_paired_origin(self, directory, f):
            return _duration_core.attached_to_paired_origin(
                f,
                directory.files_all or [],
                clips.clip_source,
                lambda candidate: self.paired(directory, candidate),
            )

        def __call__(self, f):
            if f.is_directory:
                return True
            directory = self.fm.get_directory(os.path.dirname(f.path))
            if self.paired(directory, f) or self.grayout:
                return True
            return clips.grouping_enabled(
                directory.path
            ) and self.attached_to_paired_origin(directory, f)

        def __str__(self):
            suffix = "; unpaired dim" if self.grayout else ""
            return f"<Filter: duration pairs ±{self.tol}ms{suffix}>"

    if "duration_unpaired" not in gui_context.CONTEXT_KEYS:
        gui_context.CONTEXT_KEYS.append("duration_unpaired")
    setattr(gui_context.Context, "duration_unpaired", False)
    _old_hook_before_drawing = getattr(
        browsercolumn.hook_before_drawing,
        "_duration_original",
        browsercolumn.hook_before_drawing,
    )

    def _duration_color_hook(fsobj, colors):
        fsobj, colors = _old_hook_before_drawing(fsobj, colors)
        if fsobj.is_file:
            directory = FileManagerAware.fm.thisdir
            if os.path.dirname(fsobj.path) == directory.path:
                for item in directory.filter_stack:
                    is_unpaired = isinstance(item, DurationFilter) and not item.paired(
                        directory, fsobj
                    )
                    dim_clip = isinstance(
                        item, DurationFilter
                    ) and item.attached_to_paired_origin(directory, fsobj)
                    if is_unpaired and (item.grayout or dim_clip):
                        colors.append("duration_unpaired")
                        break
        return fsobj, colors

    browsercolumn.hook_before_drawing = _duration_color_hook
    _duration_color_hook._duration_original = _old_hook_before_drawing
