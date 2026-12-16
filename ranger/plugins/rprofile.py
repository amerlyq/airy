"""On-demand cProfile capture for ranger's main thread."""

from ranger.api.commands import Command

from integ import ranger_profiling as _profile_core

_profile_dir = _profile_core.profile_dir
_latest_profile = _profile_core.latest_profile
_markdown_report = _profile_core.markdown_report
_trace_name = _profile_core.trace_name
_trace_label = _profile_core.trace_label
_line_trace = _profile_core.line_trace
_trace_report = _profile_core.trace_report


class rprofile(Command):
    """:rprofile <start|stop|toggle|report|trace>"""

    def execute(self):
        action = self.arg(1) or "toggle"
        if action == "toggle":
            action = "stop" if _profile_core.PROFILER is not None else "start"

        if action == "start":
            path = _profile_core.start_profile()
            if path is None:
                return self.fm.notify("rprofile: already running")
            return self.fm.notify(f"rprofile: recording {path}")

        if action == "stop":
            result = _profile_core.stop_profile()
            if result is None:
                return self.fm.notify("rprofile: not running")
            path, report_path = result
            self.fm.set_clipboard(report_path.encode("utf-8"))
            return self.fm.notify(f"rprofile: wrote {path} and {report_path}")

        if action == "report":
            if _profile_core.PROFILER is not None:
                return self.fm.notify("rprofile: stop recording first", bad=True)
            path = _profile_core.PROFILE_PATH or _profile_core.latest_profile()
            if path is None:
                return self.fm.notify("rprofile: no profile found", bad=True)
            report_path = path + ".md"
            with open(report_path, "w") as report:
                report.write(_profile_core.markdown_report(path))
            try:
                # self.fm.set_clipboard(text.encode("utf-8"))
                self.fm.set_clipboard(report_path.encode("utf-8"))
                copied = "; copied to clipboard"
            except Exception:
                copied = ""
            return self.fm.notify(f"rprofile: wrote {report_path}{copied}")

        if action == "trace":
            subaction = self.arg(2) or "toggle"
            if subaction == "toggle":
                subaction = "stop" if _profile_core.TRACER is not None else "start"
            if subaction == "start":
                path = _profile_core.start_trace(self.arg(3) == "dump")
                if path is None:
                    return self.fm.notify("rprofile: line trace already running")
                dump_to_file = self.arg(3) == "dump"
                msg = (
                    f"rprofile: line tracing {path}"
                    if dump_to_file
                    else "rprofile: line tracing (memory only)"
                )
                return self.fm.notify(msg)
            if subaction == "stop":
                result = _profile_core.stop_trace()
                if result is None:
                    return self.fm.notify("rprofile: line trace not running")
                _trace_path, report_path = result
                try:
                    # self.fm.set_clipboard(text.encode("utf-8"))
                    self.fm.set_clipboard(report_path.encode("utf-8"))
                    copied = "; copied to clipboard"
                except Exception:
                    copied = ""
                return self.fm.notify(f"rprofile: wrote {report_path}{copied}")
            return self.fm.notify(
                "rprofile: trace use start, stop, or toggle", bad=True
            )

        return self.fm.notify("rprofile: use start, stop, toggle, or report", bad=True)
