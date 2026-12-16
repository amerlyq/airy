"""VD result rotation is independent of Ranger's file-manager state."""

from vdbm.navigation import choose_jump_target


def test_forward_rotation_visits_each_match_once_before_restarting():
    state = None
    current = "first"
    observed = []
    for _ in range(4):
        target, _, _, state = choose_jump_target(
            current,
            ["first", "second"],
            state,
            normalize=lambda path: path,
            rotate=True,
        )
        observed.append(target)
        current = target

    assert observed == ["second", "first", "second", "first"]


def test_reverse_rotation_and_position_clamping():
    target, target_index, alternatives, _ = choose_jump_target(
        "current",
        ["first", "second"],
        None,
        normalize=lambda path: path,
        rotate=True,
        reverse=True,
    )
    assert (target, target_index, alternatives) == ("second", 2, 2)

    target, target_index, _, _ = choose_jump_target(
        "current",
        ["first", "second"],
        None,
        normalize=lambda path: path,
        position=99,
    )
    assert (target, target_index) == ("second", 2)


def test_default_jump_uses_adapter_fallback_and_rebuilds_changed_members():
    state = None
    target, _, _, state = choose_jump_target(
        "current",
        ["first"],
        state,
        normalize=lambda path: path,
        fallback=lambda: "dashboard-entry",
    )
    assert target == "dashboard-entry"

    target, _, _, replacement = choose_jump_target(
        "other",
        ["second"],
        state,
        normalize=lambda path: path,
        rotate=True,
    )
    assert target == "second"
    assert replacement["members"] == {"other", "second"}


def test_rotation_state_accepts_preexisting_plugin_reload_shape():
    old_state = {
        "members": {"current", "first"},
        "locations": ["current", "first"],
        "index": {"current": 0, "first": 1},
        "origin": "current",
    }

    target, _, _, _ = choose_jump_target(
        "current",
        ["first"],
        old_state,
        normalize=lambda path: path,
        rotate=True,
    )

    assert target == "first"
