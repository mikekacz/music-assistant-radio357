"""
Offline tests for the Radio 357 API client's error handling.

``liked_program_ids`` must treat a patron-gated favourites endpoint (HTTP 403 from
the gateway) as "no favourites", not as a failure: that is the difference between
an empty library for a non-patron account and a crashed library sync.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from unittest.mock import AsyncMock, patch

from radio357.api import Radio357AccessError
from radio357.api import Radio357Api as _Radio357Api

if TYPE_CHECKING:
    from music_assistant.mass import MusicAssistant


def _api() -> _Radio357Api:
    """Build an API client whose HTTP layer is never called."""
    mass = cast("MusicAssistant", SimpleNamespace(http_session=None))
    return _Radio357Api(mass, logging.getLogger("test"))


async def test_liked_program_ids_are_empty_for_a_non_patron() -> None:
    """A 403 on the favourites endpoint is an empty list, not an error."""
    api = _api()
    request = AsyncMock(side_effect=Radio357AccessError("for patrons", 403))
    with patch.object(api, "_request", request):
        assert await api.liked_program_ids("token") == []


async def test_liked_program_ids_accept_a_bare_id_array() -> None:
    """The normal answer is a bare list of id strings."""
    api = _api()
    request = AsyncMock(return_value=(["44", "892"], {}))
    with patch.object(api, "_request", request):
        assert await api.liked_program_ids("token") == ["44", "892"]


async def test_liked_program_ids_accept_id_objects() -> None:
    """A small format change to objects with an `id` is tolerated."""
    api = _api()
    request = AsyncMock(return_value=([{"id": "44"}, {"id": 892}], {}))
    with patch.object(api, "_request", request):
        assert await api.liked_program_ids("token") == ["44", "892"]
