"""
Pure helpers for the Radio 357 provider.

Nothing here imports Music Assistant, so the rules can be unit-tested on a host
without the server installed. The provider converts the results into MA models.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

PAGE_SIZE = 250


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
