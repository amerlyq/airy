"""Name transforms preserve split, glob, and regular-expression semantics."""

from fmops.yank import transform


def test_yank_transforms_keep_separator_and_regex_semantics():
    assert transform("one-two_three.txt", "split='-',1") == "two_three.txt"
    assert transform("one-two_three.txt", "glob='-*'") == "one"
    assert transform("one-two_three.txt", "regex=^one") == "-two_three.txt"
