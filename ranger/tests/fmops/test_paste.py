"""File-operation planning tests use adapters only through explicit callbacks."""

import os
from types import SimpleNamespace

from fmops.paste import (
    PasteHooks,
    PasteRequest,
    directory_names,
    directory_signature,
    landed_names,
    predict_moves,
    run_guard_chain,
)


def test_predict_moves_leaves_collision_names_to_the_adapter(tmp_path):
    (tmp_path / "same.txt").touch()

    def safe_path(path, taken):
        if not os.path.exists(path) and path not in taken:
            return path
        candidate = f"{path}_"
        number = 0
        while os.path.exists(candidate) or candidate in taken:
            candidate = f"{path}_{number}"
            number += 1
        return candidate

    moves = predict_moves(
        ["/first/same.txt", "/second/same.txt", "/third/other.txt"],
        str(tmp_path),
        overwrite=False,
        make_safe_path=safe_path,
    )

    assert list(moves.values()) == [
        str(tmp_path / "same.txt_"),
        str(tmp_path / "same.txt_0"),
        str(tmp_path / "other.txt"),
    ]


def test_predict_moves_skips_occupied_names_without_adapter_policy(tmp_path, caplog):
    (tmp_path / "same.txt").touch()

    moves = predict_moves(
        ["/first/same.txt", "/second/other.txt", "/third/other.txt"],
        str(tmp_path),
        overwrite=False,
    )

    assert moves == {"/second/other.txt": str(tmp_path / "other.txt")}
    assert "cannot predict destination of /first/same.txt" in caplog.text
    assert "cannot predict destination of /third/other.txt" in caplog.text


def test_custom_safe_path_collision_is_skipped_with_diagnostic(caplog, tmp_path):
    safe_path = lambda path, _taken: str(tmp_path / "same")

    moves = predict_moves(["/first/a", "/second/b"], str(tmp_path), False, safe_path)

    assert moves == {"/first/a": str(tmp_path / "same")}
    assert "cannot predict destination of /second/b" in caplog.text


def test_landed_names_detect_new_entries_or_overwrite_fallback():
    assert landed_names({"before"}, {"before", "created"}, ["/src/a"]) == {"created"}
    assert landed_names({"a"}, {"a"}, ["/src/a", "/src/b"]) == {"a"}


def test_directory_names_reports_unreadable_directory_as_empty(tmp_path):
    assert directory_names(str(tmp_path / "missing")) == set()


def test_directory_signature_tracks_no_follow_metadata(tmp_path):
    target = tmp_path / "target"
    target.write_text("content")
    link = tmp_path / "link"
    link.symlink_to(target)

    signature = directory_signature(str(tmp_path))

    assert signature["target"] == (
        target.stat().st_mtime_ns,
        target.stat().st_size,
        target.stat().st_ino,
    )
    assert signature["link"][2] == os.lstat(link).st_ino


def test_paste_request_owns_entries_landing_and_once_only_finish(tmp_path):
    destination = tmp_path / "dest"
    destination.mkdir()
    (destination / "created").touch()
    source = SimpleNamespace(path="/source/created")
    request = PasteRequest(
        "copy", str(destination), {source.path: source}, overwrite=True
    )
    request.before = set()
    request.drop(("/source/other",))
    completed = []
    request.after(lambda operation: completed.append(operation.landed()))
    failures = []

    assert request.paths == [source.path]
    assert request.overwrite
    assert request.landed() == {"created"}
    request.after(lambda _operation: (_ for _ in ()).throw(ValueError("callback")))
    request.finish(lambda callback, error: failures.append((callback, str(error))))
    request.finish(lambda callback, error: failures.append((callback, str(error))))
    assert completed == [{"created"}]
    assert len(failures) == 1 and failures[0][1] == "callback"


def test_guard_chain_preserves_order_and_ignores_duplicate_proceed():
    events = []
    operation = SimpleNamespace(launch=lambda: events.append("launch"))

    def first(_operation, proceed):
        events.append("first")
        proceed()
        proceed()

    def second(_operation, proceed):
        events.append("second")
        proceed()

    run_guard_chain(operation, [first, second], lambda *_: events.append("error"))

    assert events == ["first", "second", "launch"]


def test_guard_chain_reports_failure_and_aborts_launch():
    events = []

    def fail(_operation, _proceed):
        raise ValueError("bad guard")

    run_guard_chain(
        SimpleNamespace(launch=lambda: events.append("launch")),
        [fail],
        lambda guard, error: events.append((guard, str(error))),
    )

    assert events == [(fail, "bad guard")]


def test_paste_hooks_are_stable_and_replace_by_key():
    hooks = PasteHooks()
    first = lambda *_: None
    second = lambda *_: None
    replacement = lambda *_: None
    hooks.register("guard", "first", first, 20)
    hooks.register("guard", "second", second, 20)
    hooks.register("guard", "first", replacement, 20)

    assert hooks.ordered("guard") == [replacement, second]
