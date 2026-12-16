"""Date and per-application runtime paths have no file-manager dependency."""

from datetime import datetime

from fmops.base_util import runtime_file, today_date


def test_today_date_applies_the_configured_hour_boundary():
    now = datetime.now().astimezone()
    assert today_date(0) == now.strftime("%Y-%m-%d")


def test_runtime_file_uses_application_directory_and_creates_it(tmp_path):
    result = runtime_file("sample-app", "cwd", runtime_dir=str(tmp_path / "runtime"))

    assert result == str(tmp_path / "runtime" / "sample-app" / "cwd")
    assert (tmp_path / "runtime" / "sample-app").is_dir()


def test_runtime_file_override_replaces_application_subdirectory(tmp_path):
    override = tmp_path / "private" / "app"

    result = runtime_file("sample-app", "buffer", override_dir=str(override))

    assert result == str(override / "buffer")
    assert override.is_dir()
