"""
Offline tests for the provider's account and identifier rules.

Both functions are pure: no server and no network are needed.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from music_assistant_models.errors import MediaNotFoundError

from radio357 import is_active_patron, split_episode_id


def test_active_patron_with_a_future_end_date() -> None:
    """A hash and a future end date mean an active subscription."""
    end = datetime.now(UTC) + timedelta(days=30)
    profile = {"patronIdHash": "abc", "subscriptionEndDate": end.isoformat()}
    assert is_active_patron(profile)


def test_lapsed_patron_has_nothing_active() -> None:
    """A past end date means the archive is closed again."""
    profile = {
        "patronIdHash": "abc",
        "subscriptionEndDate": "2000-01-01T00:00:00+00:00",
    }
    assert not is_active_patron(profile)


def test_account_without_a_hash_is_not_a_patron() -> None:
    """The hash, not the date, is what marks a paying account."""
    assert not is_active_patron({"subscriptionEndDate": "2999-01-01T00:00:00Z"})


def test_missing_end_date_is_not_a_patron() -> None:
    """No date means no proven subscription."""
    assert not is_active_patron({"patronIdHash": "abc"})


def test_non_string_end_date_is_not_a_patron() -> None:
    """A non-string date is ignored rather than crashing."""
    assert not is_active_patron({"patronIdHash": "abc", "subscriptionEndDate": 5})


def test_unparsable_end_date_is_not_a_patron() -> None:
    """A malformed date is ignored rather than crashing."""
    assert not is_active_patron({"patronIdHash": "abc", "subscriptionEndDate": "not-a-date"})


def test_episode_id_splits_into_programme_and_episode() -> None:
    """The provider id is `<programme>:<episode>`."""
    assert split_episode_id("44:638206") == ("44", "638206")


def test_episode_id_requires_both_parts() -> None:
    """A partial id is a not-found, not a silent wrong lookup."""
    for broken in ("44", "44:", ":638206", ""):
        with pytest.raises(MediaNotFoundError):
            split_episode_id(broken)
