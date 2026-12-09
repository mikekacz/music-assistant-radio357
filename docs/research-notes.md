# Notes — Radio357 account and content API (2026-12-06)

The first pass came from public pages and the site's own JavaScript; the live
phase then logged in with the account's own credentials and measured the rest.
Treat this as a snapshot, not a contract: the site can change without notice, and
the client should fail honestly when it does. No secret is repeated in this file.

> **Live verification, 2026-12-06.** The account is an **active patron**
> (provider `atp`, subscription ends 2027-05-07). The gating matrix, audio specs,
> favourites, programme/episode listings, token lifetimes and the provider
> mapping below are measured, not inferred. See "Live verification" and
> "Subscriber library and a Music Assistant provider".

## Provenance: this is an undocumented internal API

Radio 357 publishes **no** API documentation, no OpenAPI schema, no RSS and no
developer portal. Everything the client and the provider rely on was inferred
from three sources:

1. the account portal's Nuxt bundle (`konto.radio357.pl`),
2. the public site's own scripts (`r357api.js`, `r357player.js`),
3. live requests made with this account (2026-12-06).

That means **nothing here is a contract**. Treat every item as an observation
with a shelf life; the sections below say what would break and what the code
does when it does. Re-check with `r357.py probe` after a site redesign.

| # | Relied-upon behaviour | Evidence | Confidence | Failure mode today |
| --: | :-- | :-- | :-- | :-- |
| 1 | `POST auth.r357.eu/api/auth/login {email,password}` → `{accessToken, refreshToken}` | bundle + live | high | `LoginFailed` in setup |
| 2 | Access JWT lives **30 h**; claims `exp`/`sub`; refresh token opaque 88 chars | measured | high | refresh on 401; `LoginFailed` |
| 3 | `POST /auth/refresh` rotates both; old refresh tokens keep working; no logout/revoke endpoint | measured (`/auth/logout` etc. → 404) | high | `LoginFailed`, re-setup |
| 4 | `/account` has **no state field**; patron = `patronIdHash` + future `subscriptionEndDate` | live | high | logged warning only |
| 5 | Gating: anonymous `401 code 1301`, patron `403 code 2301`, token unlocks both `user` and `patron` | measured | high | `MediaNotFoundError` with the reason |
| 6 | `GET /likes?resource=Program` → **bare array of id strings** | live | medium-high | tolerant of `{id}` objects; wrong shape → provider unavailable |
| 7 | Programme detail `GET static…/content/v1/programs/{id-or-slug}` | live | high | `MediaNotFoundError` |
| 8 | Programme collection `GET /content/v1/programs/?page=0` (**trailing slash required**), 500/page, `_embedded.programs`; all 472 in one page | live (HA integration + trailing slash probe) | high | "All programmes" browse logs a warning and returns empty; the library is unaffected |
| 9 | Episode listing `GET /content/v1/programs/{id}/podcasts?page=0` (0-based), 250/page, `_embedded.podcasts`, newest first | live | high | provider unavailable or a short listing |
| 9b | Newest episodes across all programmes: `GET /content/v1/podcasts/?page=0` (the catalogue itself), newest first, 250/page | live | high | "New episodes" browse logs a warning and returns empty |
| 10 | The slug variant `/content/v1/playlists/programs-{slug}` has the same envelope but oldest first | live | high | unused by the provider |
| 11 | Episode item: `title` = programme name, `subTitle` = episode title, `duration` seconds, `publishedAt` ms | live | high | wrong labels only, not a hard failure |
| 12 | `/podcasts/{id}` is public and adds `playlist`; `sample` is null in every episode checked | live | high | detail lookup fails → episode not found |
| 13 | `GET gateway/content/podcast/{id}/url` → `{url}`; **two backends**: Spreaker MP3 (128 kbps) or S3 HLS (AAC ~98 kbps) | measured across tiers | high | HTTP errors map to unavailable/not-entitled |
| 14 | HLS master points at `<uuid>test.m3u8`; the resolved URL needs no auth | live | high | HLS path fails → `AudioError` from MA |
| 15 | No playback-history endpoints (`/history`, `/playback`, `/listened`, `/subscriptions`, `/follows` → 404); resume lives in browser `localStorage` | live | high | MA keeps its own progress |
| 16 | No RSS/private feed exists | catalogue shape, programme pages, bundle | high | none: provider resolves per play |
| 17 | `?s=patron` is publicly playable and same 128 kbps | measured | high | not used for gating |
| 18 | `robots.txt` allows everything | fetched | high | — |

