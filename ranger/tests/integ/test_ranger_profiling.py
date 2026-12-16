"""Profiling capture and reports work without Ranger commands or clipboard state."""

from pathlib import Path

from integ import ranger_profiling as profiling


def test_profile_capture_writes_stats_and_markdown_report(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    profile_path = profiling.start_profile()
    assert profile_path is not None
    sum(range(10))
    stopped = profiling.stop_profile()

    assert stopped is not None
    assert Path(profile_path).is_file()
    assert Path(stopped[1]).is_file()
    report_path = profile_path + ".md"
    Path(report_path).write_text(profiling.markdown_report(profile_path))
    assert "Ranger performance profile" in Path(report_path).read_text()
