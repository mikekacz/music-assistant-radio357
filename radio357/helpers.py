"""
Pure helpers for the Radio 357 provider.

Nothing here imports Music Assistant, so the rules can be unit-tested on a host
without the server installed. The provider converts the results into MA models.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

PAGE_SIZE = 250

IN_PROGRESS_FOLDER = "in-progress"
RECENTLY_PLAYED_FOLDER = "recently-played"


def page_count(total: int, page_size: int = PAGE_SIZE) -> int:
    """Return how many pages hold `total` items."""
    if total <= 0 or page_size <= 0:
        return 0
    return (total + page_size - 1) // page_size


def episode_position(total: int, page: int, index: int, page_size: int = PAGE_SIZE) -> int:
    """
    Return an episode's sort position, oldest to newest, from a newest-first listing.

    :param total: Number of episodes the programme reports.
    :param page: Zero-based page the episode was found on.
    :param index: Zero-based index within that page.
    :param page_size: Items per page.
    """
    return max(total - (page * page_size + index), 0)


def episode_title(item: dict[str, Any]) -> str:
    """Return the episode's own title, falling back to the programme name."""
    subtitle = str(item.get("subTitle") or "").strip()
    title = str(item.get("title") or "").strip()
    return subtitle or title or "Untitled episode"


def parse_published(value: Any) -> datetime | None:
    """Convert the API's millisecond timestamp to an aware UTC datetime."""
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value / 1000, tz=UTC)
    # fmt: skip is on this line because ruff format (≤0.17.6) rewrites the tuple to
    # the invalid `except OverflowError, OSError, ValueError:` form; see docs/development.md.
    except (OverflowError, OSError, ValueError):  # fmt: skip
        return None


def is_hls(url: str) -> bool:
    """Return whether the resolved URL is an HLS playlist rather than a file."""
    return ".m3u8" in url.split("?", 1)[0].lower()


def access_label(item: dict[str, Any]) -> str:
    """Return the episode's access tier as the API reports it."""
    return str(item.get("access") or "unknown")


def group_episode_ids(episode_ids: Sequence[str]) -> list[tuple[str, list[str]]]:
    """
    Group `<programme>:<episode>` ids by programme, keeping the given order.

    Music Assistant's playlog lists the most recently played episode first, so the
    resulting programmes are ordered by their most recent listening and each programme's
    episodes keep the same newest-first order. Ids that are not of that shape are dropped.

    :param episode_ids: Episode ids as the playlog reports them.
    """
    grouped: dict[str, list[str]] = {}
    for item_id in episode_ids:
        program_id, _, episode_id = item_id.partition(":")
        if not program_id or not episode_id:
            continue
        grouped.setdefault(program_id, []).append(item_id)
    return list(grouped.items())


def in_progress_label(programme: str, count: int) -> str:
    """
    Return the folder name for a programme with `count` unfinished episodes.

    :param programme: The programme's name.
    :param count: How many of its episodes are in progress.
    """
    return f"{programme} — {count} in progress"


def apply_browse_limit[T](items: Sequence[T], limit: int) -> list[T]:
    """
    Return at most `limit` items, all of them when the limit is 0 or negative.

    :param items: The items to cap.
    :param limit: The configured folder size; 0 means everything.
    """
    return list(items) if limit <= 0 else list(items[:limit])