### Details that are easy to get wrong again

- **Page numbering is 0-based everywhere, but the collection endpoint needs a
  trailing slash.** `/content/v1/programs?page=0` answers `404`, while
  `/content/v1/programs/?page=0` returns the programmes. Episode listings and the
  catalogue accept `page=0`; asking for `page=1` shifts by one page. The provider
  always starts at 0.
- **Two episode listings return the same envelope** (`count`, `page`,
  `page_size`, `total`, `_embedded.podcasts`) but different orders:
  `/programs/{id}/podcasts` is newest-first, `/playlists/programs-{slug}` is
  oldest-first. The provider uses the id-based one and computes positions.
- **Field meanings are overloaded.** In an episode item, `title` is the
  programme name and `subTitle` is the episode title; `duration` is seconds and
  `publishedAt` is milliseconds.
- **`/likes` is ids only.** Names come from `/programs/{id}`; the site's
  favourites page renders that client-side and is empty for anonymous users.
- **The programme collection exists after all.** `programs/?page=0` works; the
  earlier 404 came from omitting the trailing slash. The endpoint was confirmed
  against the community HA integration `adorobis/ha-radio357`, whose media source
  also defines the useful folders: favourites, newest episodes, programmes A–Z.
- **The gateway chooses the backend per episode**, not per programme and not by
  date. Newer material tends to be Spreaker, older material S3 HLS; both were
  seen for the same programme family.
- **`/account` never returns `state`.** Any future "is this a patron" check must
  keep deriving it from `patronIdHash` + `subscriptionEndDate`.
- **Error codes are transport-independent.** `code 1301` / `2301` arrive inside
  a JSON body, sometimes with HTTP 401/403 and sometimes with 200 on the
  static host. Read the body, not just the status.

### Re-verification in five minutes

```sh
python3 scripts/r357.py probe        # endpoint status table
python3 scripts/r357.py likes        # 9 programmes expected
python3 scripts/r357.py catalog --pages 1 --limit 5
python3 scripts/r357.py url 636354   # patron tier resolves
```

If `probe` or `likes` starts answering `404`, the API moved; if it answers
`401` with a fresh token, the token contract changed; if `url` answers `403`
for an episode that used to work, the entitlement scheme changed. In all three
cases stop and re-read the site bundle before patching the client.

## Non-patron account behaviour (measured 2026-12-07)

Tested the provider against a **plain `user`** account (`mikekacz@gmail.com`,
no `patronIdHash`, no `subscriptionEndDate`). Findings:

- **`/likes?resource=Program` returns `403` with an empty body for non-patrons** —
  the favourites feature itself is patron-gated, not just the episodes. A
  non-patron therefore has **no like-list** (the site's `/podcasty/ulubione`
  shows "Jeszcze nic tu nie ma." for the same reason).
- **Gating on episodes** for the `user` account: `anonymous` and `user` tiers
  resolve to playable URLs; `patron` tier returns `403 code 2301 "The podcast is
  for patrons"`. The provider surfaces this correctly at stream time:
  `Episode … is part of the patron catalogue and this account may not open it`.
- **Bug found (to fix in 0.1.1):** the library sync **fails for non-patrons**.
  `_error_from_body` maps the empty-body `403` to `Radio357AccessError("empty
  response")`, which propagates through `get_library_podcasts` and aborts the
  sync task (`Background task Sync Radio 357 podcasts failed: empty response`),
  so the previous account's podcasts stay in the library. Correct behaviour: a
  `403` on `/likes` means "no favourites", which should yield an **empty
  library** (and clear stale items), not crash the sync. `get_stream_details`
  is already correct; only the library path is wrong.
- The patron account's actual like-list is **10** programmes (earlier "9" was a
  stale count): adds **Top Pink Floyd**, which the notes were missing.

## Other public integrations (GitHub survey, 2026-12-07)

A scan of GitHub/npm/PyPI for other Radio 357 code found ~16 repos, almost all
stream players or playlist scrapers. The ones with real API knowledge:

