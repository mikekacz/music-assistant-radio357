"""
Offline tests for the provider's pure helpers.

The rules that turn Radio 357's API payloads into Music Assistant's conventions
(episode ordering, titles, timestamps, stream kind) live in `helpers.py` and do
not import the server, so they are cheap to cover.
"""

from __future__ import annotations

from datetime import UTC

from radio357.helpers import (
    apply_browse_limit,
    episode_position,
    episode_title,
    group_episode_ids,
    in_progress_label,
    is_hls,
    page_count,
    parse_published,
)


def test_newest_episode_gets_the_highest_position() -> None:
    """A newest-first listing becomes an oldest-first position."""
    assert episode_position(302, 0, 0) == 302
    assert episode_position(302, 0, 249) == 53


def test_positions_continue_across_pages() -> None:
    """The sequence does not restart on the next page."""
    assert episode_position(302, 1, 0) == 52
    assert episode_position(302, 1, 51) == 1


def test_short_listing_does_not_go_negative() -> None:
    """A stale index never yields a negative position."""
    assert episode_position(3, 0, 5) == 0


def test_page_count() -> None:
    """Pages are rounded up, and an empty list has none."""
    assert page_count(0) == 0
    assert page_count(1) == 1
    assert page_count(250) == 1
    assert page_count(251) == 2
    assert page_count(1443) == 6


def test_episode_title_prefers_the_subtitle() -> None:
    """`title` is the programme name; `subTitle` is the episode title."""
    assert episode_title({"title": "Zelig", "subTitle": "Zaczynanie"}) == "Zaczynanie"


def test_episode_title_falls_back_to_the_programme_name() -> None:
    """An episode without a subtitle keeps the programme name."""
    assert episode_title({"title": "Zelig", "subTitle": "  "}) == "Zelig"


def test_missing_title_is_reported() -> None:
    """An empty item still gets a readable name."""
    assert episode_title({}) == "Untitled episode"


def test_published_at_is_milliseconds() -> None:
    """`publishedAt` is a millisecond epoch, returned as aware UTC."""
    value = parse_published(1796364900000)
    assert value is not None
    assert value.tzinfo == UTC
    assert value.year == 2026


def test_published_at_absent_or_zero_is_none() -> None:
    """Zero and junk mean "unknown", not 1970."""
    assert parse_published(None) is None
    assert parse_published(0) is None
    assert parse_published("yesterday") is None


def test_m3u8_is_hls() -> None:
    """The older episodes arrive as an HLS playlist."""
    assert is_hls("https://radio357.s3.example/stream/x.m3u8")
    assert is_hls("https://x/y.m3u8?token=1")


def test_mp3_is_not_hls() -> None:
    """A direct file is a plain HTTP stream."""
    assert not is_hls("https://api.spreaker.com/download.mp3?key=abc")


def test_episodes_are_grouped_by_programme_in_playlog_order() -> None:
    """The newest play decides a programme's place, its episodes keep their order."""
    grouped = group_episode_ids(["44:3", "44:2", "4872:9", "44:1"])
    assert grouped == [("44", ["44:3", "44:2", "44:1"]), ("4872", ["4872:9"])]


def test_grouping_drops_ids_that_are_not_programme_and_episode() -> None:
    """A malformed id is skipped rather than counted under an empty programme."""
    assert group_episode_ids(["44", ":9", "44:", ""]) == []


def test_in_progress_label_names_the_programme_and_the_count() -> None:
    """The folder reads as the programme followed by how much is unfinished."""
    assert in_progress_label("Top Pink Floyd", 3) == "Top Pink Floyd — 3 in progress"
    assert in_progress_label("Top Pink Floyd", 1) == "Top Pink Floyd — 1 in progress"


def test_a_limit_caps_the_listing() -> None:
    """A configured size keeps the first items, the playlog's newest first order."""
    assert apply_browse_limit([1, 2, 3], 2) == [1, 2]


def test_a_limit_of_zero_keeps_everything() -> None:
    """Zero is the "show all" setting, not an empty folder."""
    assert apply_browse_limit([1, 2, 3], 0) == [1, 2, 3]
    assert apply_browse_limit([], 0) == []


def test_a_negative_limit_keeps_everything_too() -> None:
    """A value below zero cannot truncate a listing from the end."""
    assert apply_browse_limit([1, 2, 3], -5) == [1, 2, 3]
