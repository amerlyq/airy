"""Terminal-width formatting for prompts that preserve a compact action legend."""

from __future__ import annotations


def fit_prompt_text(
    width: int, prefix: str, name: str, tail: str, short_tail: str | None = None
) -> str:
    """Keep prefix and action text visible, shortening only the middle of ``name``."""
    if (
        short_tail is not None
        and len(prefix) + min(len(name), 12) + len(tail) > width - 1
    ):
        tail = short_tail
    room = width - 1 - len(prefix) - len(tail)
    if len(name) <= room:
        return prefix + name + tail
    if room < 6:
        return (prefix + tail)[: max(width - 1, 1)]
    head = room // 2
    return prefix + name[:head] + "…" + name[-(room - head - 1) :] + tail


__all__ = ("fit_prompt_text",)