- **`macmarrum/radio357`** (Python/aiohttp patron player-recorder, active) is the
  most complete *auth-flow* reference: `POST auth.r357.eu/api/auth/login`,
  `POST /auth/refresh`, `GET /account`, the same four cookie names, and a
  **second auth surface** — `GET https://checkout.radio357.pl/user/init/` sets a
  cookie `r357_pid` (session id, refreshed when > 24 h old). Its patron stream
  path differs from ours: it follows `?s=www` to a **RedCDN mount**
  `https://r.dcs.redcdn.pl/sc/o2/radio357/live/radio357_pr.livx` and appends
  `?preroll=0` to skip the startup announcement (`radio357_pr` = pre-roll / patron).
  Our measured mounts are the Revma CDN (`stream.rcs.revma.com/…`) for all three
  `?s=` variants, so the delivery CDN has changed over time; both are worth
  re-checking before relying on either.
- **`eggplantdev/radio-bar`** (Swift macOS player) revealed the **now-playing JSON
  endpoint**, verified live 2026-12-07:
  `GET https://stream.radio357.pl/now/playing.json` → HTTP 200,
  `application/json`:
  ```json
  {"_":"2026-12-07 09:34:35","s":"George Michael - Father Figure",
   "t":"...","p":{"i":"417627","s":"83418.4","n":"Kieruj się na południe",
   "a":"Marcin Cichoński","c":{"d":"…cover url…"},"d":10800,"p":2075,"u":"27"},
   "n":{"t":"12:00","n":"Co Państwo na to?"},"a":{"s":"['lp357_status_active']"}}
  ```
  Fields: `s` song, `p` = programme (`n` name, `a` host, `c.d` cover, `d`
  duration, `p`/`u` progress-ish), `n` = next programme/time, `a.s` status flag.
  This is the same shape the HA `async_now_playing` consumes, now confirmed from
  a second source.
- **`Michcioperz/lista357grep`** (Rust, archived) documented the **chart JSON**:
  `GET https://wyniki.radio357.pl/api/charts/lista/{id}` →
  `{no, previous_no, published_at_date, results: {section: {label, items: [{id,
  name, artist, position}]}}}`. **This no longer works** — 2026-12-07 it 301s to
  `radio357.pl/lista-piosenek/wyniki-i-statystyki/archiwum/` (HTML). The human page
  `wyniki.radio357.pl/lista/{n}` still renders (HTML, per `pmaciejj/radio357_chart_spotify`).
- **`debitCredit/radio`** (Python) scrapes the daily playlist at
  `https://radio357.pl/twoje-357/playlista/dzien/{date.isoformat()}/` and notes the
  paywall is **client-side JS only** — the raw HTML contains the full playlist,
  h3 per programme with songs as divs beneath. Useful if "past listening" ever
  needs a playlist source (it does not for the provider).
- Nothing else referenced `static.radio357.pl` / `gateway.r357.eu` / `auth.r357.eu`
  / `glosuj.radio357`. GitHub **code** search is behind a login wall, so this
  survey is repo-name only — there may be more consumers that do not name the
  station in their repo.

None of this changes the provider: it does not need now-playing, charts or the
playlist. Recorded for the running environment note and as provenance that the
gating/auth surface we use is the same one every other client uses.

## Account stack

| Piece | Value |
| :-- | :-- |
| Web login page | `https://konto.radio357.pl/logowanie?return=<url>` |
| Account portal | Nuxt app at `https://konto.radio357.pl` |
| Auth API | `https://auth.r357.eu/api` |
| Content gateway (authenticated) | `https://gateway.r357.eu/api` |
| Public content API | `https://static.radio357.pl/api` |
| Configured but not resolving | `https://api.r357.eu/api` (NXDOMAIN as of the probe) |
| DNS for `api.radio357.pl` | redirects via `lnk.radio357.pl/go/...`; not the content API |

### Login contract

From the portal bundle:

```text
POST {auth}/auth/login
  {"email": "...", "password": "..."}
→ 200 {"accessToken": "<JWT>", "refreshToken": "<token>"}

POST {auth}/auth/refresh
  {"refreshToken": "..."}
→ 200 {"accessToken": "...", "refreshToken": "..."}

GET  {auth}/account          Authorization: Bearer <accessToken>
→ 200 profile (state, patronProvider, patronIdHash, consents, ...)
```

Observed error shapes (with deliberately invalid values):

| Request | Status | Body |
| :-- | :-- | :-- |
| `POST /auth/login` wrong password | `401` | `{"errors":[{"code":1002,"message":"Authentication failed"}]}` |
| `POST /auth/refresh` bad token | `401` | `{"errors":[{"code":1004,"message":"Token expired"}]}` |
| `GET /account` no token | `401` | `{"errors":[{"code":1000,...}]}` |

