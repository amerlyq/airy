"""VD query parsing and matching stay usable outside Ranger."""

from vdbm.query import (
    format_matches,
    cache_mode,
    lookup,
    normalize_name,
    numeric_queries,
    parse_args,
    print_dismiss_spec,
    source_paths,
    without_sources,
)
from vdbm.symlink_index import _Index


def test_grouped_options_and_dashboard_root_parse_without_ranger():
    flags, names, dashboard = parse_args(
        "--action=jump,print --source=selection --dashboard=/tmp/results -- 123-0045.mp4"
    )

    assert flags == {"j", "p", "s", "d"}
    assert names == ["123-0045.mp4"]
    assert dashboard == "/tmp/results"


def test_numeric_picture_name_normalization_and_query_expansion():
    normalized = normalize_name("123-0045.webp", {"n"}, ("mp4", "webp"))

    assert normalized == "123-45"
    assert numeric_queries([normalized, "plain"]) == (("123", "45"),)


def test_lookup_supports_casefold_glob_and_symlink_only():
    index = _Index()
    index.add("/data/Video.MP4")
    index.link("/view/alias", "/data/video.mp4")

    assert lookup([index], ["VIDEO"], {"i", "g"}) == [
        "/data/Video.MP4",
        "/view/alias",
    ]
    assert lookup([index], ["video.mp4"], {"i", "l"}) == ["/view/alias"]


def test_format_matches_preserves_printf_escaping_and_supports_casefold():
    output = format_matches([r"/data/Video\ final.MP4"], ["video"], ignore_case=True)

    assert output == r"/data/\033[33;1mVideo\033[m\\ final.MP4"


def test_format_matches_can_highlight_the_remainder_and_link_target(tmp_path):
    target = tmp_path / "movie.mkv"
    link = tmp_path / "movie-link.mp4"
    target.touch()
    link.symlink_to(target)

    output = format_matches([str(link)], ["movie"], highlight_rest=True)

    assert r"\033[33;1m" in output
    assert output.count("movie") == 2
    assert output.count("  ->  ") == 1


def test_format_matches_uses_notfound_display_for_empty_results():
    assert format_matches([], ["needle"]) == r"\033[31;40;1mnotfound\033[m "


def test_print_dismiss_spec_normalizes_enter_and_space_labels():
    assert print_dismiss_spec("\n yqc") == (
        " [Enter/space/c/q/y]",
        ("", " ", "c", "q", "y"),
        False,
    )
    assert print_dismiss_spec("any") == (" [any key]", (), False)
    assert print_dismiss_spec(None) == (" [any key]", (), True)


def test_cache_mode_prioritizes_explicit_refresh_flags():
    assert cache_mode({"Q", "N", "q"}, "visited") == "rescan"
    assert cache_mode({"N", "q"}, "visited") == "none"
    assert cache_mode({"q"}, "none") == "validate"
    assert cache_mode(set(), "visited") == "visited"
    assert cache_mode(set(), "invalid") == "validate"


def test_source_paths_and_filtering_cover_implicit_source_modes():
    normalize = str.casefold
    assert source_paths({"s"}, [], ["/A"], None, [], normalize) == {"/a"}
    assert source_paths({"b"}, [], [], "/B", [], normalize) == {"/b"}
    assert source_paths({"y"}, [], [], None, ["/C"], normalize) == {"/c"}
    assert source_paths({"s"}, ["name"], ["/A"], None, [], normalize) == set()
    assert source_paths({"c", "s"}, [], ["/A"], None, [], normalize) == set()
    assert without_sources(["/a", "/b"], {"/a"}, normalize) == ["/b"]
