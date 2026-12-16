"""Progress-counter filename parsing and formatting."""

from fmops.rename import progress_name


def test_progress_name_handles_total_mode_and_complete_marker():
    assert progress_name("job{5#2}", 4, total_mode=True) == "job{9#2}"
    assert progress_name("job{5#5}", 0) == "job{5$5}"
    assert progress_name("ordinary.txt", 1) is None