The access token is a JWT; the portal reads `exp` from the payload and `sub` as the
user id. No CAPTCHA, 2FA or device check appears in the current login bundle.

### How the main site receives the session

After login the portal redirects back with a hidden POST form:

```html
<form action="<returnUrl>" method="post">
  <input type="hidden" name="token" value="<accessToken>">
  <input type="hidden" name="token_expires" value="<GMT date>">
</form>
```

The main site then sets cookies on `.radio357.pl`:

- `token` = access token
- `token_expires` = expiry (GMT string)
- `refresh_token`
- `refresh_token_expires`

`r357api.js` sends `Authorization: Bearer <token>` on authenticated calls and
refreshes on `401` using `{auth}/auth/refresh`.

## Content and access model

The public catalogue is paginated and each episode carries an `access` field:

```text
GET https://static.radio357.pl/api/content/v1/podcasts/?page=1
→ {"count":250,"page":1,"page_size":250,"total":34371,
   "_embedded":{"podcasts":[{"id":"636354","access":"patron", ...}]}}
```

On the first page the split was **197 `patron` / 51 `anonymous` / 2 `user`**
(250 items). Items also carry `isExclusive`, `isFree`, `programs`, `channel`,
`duration`, `publishedAt`.

Audio is **not** in the catalogue item. It is resolved per episode through the
authenticated gateway:

```text
GET {gateway}/content/podcast/{id}/url     Authorization: Bearer <token>
→ 200 {"url": "<signed media URL>"}
→ 401 anonymous
→ 403 logged in but not entitled (the site maps 2301 to "become patron")
```

The public catalogue detail call is unauthenticated:
`GET {static}/content/v1/podcasts/{id}`.

### Endpoints worth probing

| Endpoint | Auth | Observed without token | Notes |
| :-- | :-- | :-- | :-- |
| `GET /content/v1/podcasts/?page=N` | no | `200` | catalogue, 0-based, 250/page |
| `GET /content/v1/podcasts/{id}` | no | `200` | episode metadata incl. `sample` |
| `GET {gateway}/content/podcast/{id}/url` | yes | `404` wrong id | gated audio resolution |
| `GET /content/v1/charts/lista/active` | no | `200`, `"access":"patron"` | chart itself is public; voting/Listograf is not |
| `GET /content/v1/listograf/me` | yes | — | patron feature |
| `GET {gateway}/likes?resource=Program` | yes | `401` | favourites |
| `GET {gateway}/likes/exists?resource=...` | yes | — | |
| `GET {gateway}/notifications/inbox/messages` | no | `200` | public inbox, account messages may differ |
| `GET /content/v1/download/{...}` | ? | `404` for empty path | download helper, shape unknown |

Other hosts seen in the player/site code but not needed for login:

- `https://media.radio357.pl/...` — images
- `https://s3media.radio357.pl/` — media bucket
- `https://link.radio357.pl/twoje357` — patron deep links
- `https://api.glosuj.radio357.pl/api`, `https://wyniki.radio357.pl/api` — Top voting
- Meilisearch at `ms-ff18ed6a223f-31506.fra.meilisearch.io` (public search key in the page)

## Live stream

`https://stream.radio357.pl/?s=<variant>` answers `307` to a Revma mount:

| Variant | Redirect | Measured |
| :-- | :-- | :-- |
| `?s=web` | `stream.rcs.revma.com/ye5kghkgcm0uv` | AAC-LC 44.1 kHz stereo, ~128 kbps |
| `?s=www` | `stream.rcs.revma.com/z2ufx89uxquvv` | AAC-LC 44.1 kHz stereo, ~128 kbps |
| `?s=patron` | `stream.rcs.revma.com/an1ugyygzk8uv` | MP3 44.1 kHz stereo, 128 kbps |

The player picks `?s=www` when the account state is `patron`, otherwise `?s=web`.
The patron mount is **not** higher bitrate, so it is unlikely to help recognition
or audio quality; it may differ in ads/announcements, which is worth checking by
ear.

## Account state vocabulary seen in the site code

- `anonymous`, `user`, `patron`
- `patronProvider`: `patronite`, `atp`, `gc`, `int` (different billing backends)
- CSS classes such as `r357api_patron_atp`, `r357api_patron_below3570`
- Gating responses: `401` anonymous, `403 code 2301` logged in but not a patron

