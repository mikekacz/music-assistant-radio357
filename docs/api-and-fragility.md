# The Radio 357 API, and why this provider is fragile on purpose

Radio 357 publishes **no** API documentation, no OpenAPI schema, no RSS feed and no
developer portal. Every endpoint this provider uses was inferred from three sources:

1. the account portal's Nuxt bundle (`konto.radio357.pl`),
2. the public site's own scripts (`r357api.js`, `r357player.js`),
3. live requests with a normal patron account (December 2026).

**Nothing here is a contract.** The table records what the provider relies on, how it was
learned, and what happens when Radio 357 changes it. The code fails visibly — a folder
comes back empty with a log line, an episode reports "not available", or setup asks to
sign in again — rather than pretending the data is current.

## Endpoints in use

| Relied-upon behaviour | Evidence | Failure mode |
| :-- | :-- | :-- |
| `POST auth.r357.eu/api/auth/login {email,password}` → `{accessToken, refreshToken}` | portal bundle + live | `LoginFailed` in setup |
| Access JWT lives **30 h**; refresh token is opaque and **rotates**; old refresh tokens keep working; there is no logout/revoke endpoint | measured (`/auth/logout` etc. → 404) | refresh on 401; `LoginFailed` |
| `/account` has **no state field**; patron = `patronIdHash` + future `subscriptionEndDate` | live | logged warning only |
| Entitlement is per episode: `anonymous` / `user` / `patron`; `401 code 1301` means "for logged-in users", `403 code 2301` means "for patrons" | measured | `MediaNotFoundError` with the reason |
| `GET gateway.r357.eu/api/likes?resource=Program` → **bare array of id strings** | live | tolerant of `{id}` objects; wrong shape → provider unavailable |
| Like/unlike: `POST` / `DELETE gateway.r357.eu/api/likes` with `{idResource, resource}` | live | like/unlike fails, library unchanged |
| Programme detail `GET static.radio357.pl/api/content/v1/programs/{id-or-slug}` | live | `MediaNotFoundError` |
| Programme collection `GET .../content/v1/programs/?page=0` — the **trailing slash is required**; 500 per page, 0-based | live (found via the community HA integration `adorobis/ha-radio357`, then verified) | "All programmes" logs a warning and comes back empty |
| Episode listing `GET .../content/v1/programs/{id}/podcasts?page=0` — 250 per page, `_embedded.podcasts`, **newest first** | live | provider unavailable or a short listing |
| Newest episodes across all programmes: `GET .../content/v1/podcasts/?page=0` | live | "New episodes" logs a warning and comes back empty |
| Episode item fields: `title` = programme name, `subTitle` = episode title, `duration` in seconds, `publishedAt` in **milliseconds** | live | wrong labels only, not a hard failure |
| Stream resolution `GET gateway.r357.eu/api/content/podcast/{id}/url` → `{url}`; the backend is **per episode**, either a Spreaker MP3 (128 kbps) or an S3 HLS playlist (AAC ~98 kbps) | measured across tiers | HTTP errors map to unavailable/not-entitled |
| The resolved HLS URL needs no further authentication | live | HLS playback fails in the player |
| No playback-history endpoints; resume positions live in the browser's `localStorage` | `/history`, `/playback`, `/listened`, `/subscriptions`, `/follows` → 404 (re-checked 2026-12-09) | the *In progress* / *Recently played* folders read Music Assistant's own playlog |
| No personal RSS/feed exists | catalogue shape, programme pages, bundle | none: the provider resolves per play |

## Details that are easy to get wrong again

- **Page numbering is 0-based**, and the programme collection needs a trailing slash:
  `programs?page=0` is a 404, `programs/?page=0` returns all 472 programmes in one page.
- **The two episode listings differ in order.** `/programs/{id}/podcasts` is newest first;
  `/playlists/programs-{slug}` has the same envelope but is oldest first. The provider uses
  the id-based one and computes Music Assistant's oldest-first positions itself.
- **`/likes` is ids only.** Names and images come from the programme collection.
- **The gateway picks the media backend per episode**, not per programme or by date; both
  were seen for the same programme family.
- **`/account` never returns `state`.** Any patron check must keep deriving it from
  `patronIdHash` and `subscriptionEndDate`.
- **Error codes travel inside the body.** `1301` and `2301` arrive with HTTP 401/403, and
  sometimes with HTTP 200 on the static host; read the body, not just the status.

## Re-checking after a Radio 357 change

The quickest sign of a break is a log line from `music_assistant.radio357`. The next steps:

1. Open `https://radio357.pl/podcasty` in a browser — if the site itself is broken, wait.
2. Compare the failing request with the server log; a 404 on a collection usually
   means a path or trailing-slash change, a 401 with a fresh token means the token contract
   changed, and a 403 on an episode that used to play means the entitlement scheme changed.
3. Re-read the site bundle (`r357api.js`) before changing any endpoint in `api.py`.
