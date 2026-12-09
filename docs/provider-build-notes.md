# Radio 357 provider for Music Assistant

A read-only Music Assistant provider that exposes the programmes a Radio 357
patron has **liked** as podcasts and streams their episodes on demand.

Status 2026-12-09: **released as 0.1.1 and installed from the community catalog**
into the local Music Assistant (`radio357`, `verified: true`), where library sync,
browse and playback are confirmed. The source is
`https://github.com/mikekacz/music-assistant-radio357`; the catalog lists 0.1.1
and picks up new releases on its 06:17 CET run. This document describes how the
provider was built; `docs/api-and-fragility.md` is the reference to keep beside
`api.py`.

## What it does

| MA concept | Radio 357 resource |
| :-- | :-- |
| `Podcast` | programme (`/content/v1/programs/{id}`) |
| `PodcastEpisode` | episode (`/content/v1/programs/{id}/podcasts`) |
| library | liked programmes (`/likes?resource=Program`) |
| stream | resolved lazily per play (`/content/podcast/{id}/url`) |
| like / unlike | `POST` / `DELETE` `/likes` (`LIBRARY_PODCASTS_EDIT`) |
| browse | root → In progress / Recently played / Liked programmes / All programmes / New episodes |

The browse root has five folders. **In progress** and **Recently played** come
from Music Assistant's own playlog, not from Radio 357: the station keeps listening
progress in the browser's `localStorage` and has no history endpoint (re-checked
2026-12-09). **In progress** groups the unfinished episodes by programme, one
folder per programme, labelled `Name — N in progress`, and opens into that
programme's unfinished episodes; **Recently played** is the flat listening log,
finished episodes included. Both show the configured number of entries
(*Folder size*, 25 by default, 0 for everything) and carry the user's resume
position, so a half-heard episode shows where it stopped. **Liked programmes**,
**All programmes** (the 472-programme collection endpoint) and **New episodes**
(the newest 250 episodes across all programmes) are unchanged; opening a
programme lists its episodes.

Nothing is stored: no audio, no resolved URLs, no playback history. Episode
listings are cached in memory by MA's cache for 15 minutes; programme metadata
for an hour; the liked-programme id list for 5 minutes. The playlog folders are
rebuilt on every browse, so a new position shows up immediately.

## Files

```text
radio357/
  __init__.py     provider class, setup(), conversions, token handling
  api.py          async aiohttp client (auth, likes, programmes, episodes, URL)
  helpers.py      pure functions: positions, titles, timestamps, HLS, tile parsing
  setup_flow.py   sign-in form; exchanges the password for a refresh token
  manifest.json   domain radio357, provides ["podcast"], stage experimental
  strings.json    labels for the setup form and error messages
  icon.svg        Radio 357's own sygnet (see Icon)
```

## Icon

`icon.svg` is the station's sygnet — the disc with three rings — copied unchanged
from its logo at
`https://radio357.pl/wp-content/uploads/2022/04/radio357-logo.svg` (uploaded
2022-04; the site header renders the same artwork inline). Only the `sygnet`
group is kept and the root `viewBox` is narrowed to it, so it stays square and
legible in MA's small provider tile; the "RADIO 357" wordmark is unreadable at
that size. The file is committed rather than hot-linked, so a site redesign
cannot break the icon; if it ever needs refreshing, take the sygnet group from
that URL again.

## Credentials

The password is used **once** during setup and never stored:

1. The form asks for the e-mail and password.
2. The flow posts `/auth/login` and receives an access token (30 h JWT) plus an
   opaque refresh token.
3. Only `email` and `refresh_token` go into `setup_data`. MA encrypts strings in
   `setup_data` with the server key and never returns them over the API.
4. At every start the provider refreshes the pair, uses the new access token and
   persists the rotated refresh token with `_update_setup_data(..., immediate=True)`.

If Radio 357 ever revokes the refresh token, MA marks the provider as requiring
authentication and the user signs in again; the password is not kept around to
retry silently.

Measured token facts (2026-12-06): access token 30 h, refresh rotates both
values, old refresh tokens stay usable, a second login does not revoke the
first, and there is no logout/revoke endpoint.

## Streaming

The gateway returns one of two backends per episode:

- `api.spreaker.com/.../download.mp3?key=...` → `StreamType.HTTP`,
  `ContentType.MP3`, MP3 128 kbps 44.1 kHz stereo.
- `https://radio357.s3.eu-central-1.amazonaws.com/stream/<uuid>.m3u8` →
  `StreamType.HLS`, `ContentType.AAC`, AAC 48 kHz stereo ~98 kbps. The playlist
  is public once resolved; no further auth headers are needed.

`get_stream_details` decides by URL and only runs when the episode is played.

## Episode positions

The API lists episodes newest first. Music Assistant wants `position` ordered
oldest → newest, so the provider computes `total - (page * page_size + index)`.
For 302 episodes that yields 302 for the newest and 1 for the oldest, across
pages.