**Measured:** `/account` does **not** return a `state` field. Patron status is
inferred from a non-empty `patronIdHash` and a `subscriptionEndDate` in the future
(the site does the same). `r357.py account` now prints the inferred value.

## Live verification — 2026-12-06

### Account

- Login worked headlessly with `POST /auth/login`; no CAPTCHA, 2FA or extra header.
- The account is an **active patron**: `patronProvider: "atp"`,
  `offer.amount: 18000` (180.00 PLN), `offer.tier: 1500`, purchased 2026-05-01,
  `subscriptionEndDate: 2027-05-07T12:16:42Z`.
- Access token lifetime is **30 hours** (`exp` 1800 min away); the refresh token is
  an opaque 88-character string. `POST /auth/refresh` rotates both and the new
  token works; `r357.py refresh` reports the remaining lifetime.
- `/account` returns `consents`, `offer`, `patronIdHash`, `patronProvider`,
  `registered`, `subscriptionEndDate`, `uuid`, `id` (the last two are not repeated
  here).

### Gating matrix (measured)

| Episode tier | No token | Patron token |
| :-- | :-- | :-- |
| `anonymous` (636343) | `200` resolved | `200` resolved |
| `user` (635433) | `401 code 1301` "for logged in users" | `200` resolved |
| `patron` (636354) | `403 code 2301` "for patrons" | `200` resolved |

So the three tiers are real: the `user` tier is not a legacy label.

### Audio

- **Two media backends, chosen per episode by the gateway** (both measured):
  - Newer episodes resolve to `api.spreaker.com/.../download.mp3?key=<22 chars>`;
    a range request answers `302` and the CDN (`d1bxy2pveef3fq.cloudfront.net`)
    serves `206 partial content`, `audio/mpeg`.
  - Older episodes resolve to an S3 HLS URL:
    `https://radio357.s3.eu-central-1.amazonaws.com/stream/<uuid>.m3u8`. The
    master playlist points at `<uuid>test.m3u8` (10 s AAC segments,
    `#EXT-X-PLAYLIST-TYPE:VOD`). `ffprobe` reports **AAC, 48 kHz stereo,
    ~97.6 kbps, 3650 s**, matching the catalogue duration. The resolved path
    needs **no further authentication** (plain `curl` works).
  - Episodes of every tier use one or the other; the tier only decides whether
    the gateway hands out the URL.
