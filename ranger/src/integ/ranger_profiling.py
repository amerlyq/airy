"""Reusable cProfile and line-trace capture/reporting primitives."""

from __future__ import annotations

import cProfile
import io
import os
import pstats
import sys
import time

PROFILER = None
PROFILE_PATH = None
TRACER = None
TRACE_PATH = None
TRACE_FILE = None
TRACE_LINES = {}
TRACE_EDGES = {}
TRACE_STACK = []
TRACE_CURRENT = None
TRACE_LAST_NS = 0


def profile_dir():
    # root = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    root = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    path = os.path.join(root, "ranger", "profiles")
    os.makedirs(path, exist_ok=True)
    return path


def latest_profile():
    root = profile_dir()
    paths = [
        os.path.join(root, name) for name in os.listdir(root) if name.endswith(".prof")
    ]
    return max(paths, key=os.path.getmtime) if paths else None


def markdown_report(path, limit=25):
    stats = pstats.Stats(path)
    lines = [
        "# Ranger performance profile",
        "",
        f"Profile: `{path}`",
        f"Total calls: `{stats.total_calls}`",
        f"Total time: `{stats.total_tt:.3f}s`",
    ]

    def table(title, sort_key):
        stats.sort_stats(sort_key)
        result = [
            "",
            f"## Top {limit} by {title}",
            "",
            "| cumulative | self | calls | location |",
            "|---:|---:|---:|---|",
        ]
        for func in stats.fcn_list[:limit]:
            cc, nc, tt, ct, _ = stats.stats[func]
            filename, lineno, name = func
            location = f"`{filename}:{lineno} ({name})`"
            result.append(f"| {ct:.3f}s | {tt:.3f}s | {cc}/{nc} | {location} |")
        return result

    lines.extend(table("cumulative time", "cumulative"))
    lines.extend(table("self time", "tottime"))
    lines.extend(
        ("", "Cumulative time includes callees.", "Self time excludes callees.")
    )
    return "\n".join(lines) + "\n"


def trace_name(frame):
    return (frame.f_code.co_filename, frame.f_code.co_firstlineno, frame.f_code.co_name)


def trace_label(item):
    filename, lineno, name = item
    return f"`{filename}:{lineno} ({name})`"


def line_trace(frame, event, arg):
    global TRACE_CURRENT, TRACE_LAST_NS, TRACE_FILE
    now = time.perf_counter_ns()
    if TRACE_CURRENT is not None:
        key = TRACE_CURRENT
        TRACE_LINES[key] = TRACE_LINES.get(key, 0) + now - TRACE_LAST_NS
    TRACE_LAST_NS = now
    if event == "call":
        key = trace_name(frame)
        if TRACE_STACK:
            edge = (TRACE_STACK[-1], key)
            TRACE_EDGES[edge] = TRACE_EDGES.get(edge, 0) + 1
        TRACE_STACK.append(key)
        TRACE_CURRENT = (
            frame.f_code.co_filename,
            frame.f_lineno,
            frame.f_code.co_name,
        )
        if TRACE_FILE:
            TRACE_FILE.write(f"CALL {now} {trace_label(key)}\n")
            TRACE_FILE.flush()
    elif event == "line":
        TRACE_CURRENT = (
            frame.f_code.co_filename,
            frame.f_lineno,
            frame.f_code.co_name,
        )
        if TRACE_FILE:
            TRACE_FILE.write(f"LINE {now} {trace_label(TRACE_CURRENT)}\n")
            TRACE_FILE.flush()
    elif event == "return":
        if TRACE_STACK:
            TRACE_STACK.pop()
        TRACE_CURRENT = TRACE_STACK[-1] if TRACE_STACK else None
        if TRACE_FILE:
            TRACE_FILE.write(
                f"RET  {now} {trace_label(TRACE_CURRENT) if TRACE_CURRENT else 'None'}\n"
            )
            TRACE_FILE.flush()
    return line_trace


def trace_report(path, limit=40):
    lines = [
        "# Ranger line-trace profile",
        "",
        f"Trace: `{path}`",
        "",
        "## Slow lines",
        "",
        "| time | location |",
        "|---:|---|",
    ]
    for key, ns in sorted(TRACE_LINES.items(), key=lambda x: x[1], reverse=True)[
        :limit
    ]:
        lines.append(f"| {ns / 1e9:.6f}s | {trace_label(key)} |")
    lines.extend(("", "## Call edges", "", "| calls | caller → callee |", "|---:|---|"))
    edges = sorted(TRACE_EDGES.items(), key=lambda x: x[1], reverse=True)[:limit]
    for (caller, callee), calls in edges:
        lines.append(f"| {calls} | {trace_label(caller)} → {trace_label(callee)} |")
    return "\n".join(lines) + "\n"


def start_profile() -> str | None:
    """Start cProfile and return its output path; return None if already active."""
    global PROFILER, PROFILE_PATH
    if PROFILER is not None:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    PROFILE_PATH = os.path.join(profile_dir(), f"ranger-{stamp}.prof")
    PROFILER = cProfile.Profile()
    PROFILER.enable()
    return PROFILE_PATH


def stop_profile() -> tuple[str, str] | None:
    """Stop cProfile, write its stats text file, and return both output paths."""
    global PROFILER, PROFILE_PATH
    if PROFILER is None:
        return None
    profiler, path = PROFILER, PROFILE_PATH
    PROFILER = PROFILE_PATH = None
    profiler.disable()
    profiler.dump_stats(path)
    report_path = path + ".txt"
    stream = io.StringIO()
    pstats.Stats(profiler, stream=stream).sort_stats("cumulative").print_stats(80)
    with open(report_path, "w") as report:
        report.write(stream.getvalue())
    return path, report_path


def start_trace(dump_to_file: bool = False) -> str | None:
    """Start line tracing; return output path or None if tracing already runs."""
    global TRACER, TRACE_PATH, TRACE_FILE, TRACE_LINES, TRACE_EDGES
    global TRACE_STACK, TRACE_CURRENT, TRACE_LAST_NS
    if TRACER is not None:
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    TRACE_PATH = os.path.join(profile_dir(), f"ranger-{stamp}.trace")
    TRACE_FILE = open(TRACE_PATH, "w") if dump_to_file else None
    if TRACE_FILE:
        TRACE_FILE.write(f"# Ranger line trace started at {stamp}\n")
        TRACE_FILE.flush()
    TRACE_LINES = {}
    TRACE_EDGES = {}
    TRACE_STACK = []
    TRACE_CURRENT = None
    TRACE_LAST_NS = time.perf_counter_ns()
    TRACER = line_trace
    sys.settrace(TRACER)
    return TRACE_PATH


def stop_trace() -> tuple[str, str] | None:
    """Stop tracing, write its Markdown report, and return trace/report paths."""
    global TRACER, TRACE_PATH, TRACE_FILE
    if TRACER is None:
        return None
    sys.settrace(None)
    trace_path = TRACE_PATH
    if TRACE_FILE:
        TRACE_FILE.write(
            f"# Ranger line trace ended at {time.strftime('%Y%m%d-%H%M%S')}\n"
        )
        TRACE_FILE.close()
        TRACE_FILE = None
    TRACER = TRACE_PATH = None
    report_path = trace_path + ".md"
    with open(report_path, "w") as report:
        report.write(trace_report(trace_path))
    return trace_path, report_path
