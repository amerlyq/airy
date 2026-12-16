"""Prompt fitting leaves action text readable across terminal widths."""

from fmops.prompt import fit_prompt_text


def test_fit_prompt_text_keeps_full_name_when_it_fits():
    assert fit_prompt_text(40, "link ", "movie.mp4", " -- move? (y/C)") == (
        "link movie.mp4 -- move? (y/C)"
    )


def test_fit_prompt_text_uses_compact_tail_before_shortening_name():
    text = fit_prompt_text(
        25, "link ", "a-very-long-movie-name.mp4", " -- move? (yes/U/R/C)", " (y/U/R/C)"
    )
    assert text.startswith("link ")
    assert text.endswith(" (y/U/R/C)")
    assert "…" in text


def test_fit_prompt_text_drops_name_if_action_legend_alone_is_too_wide():
    assert fit_prompt_text(12, "link ", "name", " -- move?", " (y/C)") == "link  (y/C)"