- Spreaker format: **MP3 128 kbps, 44.1 kHz, stereo**, full episode length
  (58:13 for 636354, matching the catalogue's 3494 s). Nothing higher-bitrate
  behind the paywall.
- The `?key=` value is the access handle; the URL is a normal signed media URL, so
  it works until it is revoked. The client never prints it by default.
- A Music Assistant provider must therefore return `StreamType.HTTP` for the
  Spreaker URL and `StreamType.HLS` for the `.m3u8` URL. `ContentType.try_parse`
  understands `.m3u8` (the server maps it to
  `application/vnd.apple.mpegurl`).
- `GET {static}/content/v1/download/{id}` is **not** the episode route: without a
  token it returns HTTP 200 with `{code: 1301}`; with the patron token it returns
  `{code: 404}` for episode ids. Probably for article attachments or another
  resource type.

### Other verified bits

- `GET {gateway}/likes?resource=Program` → a list (9 entries for this account).
- `GET {gateway}/notifications/inbox/messages` → `{"data": [...]}`, public.
- `GET {static}/content/v1/listograf/me` → `200` for the patron.
- Catalogue: 34,378 episodes, 250 per page, 0-based pages; no `rss`/`feed` field in
  the item shape and no feed links on `/podcasty`.
- The `?s=patron` stream mount is publicly playable (`?key`-free) and still
  128 kbps, so it is not a subscriber secret.

## Subscriber library and a Music Assistant provider (measured 2026-12-06)

### Favourites (`/likes`)

`GET {gateway}/likes?resource=Program` (Bearer) answers with a **bare JSON array
of programme ids as strings**, not objects:

```json
["44", "46", "99", "892", "4872", "103238", "197783", "100047013", "100063961"]
```

The ids are useless without a second call, but the pair is enough to build a
library. The read/write API also accepts:

| Call | Purpose |
| :-- | :-- |
| `GET {gateway}/likes/exists?resource=Program&idResource=<id>` | is it liked |
| `POST {gateway}/likes` body `{idResource, resource}` | like |
| `DELETE {gateway}/likes` body `{idResource, resource}` | unlike |

The `/podcasty/ulubione/` page renders the same list client-side; anonymously it
shows "Jeszcze nic tu nie ma." (it is not a server-rendered list).

### Programmes

`GET {static}/content/v1/programs/{id-or-slug}` returns a programme:

```json
{"id":"892","name":"Zelig","slug":"zelig","description":"...",
 "image":"https://media.radio357.pl/...","isExclusive":false,
 "systemId":865,"uuid":"...","team":[{"name":"Krzysztof Zalewski", ...}]}
```

There is **no collection endpoint** at `/content/v1/programs` (404 for every
query shape tried). The public site gets its full list of 472 programmes from
`https://radio357.pl/xhr/podcasty/audycje/mode:tiles/`, which returns
`{"tiles": {"<id>": "<html article>", ...}, "current": ...}`: the id is the key
and the slug/title can be scraped from the tile. A client that only needs the
liked programmes never has to scrape it.

Liked programmes for this account (episode counts from the paginated endpoint):

| id | name | slug | episodes |
| --: | :-- | :-- | --: |
| 44 | Lista Piosenek 357 | `lista-piosenek-357` | 302 |
| 46 | Zakamarki | `zakamarki` | 302 |
| 99 | Wierność w stereo | `wiernosc-w-stereo` | 290 |
| 892 | Zelig | `zelig` | 102 |
| 4872 | Pytania z Księżyca | `pytania-z-ksiezyca` | 1443 |
| 103238 | Single z Żoliborza | `single-z-zoliborza` | 224 |
| 197783 | Top Radia 357 (2023) | `top-radia-357` | 4 |
| 100047013 | Metal Top 357 (2024) | `metal-top-357` | 3 |
| 100063961 | Metal Top 357 | `metal-top-357-2025` | 6 |

**2 676 episodes** across the nine programmes. Only one is `isExclusive`
(`Single z Żoliborza`); the rest are ordinary programmes whose older episodes
happen to sit behind the patron gate.

### Episode listings

Two working shapes, both paginated at 250 and returning the same envelope
(`count`, `page`, `page_size`, `total`, `_embedded.podcasts`):

```text
GET {static}/content/v1/programs/{id}/podcasts?page=0      # newest first
GET {static}/content/v1/playlists/programs-{slug}?page=0    # oldest first
```

The `/programs/{id}/podcasts` form is the better one for a provider: it takes the
numeric id that `/likes` returns and does not depend on the slug. The list items
are already **complete enough to build `PodcastEpisode` objects**: `id`,
`title` (the programme name), `subTitle` (the episode title), `description`,
`duration`, `image`, `published`, `publishedAt` (ms), `access`, `isFree`,
`isExclusive`, `programs` and `team`. No per-episode call is needed for the
library; only audio resolution is lazy.

`GET {static}/content/v1/podcasts/{id}` adds `playlist` (the music played in the
episode) and `transcriptionRich`, and returns `sample: null` on the episodes
checked.

### Playback history

There is **no server-side history**. `/history`, `/playback`, `/listened`,
`/subscriptions` and `/follows` all return `404` on the gateway; the player keeps
`r357player.history.<uid>` and `r357player.progress.<uid>.<episode>` in browser
`localStorage`. Therefore "past listening" cannot be surfaced by a third-party
client — Music Assistant's own local resume positions are the only option.

### Regulamin (text dated 2026-09-17)

- §5 allows browsing/reading and **listening to audio**, except content 357
  restricts by its own criteria (i.e. the gate).
- It does **not** mention scripts, automation, API use or RSS. It prohibits
  supplying unlawful content and use contrary to good practice.
- §9 restricts copying/modifying/transmitting parts of the portal for
  **commercial purposes** without written consent. Personal, non-redistributing
  streaming is not addressed as a prohibition.
- `robots.txt` allows everything (`Disallow:` empty).

Conclusion recorded for the provider: **read-only, personal, stream-on-demand,
no download archive, no redistribution**. That is consistent with the terms as
written; anything scheduled/bulk would deserve a fresh reading.

### Mapping to a Music Assistant provider

| MA concept | Radio 357 resource |
| :-- | :-- |
| `Podcast` | programme (`/programs/{id}`) |
| `PodcastEpisode` | episode (`/programs/{id}/podcasts`, `/podcasts/{id}`) |
| library | liked programmes (`/likes?resource=Program`) |
| stream | lazy `GET {gateway}/content/podcast/{id}/url` → HTTP MP3 or HLS |
| progress | none upstream; leave `resume_position_ms`/`fully_played` as `None` |

Provider surface to implement: `get_library_podcasts`, `get_podcast`,
`get_podcast_episodes`, `get_podcast_episode`, `get_stream_details`; optional
`library_add`/`library_remove` (like/unlike) and search. Features:
`LIBRARY_PODCASTS`, maybe `LIBRARY_PODCASTS_EDIT`, `FAVORITE_PODCASTS_EDIT`.
The episode `position` should be ascending from the oldest episode; derive it
from `total - index` while walking the newest-first pages.

**Credential mechanism (decided):** the setup flow asks for e-mail and password,
calls `/auth/login` once, and keeps only the **refresh token** in `setup_data`.
Music Assistant encrypts string values in `setup_data` with the server key and
never returns them over the API. The password is not stored, so a revoked token
means signing in again instead of a silent retry. Rotated refresh tokens are
written back with `_update_setup_data(..., immediate=True)`.

Rejected: pasting a refresh token into the form (works, but the user has to
fetch it from a browser) and reading `~/.local/state/radio357/session.json`
through a bind mount (extra volume, and the server would not own the file).

### Provider package (written 2026-12-06)

`radio357/` holds `__init__.py` (provider, conversions, token handling),
`api.py` (aiohttp client), `helpers.py` (pure functions), `setup_flow.py`,
`manifest.json`, `strings.json` and `icon.svg`. Validation so far:

- the package imports inside the MA container and `SUPPORTED_FEATURES` is
  `library_podcasts` + `library_podcasts_edit`;
- all method signatures match the base class, and both listing methods are
  async generators;
- the converters produce `Podcast` and `PodcastEpisode` objects from real API
  payloads (position 302 for the newest of 302);
- the HTTP client ran against the live account: refresh, `/account`, the nine
  likes, a programme, a 250-item page, one episode and a resolved MP3 URL.

Not done at the time: enabling the instance in the live server. It is now installed
from the community catalog; `docs/provider-build-notes.md` records both that route
and the older built-in test-copy recipe it replaced.

### Token semantics (final measurements)

- Access JWT lives **30 h**; refresh answers a new pair and the new access token
  works.
- Refreshing with an **already-rotated** refresh token still returns `200`, so
  old refresh tokens are not invalidated (multi-use/session-set behaviour).
  Keep the newest pair, but do not treat the previous one as dead.
- Login response contains only `accessToken` and `refreshToken`; no expiry field
  and no refresh-token TTL.
- A second login does **not** revoke the first session (the pre-login token and
  refresh token still worked afterwards).
- `/auth/logout`, `/auth/logout/all`, `/auth/revoke` and `/auth/session` all
  return `404`; there is no revocation call to rely on.

## Open questions for the live phase

1. ~~Does `/account` return a `state` field?~~ **Answered:** no; infer from
   `patronIdHash` + `subscriptionEndDate`.
2. ~~Are `user`-tier episodes a real middle tier?~~ **Answered:** yes, `401 code
   1301` without a token, `200` with one.
3. Does a patron-only episode have a public `sample`? **Unlikely / not found:**
   every detail checked (636354, 635433, 636343, 6234) has `sample: null`.
   Treat "no sample" as the normal case.
4. Is there a personal RSS feed for patron podcasts? **No.** No feed field in the
   catalogue item, no feed link on `/podcasty`, `/podcasty/ulubione/` or the
   programme pages, and no feed endpoint in the site's JavaScript. The gated
   gateway URL is the only route to the audio.
5. ~~Does `?s=patron` require the cookie?~~ **Answered:** no, it is a public
   mount, and it is the same 128 kbps.
6. How long is the token, and does a second login revoke the first? **Lifetime
   answered:** 30 h, refresh rotates. Revocation on second login not tested —
   don't, unless there is a reason; it can log the browser out.
7. Does the resolved media URL expire? The `?key=` on the Spreaker URL looks
   stable rather than time-based, and the S3 HLS path has no signature at all;
   both still worked during the 2026-12-06 session. Observe the same two URLs
   again after a day before treating them as durable. A provider does not need
   them to be durable — it resolves on every play — so this only matters for a
   download/capture tool.
