"""
Offline tests for the playlog-backed browse folders.

The provider reads Music Assistant's own playlog (there is no upstream listening
history), so the server side is faked: the tests check that the folders are grouped,
labelled and capped the way the provider promises, and that a vanished episode does
not break the listing.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

from music_assistant_models.config_entries import ConfigEntry, ProviderConfig
from music_assistant_models.enums import ConfigEntryType, MediaType, ProviderType
from music_assistant_models.errors import MediaNotFoundError
from music_assistant_models.media_items import (
    ItemMapping,
    PodcastEpisode,
    ProviderMapping,
)
from music_assistant_models.provider import ProviderManifest

from radio357 import (
    CONF_BROWSE_LIMIT,
    DEFAULT_BROWSE_LIMIT,
    SUPPORTED_FEATURES,
    Radio357,
)
from radio357.helpers import IN_PROGRESS_FOLDER, RECENTLY_PLAYED_FOLDER

INSTANCE = "radio357--test"


def _episode(
    item_id: str, name: str, *, resume_ms: int = 0, played: bool = False
) -> PodcastEpisode:
    """Build the episode the fake controller hands back."""
    program_id = item_id.partition(":")[0]
    return PodcastEpisode(
        item_id=item_id,
        provider=INSTANCE,
        name=name,
        provider_mappings={
            ProviderMapping(
                item_id=item_id,
                provider_domain="radio357",
                provider_instance=INSTANCE,
            )
        },
        podcast=ItemMapping(
            media_type=MediaType.PODCAST,
            item_id=program_id,
            provider=INSTANCE,
            name=f"Programme {program_id}",
        ),
        position=0,
        duration=1800,
        resume_position_ms=resume_ms,
        fully_played=played,
    )


class FakeMusicController:
    """The slice of the music controller the browse folders use."""

    def __init__(
        self,
        in_progress: list[ItemMapping],
        recent: list[ItemMapping],
        episodes: dict[str, PodcastEpisode],
    ) -> None:
        """Store the fake playlog rows and episodes."""
        self.in_progress = in_progress
        self.recent = recent
        self.episodes = episodes
        self.in_progress_calls: list[dict[str, Any]] = []
        self.recent_calls: list[dict[str, Any]] = []
        self.podcasts = SimpleNamespace(episode=self.episode)

    async def in_progress_items(self, **kwargs: Any) -> list[ItemMapping]:
        """Return the fake unfinished episodes."""
        self.in_progress_calls.append(kwargs)
        return self.in_progress

    async def recently_played(self, **kwargs: Any) -> list[ItemMapping]:
        """Return the fake playlog rows."""
        self.recent_calls.append(kwargs)
        return self.recent

    async def episode(self, item_id: str, provider_instance_id: str) -> PodcastEpisode:
        """Return one fake episode, as the controller does with its resume position."""
        if item_id not in self.episodes:
            raise MediaNotFoundError(f"episode {item_id} is gone")
        return self.episodes[item_id]


def _episodes(items: Sequence[Any]) -> list[PodcastEpisode]:
    """Narrow a browse result to the episodes it is expected to hold."""
    return [item for item in items if isinstance(item, PodcastEpisode)]


def _mapping(item_id: str, name: str) -> ItemMapping:
    """Build a playlog entry for an episode."""
    return ItemMapping(
        item_id=item_id,
        provider=INSTANCE,
        media_type=MediaType.PODCAST_EPISODE,
        name=name,
    )


def _provider(music: FakeMusicController, limit: int = DEFAULT_BROWSE_LIMIT) -> Radio357:
    """Build a provider instance wired to the fake controller."""
    entry = ConfigEntry(
        key=CONF_BROWSE_LIMIT,
        type=ConfigEntryType.INTEGER,
        default_value=DEFAULT_BROWSE_LIMIT,
    )
    entry.value = limit
    config = ProviderConfig(
        values={CONF_BROWSE_LIMIT: entry},
        type=ProviderType.MUSIC,
        domain="radio357",
        instance_id=INSTANCE,
    )
    manifest = ProviderManifest(
        type=ProviderType.MUSIC,
        domain="radio357",
        name="Radio 357",
        description="",
        codeowners=["@mikekacz"],
    )
    mass = SimpleNamespace(cache=object(), music=music)
    return Radio357(mass, manifest, config, SUPPORTED_FEATURES)  # type: ignore[arg-type]


def _stub_programmes(provider: Radio357, names: dict[str, str]) -> None:
    """Answer programme lookups from a dict, standing in for the public API."""

    async def _program(program_id: str) -> dict[str, Any]:
        if program_id not in names:
            raise MediaNotFoundError(program_id)
        return {"id": program_id, "name": names[program_id], "image": f"https://img/{program_id}"}

    provider._program = _program  # type: ignore[method-assign]


async def test_root_browse_offers_the_two_playlog_folders_first() -> None:
    """The new folders sit at the top, before the programme listings."""
    provider = _provider(FakeMusicController([], [], {}))
    folders = await provider.browse(f"{INSTANCE}://")
    assert [folder.item_id for folder in folders] == [
        IN_PROGRESS_FOLDER,
        RECENTLY_PLAYED_FOLDER,
        "liked",
        "all",
        "latest",
    ]


async def test_in_progress_groups_episodes_per_programme_with_a_count() -> None:
    """One folder per programme, named after it and how much is unfinished."""
    music = FakeMusicController(
        in_progress=[
            _mapping("44:3", "Third"),
            _mapping("44:2", "Second"),
            _mapping("4872:9", "Other"),
        ],
        recent=[],
        episodes={},
    )
    provider = _provider(music)
    _stub_programmes(provider, {"44": "Top Pink Floyd", "4872": "Kieruj się"})

    folders = await provider.browse(f"{INSTANCE}://{IN_PROGRESS_FOLDER}")

    assert [(folder.item_id, folder.name) for folder in folders] == [
        (f"{IN_PROGRESS_FOLDER}/44", "Top Pink Floyd — 2 in progress"),
        (f"{IN_PROGRESS_FOLDER}/4872", "Kieruj się — 1 in progress"),
    ]
    assert folders[0].image is not None
    assert folders[0].image.path == "https://img/44"
    assert music.in_progress_calls == [{"limit": 0, "providers": [INSTANCE]}]


async def test_in_progress_limit_caps_the_programmes() -> None:
    """The configured size limits programmes, not the episodes counted inside them."""
    music = FakeMusicController(
        in_progress=[_mapping("44:1", "One"), _mapping("4872:1", "Two")],
        recent=[],
        episodes={},
    )
    provider = _provider(music, limit=1)
    _stub_programmes(provider, {"44": "Top Pink Floyd", "4872": "Kieruj się"})

    folders = await provider.browse(f"{INSTANCE}://{IN_PROGRESS_FOLDER}")

    assert [folder.name for folder in folders] == ["Top Pink Floyd — 1 in progress"]


async def test_a_programme_folder_lists_only_its_unfinished_episodes() -> None:
    """Opening a programme shows its playlog episodes, newest first, with their position."""
    music = FakeMusicController(
        in_progress=[
            _mapping("44:3", "Third"),
            _mapping("44:2", "Second"),
            _mapping("4872:9", "Other"),
        ],
        recent=[],
        episodes={
            "44:3": _episode("44:3", "Third", resume_ms=9000),
            "44:2": _episode("44:2", "Second", resume_ms=120000),
            "4872:9": _episode("4872:9", "Other"),
        },
    )
    provider = _provider(music)

    episodes = _episodes(await provider.browse(f"{INSTANCE}://{IN_PROGRESS_FOLDER}/44"))

    assert [episode.item_id for episode in episodes] == ["44:3", "44:2"]
    assert episodes[0].resume_position_ms == 9000
    assert episodes[0].podcast.name == "Programme 44"


async def test_recently_played_includes_finished_episodes() -> None:
    """The folder is the listening log, so a finished episode stays listed."""
    music = FakeMusicController(
        in_progress=[],
        recent=[_mapping("44:3", "Third"), _mapping("44:2", "Second")],
        episodes={
            "44:3": _episode("44:3", "Third", resume_ms=9000),
            "44:2": _episode("44:2", "Second", played=True),
        },
    )
    provider = _provider(music, limit=10)

    episodes = _episodes(await provider.browse(f"{INSTANCE}://{RECENTLY_PLAYED_FOLDER}"))

    assert [episode.item_id for episode in episodes] == ["44:3", "44:2"]
    assert episodes[1].fully_played is True
    assert music.recent_calls == [
        {
            "limit": 10,
            "media_types": [MediaType.PODCAST_EPISODE],
            "fully_played_only": False,
            "providers": [INSTANCE],
        }
    ]


async def test_recently_played_zero_means_everything() -> None:
    """The "show all" setting is passed through as no limit."""
    music = FakeMusicController(in_progress=[], recent=[], episodes={})
    provider = _provider(music, limit=0)

    await provider.browse(f"{INSTANCE}://{RECENTLY_PLAYED_FOLDER}")

    assert music.recent_calls[0]["limit"] == 0


async def test_an_episode_withdrawn_upstream_is_skipped() -> None:
    """A stale playlog row costs its own entry, not the whole folder."""
    music = FakeMusicController(
        in_progress=[],
        recent=[_mapping("44:3", "Third"), _mapping("44:2", "Gone")],
        episodes={"44:3": _episode("44:3", "Third")},
    )
    provider = _provider(music)

    episodes = _episodes(await provider.browse(f"{INSTANCE}://{RECENTLY_PLAYED_FOLDER}"))

    assert [episode.item_id for episode in episodes] == ["44:3"]


async def test_a_programme_that_vanished_is_skipped() -> None:
    """A programme deleted upstream drops out of the grouped listing."""
    music = FakeMusicController(
        in_progress=[_mapping("44:1", "One"), _mapping("4872:1", "Two")],
        recent=[],
        episodes={},
    )
    provider = _provider(music)
    _stub_programmes(provider, {"44": "Top Pink Floyd"})

    folders = await provider.browse(f"{INSTANCE}://{IN_PROGRESS_FOLDER}")

    assert [folder.item_id for folder in folders] == [f"{IN_PROGRESS_FOLDER}/44"]


def test_the_browse_limit_is_clamped_and_defaulted() -> None:
    """A junk or out-of-range stored value cannot break the folders."""
    music = FakeMusicController([], [], {})
    assert _provider(music, limit=9000)._browse_limit() == 500
    assert _provider(music, limit=-3)._browse_limit() == 0


def test_a_missing_limit_setting_uses_the_default() -> None:
    """A provider configured before the option existed still browses."""
    provider = _provider(FakeMusicController([], [], {}), limit=0)
    provider.config.values.clear()
    assert provider._browse_limit() == DEFAULT_BROWSE_LIMIT


def test_the_folder_setting_is_exposed_with_a_zero_to_all_range() -> None:
    """The option is a number from 0 (everything) to the browse cap."""
    provider = _provider(FakeMusicController([], [], {}))
    entries = asyncio.run(provider.get_config_entries())

    assert [entry.key for entry in entries] == [CONF_BROWSE_LIMIT]
    assert entries[0].default_value == DEFAULT_BROWSE_LIMIT
    assert entries[0].range == (0, 500)
    assert entries[0].translation_key == "browse_limit"
