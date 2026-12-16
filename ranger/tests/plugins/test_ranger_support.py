"""Ranger runtime-path environment mapping."""

from plugins._ranger_support import tmpfile


def test_tmpfile_uses_ranger_override_and_creates_directory(tmp_path, monkeypatch):
    override = tmp_path / "runtime" / "ranger"
    monkeypatch.setenv("RANGER_TMPDIR", str(override))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "ignored"))

    result = tmpfile("cwd")

    assert result == str(override / "cwd")
    assert override.is_dir()


def test_tmpfile_defaults_to_xdg_runtime_ranger_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("RANGER_TMPDIR", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))

    assert tmpfile("buffer") == str(tmp_path / "ranger" / "buffer")
