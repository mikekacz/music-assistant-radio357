"""
Radio 357 podcast provider for Music Assistant.

The provider exposes the programmes a patron has liked as Podcasts and streams
their episodes on demand through the same authenticated gateway the web player
uses. Nothing is downloaded, cached to disk or redistributed.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, TypeVar

from music_assistant_models.config_entries import ConfigEntry
from music_assistant_models.enums import (
    ConfigEntryType,
    ContentType,
    ImageType,
    MediaType,
    ProviderFeature,
    StreamType,
)
from music_assistant_models.errors import (
    LoginFailed,
    MediaNotFoundError,
    ProviderUnavailableError,
)
from music_assistant_models.media_items import (
    AudioFormat,
    BrowseFolder,
    ItemMapping,
    MediaItemImage,
    MediaItemMetadata,
    MediaItemType,
    Podcast,
    PodcastEpisode,
    ProviderMapping,
    UniqueList,
)
from music_assistant_models.streamdetails import StreamDetails

from music_assistant.controllers.cache import forget_cached, use_cache
from music_assistant.models.music_provider import MusicProvider

from .api import (
    PAGE_SIZE,
    Radio357AccessError,
    Radio357Api,
    Radio357AuthError,
    Radio357Error,
    token_is_fresh,
)
from .helpers import (
    IN_PROGRESS_FOLDER,
    RECENTLY_PLAYED_FOLDER,
    apply_browse_limit,
    episode_position,
    episode_title,
    group_episode_ids,
    in_progress_label,
    is_hls,
    page_count,
    parse_published,
)

if TYPE_CHECKING:
    from music_assistant_models.config_entries import ProviderConfig
    from music_assistant_models.provider import ProviderManifest

    from music_assistant.mass import MusicAssistant
    from music_assistant.models import ProviderInstanceType

T = TypeVar("T")

CONF_EMAIL = "email"
CONF_PASSWORD = "password"  # noqa: S105
CONF_REFRESH_TOKEN = "refresh_token"  # noqa: S105
CONF_BROWSE_LIMIT = "browse_limit"

# the In progress and Recently played folders show this many entries unless configured
DEFAULT_BROWSE_LIMIT = 25
MAX_BROWSE_LIMIT = 500

SUPPORTED_FEATURES = {
    ProviderFeature.BROWSE,
    ProviderFeature.LIBRARY_PODCASTS,
    ProviderFeature.LIBRARY_PODCASTS_EDIT,
}

# a token proven to work is kept for this long before a rotation is attempted
TOKEN_MARGIN_SECONDS = 300
LIKES_CACHE_SECONDS = 300
LATEST_CACHE_SECONDS = 300
PROGRAM_CACHE_SECONDS = 3600
ALL_PROGRAMS_CACHE_SECONDS = 21600
PAGE_CACHE_SECONDS = 900


async def setup(
    mass: MusicAssistant, manifest: ProviderManifest, config: ProviderConfig
) -> ProviderInstanceType:
    """Create the provider instance (the setup flow has already collected the token)."""
    return Radio357(mass, manifest, config, SUPPORTED_FEATURES)


def is_active_patron(profile: dict[str, Any]) -> bool:
    """Return whether the account profile says the subscription is currently active."""
    if not profile.get("patronIdHash"):
        return False
    raw_end = profile.get("subscriptionEndDate")
    if not isinstance(raw_end, str):
        return False
    try:
        end = datetime.fromisoformat(raw_end)
    except ValueError:
        return False
    return end > datetime.now(UTC)


class Radio357(MusicProvider):
    """Music Assistant provider for a Radio 357 account's podcast library."""

    # set once the missing playlog commands have been reported, so browsing stays quiet
    _playlog_warned = False

    async def handle_async_init(self) -> None:
        """Load the stored refresh token and prove the account still works."""
        self._api = Radio357Api(self.mass, self.logger)
        self._access_token = ""
        self._refresh_token = str(self.get_setup_value(CONF_REFRESH_TOKEN) or "")
        self._refresh_lock = asyncio.Lock()
        self._is_patron = False
        if not self._refresh_token:
            raise LoginFailed("Radio 357 needs a refresh token. Run the setup again to sign in.")
        await self._refresh_access(force=True)
        profile = await self._call(self._api.account)
        self._is_patron = is_active_patron(profile)
        self.logger.info("Radio 357 account ready (patron: %s)", "yes" if self._is_patron else "no")

    async def get_config_entries(self) -> tuple[ConfigEntry, ...]:
        """Return the one runtime option: how many entries the playlog folders show."""
        return (
            ConfigEntry(
                key=CONF_BROWSE_LIMIT,
                type=ConfigEntryType.INTEGER,
                default_value=DEFAULT_BROWSE_LIMIT,
                range=(0, MAX_BROWSE_LIMIT),
                translation_key="browse_limit",
            ),
        )

    def _browse_limit(self) -> int:
        """Return the configured folder size, 0 for everything, within the allowed range."""
        raw = self.config.get_value(CONF_BROWSE_LIMIT, DEFAULT_BROWSE_LIMIT)
        if not isinstance(raw, (int, float)) or isinstance(raw, bool):
            return DEFAULT_BROWSE_LIMIT
        return max(0, min(int(raw), MAX_BROWSE_LIMIT))

    # ------------------------------------------------------------------ #
    # browse
    # ------------------------------------------------------------------ #

    async def browse(self, path: str) -> Sequence[MediaItemType | ItemMapping | BrowseFolder]:
        """Browse the playlog folders, liked programmes, all programmes and new episodes."""
        item_path = path.split("://", 1)[1] if "://" in path else path
        if not item_path:
            return [
                BrowseFolder(
                    item_id=IN_PROGRESS_FOLDER,
                    provider=self.instance_id,
                    name="In progress",
                ),
                BrowseFolder(
                    item_id=RECENTLY_PLAYED_FOLDER,
                    provider=self.instance_id,
                    name="Recently played",
                ),
                BrowseFolder(
                    item_id="liked",
                    provider=self.instance_id,
                    name="Liked programmes",
                ),
                BrowseFolder(
                    item_id="all",
                    provider=self.instance_id,
                    name="All programmes",
                ),
                BrowseFolder(
                    item_id="latest",
                    provider=self.instance_id,
                    name="New episodes",
                ),
            ]
        return await self._browse_folder(item_path)

    async def _browse_folder(self, item_path: str) -> Sequence[MediaItemType | BrowseFolder]:
        """Return the contents of one folder below the provider root."""
        if item_path.startswith(f"{IN_PROGRESS_FOLDER}/"):
            return await self._in_progress_episodes(item_path.rsplit("/", 1)[-1])
        folders: dict[str, Callable[[], Awaitable[list[Any]]]] = {
            IN_PROGRESS_FOLDER: self._in_progress_programmes,
            RECENTLY_PLAYED_FOLDER: self._recently_played,
            "liked": self._liked_programmes,
            "all": self._all_programmes,
            "latest": self._latest_episodes,
        }
        if handler := folders.get(item_path):
            return await handler()
        return [
            episode async for episode in self.get_podcast_episodes(item_path.rsplit("/", 1)[-1])
        ]

    async def _liked_programmes(self) -> list[Podcast]:
        """Return the programmes the account has liked."""
        return [podcast async for podcast in self.get_library_podcasts()]

    async def _all_programmes(self) -> list[Podcast]:
        """Return the full programme directory."""
        try:
            programs = await self._all_programs()
        except ProviderUnavailableError as err:
            self.logger.warning("Could not list all programmes: %s", err)
            return []
        return [self._to_podcast(program) for program in programs]

    # ------------------------------------------------------------------ #
    # the playlog folders
    # ------------------------------------------------------------------ #

    def _playlog_supported(self) -> bool:
        """Return whether this Music Assistant version offers the playlog commands."""
        missing = not (
            hasattr(self.mass.music, "in_progress_items")
            and hasattr(self.mass.music, "recently_played")
            and hasattr(self.mass.music.podcasts, "episode")
        )
        if missing and not self._playlog_warned:
            self._playlog_warned = True
            self.logger.warning(
                "This Music Assistant version cannot read the playlog; "
                "the In progress and Recently played folders stay empty"
            )
        return not missing

    async def _in_progress_programmes(self) -> list[BrowseFolder]:
        """Return one folder per programme with unfinished episodes, newest listening first."""
        if not self._playlog_supported():
            return []
        mappings = await self.mass.music.in_progress_items(limit=0, providers=[self.instance_id])
        grouped = group_episode_ids([mapping.item_id for mapping in mappings])
        folders: list[BrowseFolder] = []
        for program_id, episode_ids in apply_browse_limit(grouped, self._browse_limit()):
            try:
                program = await self._program(program_id)
            except (Radio357Error, MediaNotFoundError) as err:
                self.logger.debug("Skipping in-progress programme %s: %s", program_id, err)
                continue
            image = program.get("image")
            folders.append(
                BrowseFolder(
                    item_id=f"{IN_PROGRESS_FOLDER}/{program_id}",
                    provider=self.instance_id,
                    name=in_progress_label(
                        str(program.get("name") or "Untitled programme"), len(episode_ids)
                    ),
                    image=(
                        MediaItemImage(
                            type=ImageType.THUMB,
                            path=image,
                            provider=self.instance_id,
                            remotely_accessible=True,
                        )
                        if isinstance(image, str) and image
                        else None
                    ),
                )
            )
        return folders

    async def _in_progress_episodes(self, program_id: str) -> list[PodcastEpisode]:
        """Return one programme's unfinished episodes, newest first."""
        if not self._playlog_supported():
            return []
        mappings = await self.mass.music.in_progress_items(limit=0, providers=[self.instance_id])
        item_ids = [
            mapping.item_id for mapping in mappings if mapping.item_id.startswith(f"{program_id}:")
        ]
        return await self._episodes_from_playlog(item_ids)

    async def _recently_played(self) -> list[PodcastEpisode]:
        """Return the episodes the user played last, finished ones included, newest first."""
        if not self._playlog_supported():
            return []
        mappings = await self.mass.music.recently_played(
            limit=self._browse_limit(),
            media_types=[MediaType.PODCAST_EPISODE],
            fully_played_only=False,
            providers=[self.instance_id],
        )
        return await self._episodes_from_playlog([mapping.item_id for mapping in mappings])

    async def _episodes_from_playlog(self, item_ids: Sequence[str]) -> list[PodcastEpisode]:
        """
        Turn playlog entries into episodes carrying the user's resume position.

        The controller fills in the resume position and duration, so a half-heard episode
        shows where it stopped. An episode withdrawn upstream is skipped, not fatal.

        :param item_ids: Episode ids from the playlog, in the order to return them.
        """
        semaphore = asyncio.Semaphore(5)

        async def _episode(item_id: str) -> PodcastEpisode | None:
            async with semaphore:
                try:
                    return await self.mass.music.podcasts.episode(item_id, self.instance_id)
                except (MediaNotFoundError, ProviderUnavailableError) as err:  # fmt: skip
                    self.logger.debug("Skipping playlog episode %s: %s", item_id, err)
                    return None

        resolved = await asyncio.gather(*(_episode(item_id) for item_id in item_ids))
        return [episode for episode in resolved if episode is not None]

    # ------------------------------------------------------------------ #
    # library
    # ------------------------------------------------------------------ #

    async def get_library_podcasts(self) -> AsyncGenerator[Podcast]:
        """Yield the programmes the account has liked."""
        for program_id in await self._liked_ids():
            try:
                program = await self._program(program_id)
            except (Radio357Error, MediaNotFoundError) as err:
                self.logger.warning("Skipping liked programme %s: %s", program_id, err)
                continue
            yield self._to_podcast(program)

    async def library_add(self, item: MediaItemType) -> bool:
        """Like the programme in the Radio 357 account."""
        if not isinstance(item, Podcast):
            return await super().library_add(item)
        await self._call(lambda token: self._api.like_program(item.item_id, token))
        await forget_cached(self._liked_ids)
        return True

    async def library_remove(self, prov_item_id: str, media_type: MediaType) -> bool:
        """Remove the programme from the account's favourites."""
        if media_type != MediaType.PODCAST:
            return await super().library_remove(prov_item_id, media_type)
        await self._call(lambda token: self._api.unlike_program(prov_item_id, token))
        await forget_cached(self._liked_ids)
        return True

    # ------------------------------------------------------------------ #
    # items
    # ------------------------------------------------------------------ #

    async def get_podcast(self, prov_podcast_id: str) -> Podcast:
        """Return one programme."""
        return self._to_podcast(await self._program(prov_podcast_id))

    async def get_podcast_episodes(self, prov_podcast_id: str) -> AsyncGenerator[PodcastEpisode]:
        """Yield a programme's episodes, oldest first."""
        page = 0
        total = 0
        page_size = PAGE_SIZE
        while True:
            data = await self._episode_page(prov_podcast_id, page)
            embedded = data.get("_embedded")
            items = embedded.get("podcasts") if isinstance(embedded, dict) else None
            items = items if isinstance(items, list) else []
            if page == 0:
                raw_total = data.get("total")
                total = int(raw_total) if isinstance(raw_total, (int, float)) else len(items)
                raw_size = data.get("page_size")
                page_size = int(raw_size) if isinstance(raw_size, (int, float)) else PAGE_SIZE
            for index, item in enumerate(items):
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                yield self._to_episode(
                    prov_podcast_id,
                    item,
                    episode_position(total, page, index, page_size),
                )
            page += 1
            if not items or page >= page_count(total, page_size):
                return

    async def get_podcast_episode(self, prov_episode_id: str) -> PodcastEpisode:
        """Return one episode."""
        program_id, episode_id = split_episode_id(prov_episode_id)
        item = await self._episode(episode_id)
        return self._to_episode(program_id, item, position=0)

    async def get_stream_details(self, item_id: str, media_type: MediaType) -> StreamDetails:
        """Resolve the episode's playable URL at the moment it is played."""
        _, episode_id = split_episode_id(item_id)
        try:
            url = await self._call(lambda token: self._api.resolve_stream(episode_id, token))
        except Radio357AccessError as err:
            raise MediaNotFoundError(
                f"Episode {episode_id} is part of the patron catalogue and this "
                f"account may not open it: {err}"
            ) from err
        except Radio357Error as err:
            raise ProviderUnavailableError(str(err)) from err

        item = await self._episode(episode_id)
        raw_duration = item.get("duration")
        duration = float(raw_duration) if isinstance(raw_duration, (int, float)) else 0.0
        hls = is_hls(url)
        return StreamDetails(
            provider=self.instance_id,
            item_id=item_id,
            audio_format=AudioFormat(
                content_type=ContentType.AAC if hls else ContentType.MP3,
                channels=2,
            ),
            media_type=MediaType.PODCAST_EPISODE,
            stream_type=StreamType.HLS if hls else StreamType.HTTP,
            path=url,
            duration=duration or None,
            can_seek=True,
            allow_seek=True,
        )

    # ------------------------------------------------------------------ #
    # cached lookups
    # ------------------------------------------------------------------ #

    @use_cache(LIKES_CACHE_SECONDS)
    async def _liked_ids(self) -> list[str]:
        """Return the liked programme ids, cached briefly."""
        return await self._call(self._api.liked_program_ids)

    @use_cache(PROGRAM_CACHE_SECONDS)
    async def _program(self, program_id: str) -> dict[str, Any]:
        """Return one programme's metadata."""
        try:
            return await self._api.program(program_id)
        except Radio357Error as err:
            raise MediaNotFoundError(f"Programme {program_id} not found: {err}") from err

    @use_cache(ALL_PROGRAMS_CACHE_SECONDS)
    async def _all_programs(self) -> list[dict[str, Any]]:
        """Return the full programme directory from the public collection endpoint."""
        try:
            return await self._api.programs()
        except Radio357Error as err:
            raise ProviderUnavailableError(
                f"Could not list the programme directory: {err}"
            ) from err

    async def _latest_episodes(self) -> list[PodcastEpisode]:
        """Return the newest episodes across all programmes, in listing order."""
        try:
            data = await self._latest_page(0)
        except ProviderUnavailableError as err:
            self.logger.warning("Could not list new episodes: %s", err)
            return []
        embedded = data.get("_embedded")
        items = embedded.get("podcasts") if isinstance(embedded, dict) else None
        episodes: list[PodcastEpisode] = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            programs = item.get("programs")
            if not isinstance(programs, list) or not programs:
                continue
            program_id = str((programs[0] or {}).get("id") or "")
            if not program_id:
                continue
            episodes.append(self._to_episode(program_id, item, position=0))
        return episodes

    @use_cache(LATEST_CACHE_SECONDS)
    async def _latest_page(self, page: int) -> dict[str, Any]:
        """Return one page of the newest episodes across all programmes."""
        try:
            return await self._api.latest_episodes(page)
        except Radio357Error as err:
            raise ProviderUnavailableError(f"Could not load the newest episodes: {err}") from err

    @use_cache(PAGE_CACHE_SECONDS)
    async def _episode_page(self, program_id: str, page: int) -> dict[str, Any]:
        """Return one page of a programme's episodes."""
        try:
            return await self._api.program_episodes(program_id, page)
        except Radio357Error as err:
            raise ProviderUnavailableError(
                f"Could not load episodes of {program_id}: {err}"
            ) from err

    @use_cache(PAGE_CACHE_SECONDS)
    async def _episode(self, episode_id: str) -> dict[str, Any]:
        """Return one episode's metadata."""
        try:
            return await self._api.episode(episode_id)
        except Radio357Error as err:
            raise MediaNotFoundError(f"Episode {episode_id} not found: {err}") from err

    # ------------------------------------------------------------------ #
    # authentication
    # ------------------------------------------------------------------ #

    async def _refresh_access(self, *, force: bool = False) -> None:
        """Rotate the token pair, keeping the newest refresh token on disk."""
        if (
            not force
            and self._access_token
            and token_is_fresh(self._access_token, TOKEN_MARGIN_SECONDS)
        ):
            return
        async with self._refresh_lock:
            if (
                not force
                and self._access_token
                and token_is_fresh(self._access_token, TOKEN_MARGIN_SECONDS)
            ):
                return
            try:
                access, refresh = await self._api.refresh(self._refresh_token)
            except Radio357AuthError as err:
                raise LoginFailed(
                    "Radio 357 rejected the stored refresh token. Run the setup again to sign in."
                ) from err
            self._access_token = access
            if refresh and refresh != self._refresh_token:
                self._refresh_token = refresh
                self._update_setup_data(CONF_REFRESH_TOKEN, refresh)

    async def _call(self, func: Callable[[str], Awaitable[T]]) -> T:
        """Run a token-bound call, refreshing once when the token is rejected."""
        await self._refresh_access()
        try:
            return await func(self._access_token)
        except Radio357AuthError as err:
            if err.status != 401:
                raise LoginFailed(
                    "Radio 357 rejected the stored session. Run the setup again to sign in."
                ) from err
            await self._refresh_access(force=True)
            try:
                return await func(self._access_token)
            except Radio357AuthError as retry_err:
                raise LoginFailed(
                    "Radio 357 rejected the stored session after a refresh. Run "
                    "the setup again to sign in."
                ) from retry_err
        except Radio357AccessError:
            raise
        except Radio357Error as err:
            raise ProviderUnavailableError(str(err)) from err

    # ------------------------------------------------------------------ #
    # conversions
    # ------------------------------------------------------------------ #

    def _to_podcast(self, program: dict[str, Any]) -> Podcast:
        """Convert a programme response into a Podcast."""
        program_id = str(program.get("id") or "")
        if not program_id:
            raise MediaNotFoundError("Programme answered without an id")
        image = program.get("image")
        metadata = MediaItemMetadata(
            description=str(program.get("description") or "").strip() or None,
        )
        if isinstance(image, str) and image:
            metadata.images = UniqueList(
                [
                    MediaItemImage(
                        type=ImageType.THUMB,
                        path=image,
                        provider=self.instance_id,
                        remotely_accessible=True,
                    )
                ]
            )
        return Podcast(
            item_id=program_id,
            provider=self.instance_id,
            name=str(program.get("name") or "Untitled programme"),
            publisher="Radio 357",
            provider_mappings={
                ProviderMapping(
                    item_id=program_id,
                    provider_domain=self.domain,
                    provider_instance=self.instance_id,
                )
            },
            metadata=metadata,
        )

    def _to_episode(self, program_id: str, item: dict[str, Any], position: int) -> PodcastEpisode:
        """Convert an episode listing item into a PodcastEpisode."""
        episode_id = str(item.get("id") or "")
        if not episode_id:
            raise MediaNotFoundError("Episode answered without an id")
        item_id = f"{program_id}:{episode_id}"
        metadata = MediaItemMetadata(
            description=str(item.get("description") or "").strip() or None,
            release_date=parse_published(item.get("publishedAt")),
        )
        image = item.get("image")
        if isinstance(image, str) and image:
            metadata.images = UniqueList(
                [
                    MediaItemImage(
                        type=ImageType.THUMB,
                        path=image,
                        provider=self.instance_id,
                        remotely_accessible=True,
                    )
                ]
            )
        raw_duration = item.get("duration")
        return PodcastEpisode(
            item_id=item_id,
            provider=self.instance_id,
            name=episode_title(item),
            duration=float(raw_duration) if isinstance(raw_duration, (int, float)) else 0.0,
            position=position,
            podcast=ItemMapping(
                media_type=MediaType.PODCAST,
                item_id=program_id,
                provider=self.instance_id,
                name=str(item.get("title") or ""),
            ),
            provider_mappings={
                ProviderMapping(
                    item_id=item_id,
                    provider_domain=self.domain,
                    provider_instance=self.instance_id,
                )
            },
            metadata=metadata,
        )


def split_episode_id(prov_episode_id: str) -> tuple[str, str]:
    """
    Split `<program_id>:<episode_id>` into its parts.

    :param prov_episode_id: The provider item id used for episodes.
    """
    program_id, separator, episode_id = prov_episode_id.partition(":")
    if not separator or not program_id or not episode_id:
        raise MediaNotFoundError(
            f"{prov_episode_id} is not a Radio 357 episode id (expected program:episode)"
        )
    return program_id, episode_id
