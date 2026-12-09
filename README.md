# Radio 357 — a Music Assistant provider

Streams the **patron podcast archive** of a [Radio 357](https://radio357.pl) account in
Music Assistant: the programmes you have **liked** become your podcast library, and their
episodes play on demand through the same authenticated gateway the web player uses.

The provider is read-only and stores nothing: no audio, no resolved URLs, no playback
history. It never downloads an episode, and it never touches the library on Radio 357
except when *you* like or unlike a programme from Music Assistant.

> [!IMPORTANT]
> **Unofficial API — use at your own risk.** Radio 357 publishes no API, no RSS feed and no
> developer terms for this. Every endpoint this provider uses was inferred from the site's
> own JavaScript and from live requests with a normal account (see
> [docs/api-and-fragility.md](docs/api-and-fragility.md)). Radio 357 can change or close
> any of it without notice. Personal, non-redistributing listening is the shape the terms
> describe; do not use it to republish or resell content.

> [!NOTE]
> **A patron account is required for most of the archive.** The provider works with any
> account, but the bulk of the back catalogue is `patron`-gated; a logged-in non-patron
> only opens the `user` and public tiers. Music Assistant shows a clear "not available to
> this account" error instead of a broken stream.

## Requirements

| Requirement | Why |
| :-- | :-- |
| **Music Assistant 2.11 or newer** | podcasts-only providers and the `playlist` fields this one relies on are present there |
| **A Radio 357 account** (patron for the full archive) | the provider signs in as you; there is no anonymous mode |
| **Outbound HTTPS to `radio357.pl`, `static.radio357.pl`, `auth.r357.eu` and `gateway.r357.eu`** | metadata, login, and per-episode stream resolution |
| **No extra Python packages** | the provider uses `aiohttp` from the server and the standard library only |

## Install

### Community catalog

Not listed yet. Once it is, install **Radio 357** from Settings → Providers in Music
Assistant; the server handles updates.

### Manual (current state)

Until the catalog lists it, the provider has to be placed in the server image. The
[`docker/Dockerfile`](docker/Dockerfile) does that; build it with your Music Assistant
version as the base:

```sh
docker build --build-arg BASE=ghcr.io/music-assistant/server:nightly -t ma-radio357 .
```

For a quick local test without building, copy the folder into a running server and merge
the strings, because a hand-copied provider is loaded as *built-in* and the server reads
`strings.json` only for catalog providers:

```sh
docker cp radio357 music-assistant-server:/app/venv/lib/python3.14/site-packages/music_assistant/providers/radio357
docker cp docker/merge_strings.py music-assistant-server:/tmp/merge_strings.py
docker exec music-assistant-server python3 /tmp/merge_strings.py \
  /app/venv/lib/python3.14/site-packages/music_assistant/providers/radio357 \
  /app/venv/lib/python3.14/site-packages/music_assistant/translations/en.json radio357
docker restart music-assistant-server
```

Then **Settings → Providers → Add → Radio 357** and sign in. Recreating the container
discards a hand-copied provider; use the image for anything long-lived.

For development, `scripts/run.sh` starts a server in dev mode with this repository as its
provider folder.

## Setup

The setup form asks for the account's **e-mail address and password** once. The provider
exchanges them for tokens, keeps only the **refresh token** (encrypted by Music Assistant
with the server key, never returned by the API) and discards the password.

The one runtime option is **Folder size** (25 by default, 0 for everything): how many
programmes *In progress* lists and how many episodes *Recently played* shows.

If Radio 357 revokes the refresh token, Music Assistant marks the provider as needing
authentication and the form asks for the password again. Nothing else is stored on disk.

## What you get

| Place in Music Assistant | Content |
| :-- | :-- |
| **Podcasts** library | every programme the account has **liked** |
| Provider browse → **In progress** | one folder per programme you have not finished, named `Name — N in progress`, opening into those episodes |
| Provider browse → **Recently played** | what you played last, finished episodes included |
| Provider browse → **Liked programmes** | the same list, for browsing |
| Provider browse → **All programmes** | the full directory (472 programmes), each with its episodes |
| Provider browse → **New episodes** | the newest 250 episodes across all programmes |
| Like / unlike | writes back to the Radio 357 account's favourites |

*In progress* and *Recently played* are built from **Music Assistant's own playlog**:
Radio 357 keeps listening progress in the browser and has no history endpoint, so only
what you played through Music Assistant appears there. Both folders carry your resume
position, so an episode you stopped halfway shows where it stopped.

Episodes are ordered oldest to newest inside a programme, so a show plays in the order
Music Assistant expects. Episode metadata (title, description, cover, release date,
duration) comes from the public catalogue; the stream URL is resolved only when the
episode is played.

## How it works

```text
login          POST auth.r357.eu/api/auth/login    e-mail + password → tokens
library        GET  gateway.r357.eu/api/likes?resource=Program
programmes     GET  static.radio357.pl/api/content/v1/programs/
episodes       GET  static.radio357.pl/api/content/v1/programs/{id}/podcasts
new episodes   GET  static.radio357.pl/api/content/v1/podcasts/
stream         GET  gateway.r357.eu/api/content/podcast/{id}/url
```

The gateway answers with one of two media backends per episode: a **Spreaker MP3**
(128 kbps, 44.1 kHz stereo, `StreamType.HTTP`) or an **S3 HLS playlist** (AAC, 48 kHz,
`StreamType.HLS`). Both are resolved lazily; nothing is cached on disk.

The access token lives 30 hours. The provider refreshes it under a lock, rotates the
refresh token and persists the new one immediately, so a restart never needs the password.

## Troubleshooting

| Symptom | Likely cause |
| :-- | :-- |
| Setup says the e-mail or password was rejected | wrong credentials, or Radio 357 changed the login contract |
| The provider shows "sign in again" | the refresh token was revoked; enter the password again |
| A programme has no episodes | the programme is feed-only or the API changed its listing shape; check the log |
| "New episodes" is empty | the catalogue request failed; see the server log for `radio357` |
| "In progress" is empty | nothing was started in Music Assistant yet; progress made on the website is not visible, and a started episode of an unliked programme drops off after a week |
| An episode says it is not available to this account | the episode is patron-gated and the account's subscription is not active |
| The browse folder disappears after a container update | a hand-copied provider was lost; rebuild from the image or the catalog |

The provider logs with the `music_assistant.radio357` prefix. See
[docs/api-and-fragility.md](docs/api-and-fragility.md) for what to check when Radio 357
changes something.

## Privacy

- The password is used once at setup and never stored.
- The refresh token and e-mail live in Music Assistant's encrypted `setup_data`, which is
  never sent to clients and never leaves your server.
- No listening data is collected or sent anywhere by this provider. *In progress* and
  *Recently played* read the playlog Music Assistant already keeps on your server.
- Requests go to Radio 357 and to the media CDNs it names (Spreaker, Amazon S3) — the same
  hosts the web player uses.

## Development

```sh
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run codespell
```

The provider is a single Python package; `tests/` covers the conversion rules offline.

## Licence

Apache-2.0. Radio 357, its programmes and their audio are the property of Radio 357
p.s.a.; this project only talks to their public and account APIs on your behalf.