## Installing in Music Assistant

The provider is published at `github.com/mikekacz/music-assistant-radio357` and
released (0.1.0, then 0.1.1), and the community catalog lists it as `radio357`.
The supported route is the Marketplace:

1. **Settings → Providers → Add → Radio 357** from the community catalog, or
   `POST /api {"command":"community_catalog/install","args":{"domain":"radio357"}}`.
   The catalog loads `strings.json` itself, so no `translations/en.json` merge is
   needed and recreating the container discards nothing.
2. Enter the account e-mail and password in the setup form. The password is used
   once; only the refresh token is stored, encrypted with the server key.
3. The library syncs the nine liked programmes; episodes load when a programme is
   opened. Browse paths are `radio357--<id>://in-progress`, `://in-progress/<programme>`,
   `://recently-played`, `://liked`, `://all` and `://latest`.

Upgrading is `community_catalog/update` with `{"domain":"radio357"}`, or a release
picked up by the catalog's 06:17 CET run.

### Historical: built-in test copy

Before the repository existed the provider was validated by copying it into the
server image and importing it, without registering an instance:

```sh
docker cp radio357 music-assistant-server:/app/venv/lib/python3.14/site-packages/music_assistant/providers/radio357
docker exec music-assistant-server python -c \
  'import music_assistant.providers.radio357 as p; print(sorted(f.value for f in p.SUPPORTED_FEATURES))'
docker exec music-assistant-server \
  rm -rf /app/venv/lib/python3.14/site-packages/music_assistant/providers/radio357
```

That route also needed the labels merged into the image's
`translations/en.json`, because built-in providers do not read `strings.json`.
Both the copy and the merge are discarded whenever the container is recreated,
which is why the catalog install replaced it. The merge helper lived only in the
research tree and is not part of this repository.

## Deployed instance (vault202, first 2026-12-06, catalog install 2026-12-08)

| Item | Value |
| :-- | :-- |
| MA instance | `radio357--A2GHjVcv` (provider name "Radio 357"); the id survived the catalog install because the installer reuses the enabled config entry by domain |
| Install type | **community catalog, `radio357` 0.1.1**, in `/docker/music-assistant-server/data/community_providers/radio357` |
| Strings | the package's own `strings.json`; no `translations/en.json` merge |
| Credentials | `setup_data.email` + `setup_data.refresh_token`, encrypted with the server key |
| Library | 9 liked programmes synced |
| Verified | 302 episodes for `Lista Piosenek 357`, positions 302→1; a patron episode played on "Office" at volume 0 with elapsed time advancing |
| Browse | provider root → 5 folders; "Liked" → 9 podcasts; "All" → 472; "New episodes" → 250; a programme → episodes; "In progress" and "Recently played" come from MA's playlog (3 episodes in progress on 2026-12-09) |

A catalog install lives in `/data/community_providers`, which is a volume, so
**recreating the container keeps it** — unlike the earlier built-in copy. Upgrade
with `community_catalog/update`; rollback is reinstalling a previous version from
the catalog, or deleting the provider in the UI, which removes the config entry
while leaving the folder in place.

Rollback for the old built-in copy: `docker exec music-assistant-server rm -rf
/app/venv/lib/python3.14/site-packages/music_assistant/providers/radio357`,
remove the `radio357--…` entry from `/docker/music-assistant-server/data/settings.json`
(backup `/tmp/opencode/settings.json.before-radio357`), restore
`/tmp/opencode/en.json.before-radio357`, restart.

## Known limits

- **No server-side playback history.** Radio 357 keeps history and resume points
  in browser `localStorage` (re-checked 2026-12-09: `/history`, `/playback`,
  `/listened` and friends still 404, and the player's `playback50` callback is
  analytics only), so **In progress** and **Recently played** show only what was
  played through Music Assistant. Listening on the website does not appear.
- **The playlog folders are per user and server-side state.** They call
  `music/in_progress_items` and `music/recently_played` (present since stable
  2.10.15); a server without them logs one warning and leaves both folders empty
  instead of failing the browse.
- **Patron tier needed for most of the archive.** Episodes the account may not
  open raise `MediaNotFoundError` with a clear message instead of failing the
  stream silently.
- **No search.** The public search is a Meilisearch index the site uses; the
  provider exposes the like list and the programme directory only.
  `ProviderFeature.SEARCH` is deliberately not advertised.
- **"All programmes" and "New episodes" depend on collection endpoints** that
  are not documented. If either changes shape, that folder logs a warning and
  comes back empty while the liked-programme library keeps working.
- **Episode listings are complete per programme.** Big programmes mean several
  250-item pages (1443 episodes = 6 pages), fetched lazily and cached.
- **Terms.** Personal, read-only, stream-on-demand, no redistribution — the
  shape the 2026-09-17 *regulamin* allows; commercial copying is explicitly
  prohibited.
