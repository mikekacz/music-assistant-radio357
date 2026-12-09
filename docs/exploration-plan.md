# Plan — logging in to Radio357 subscriber resources

Goal: answer, with evidence, **what a normal account and a patron account can
open**, and whether any of it can be used headlessly (for capture, for Music
Assistant, or just for listening offline). Work through the phases in order and
stop at any stop condition.

**Status 2026-12-06:** phases 0–5 done against a real patron account; phase 6
chose a **read-only Music Assistant provider** (stream on demand, no storage).
The provider package is written and validated inside the MA container but not yet
enabled in the live server. Details in `docs/research-notes.md` and
`docs/provider-build-notes.md`.

> **Historical record.** This is the plan as it was worked, kept for the
> reasoning and the stop conditions. The outcome is in
> `docs/provider-build-notes.md`; the provider is published and released.

## Phase 0 — decisions and prerequisites

- [x] Target chosen: **patron-only podcast episodes** are the real subscriber
      resource (`access: "patron"`, resolved through the authenticated gateway).
      Secondary: the `user` tier, charts/Listograf, favourites. The `?s=patron`
      stream turned out to be the same 128 kbps as the public one.
- [x] Confirmed the account is a **patron**: `patronProvider: atp`, subscription
      end 2027-05-07, 180 PLN offer.
- [x] Read `https://radio357.pl/regulamin` (dated 2026-09-17) and `robots.txt`.
      Automation/API use is not mentioned; personal listening is allowed and
      commercial copying/transmission needs written consent. `robots.txt` allows
      all. The provider is therefore read-only, personal and non-redistributing.
      See `docs/research-notes.md` → "Regulamin".
- [x] Credentials live at `~/.config/radio357/credentials`, mode `600`; they were
      never typed into chat or a command line.

**Success criteria:** one gated episode resolves to a playable URL with the
account's token, and the same flow can be repeated later without a browser.
**Met.**

## Phase 1 — reconnaissance (public sources only)

- [x] Found the login form at `https://konto.radio357.pl/logowanie` and the
      account API at `https://auth.r357.eu/api`.
- [x] Confirmed the login contract from the site's own JavaScript:
      `POST /auth/login {email, password} → {accessToken, refreshToken}`.
- [x] Mapped the content hosts (`static.radio357.pl`, `gateway.r357.eu`,
      `api.r357.eu` — the last one no longer resolves) and the gating codes.
- [x] Confirmed the podcast catalogue is public and labels each episode
      `access: anonymous | user | patron`.
- [x] Verified the stream mounts and bitrates for `?s=web`, `?s=www`, `?s=patron`.
- [x] Checked the login bundle for CAPTCHA/2FA — none present.

Details and raw observations: `docs/research-notes.md`.

## Phase 2 — first login (headless)

- [x] `r357.py login` read the credentials file, posted to `/auth/login`, saved the
      tokens `600`, and called `/account`.
- [x] Recorded the account shape (patron provider, offer, end date, consents) —
      without the tokens, e-mail or uuid.
- [x] The `401 code 1002` / browser-cookie fallback was not needed.
- [x] Cloudflare did not challenge the request.

**Success criteria:** `account` reports patron and the tokens survive a process
restart. **Met.**

## Phase 3 — session lifecycle

- [x] Access-token lifetime measured: **30 hours**; the refresh token is an
      opaque 88-character string.
- [x] `POST /auth/refresh {refreshToken}` rotates both tokens and the new access
      token works (checked via `/account`).
- [x] Refresh policy implemented: refresh when fewer than 60 s remain; never log
      in on every run.
- [x] Tested: a second login does **not** revoke the first session (both the
      access and refresh token still worked). Rotation likewise leaves the old
      refresh token usable. There is no logout/revoke endpoint (`/auth/logout`,
      `/auth/revoke` → `404`).

**Success criteria:** a scheduled run later works without the password. The
refresh path is proven; a full timed run is still worthwhile.

## Phase 4 — map what the account can open

- [x] Catalogue read: 34,371 episodes, 250 per page, 137 pages.
- [x] Picked one episode per tier and measured the gating matrix:

      anonymous  no token 200   | patron token 200
      user       no token 401/1301 | patron token 200
      patron     no token 403/2301 | patron token 200

- [x] Probed the account endpoints: `/account`, `/likes` (9 ids),
      `/listograf/me`, notifications, chart — all `200` for this account.
- [x] Checked `static /content/v1/download/{id}`: not the episode route
      (`{code:1301}` anonymous, `{code:404}` authenticated).
- [x] Looked for a **private podcast RSS/feed**: no feed field in the catalogue
      item and no feed link on `/podcasty`. Keep looking only if it matters.

**Success criteria:** endpoint × access table plus gating codes. **Met** (table in
`docs/research-notes.md`).

## Phase 5 — resolve and fetch one gated episode

- [x] `r357.py url 636354` resolved a patron episode.
- [x] Verified real audio: MP3 128 kbps, 44.1 kHz stereo, full 58:13, served by
      CloudFront through a signed Spreaker URL; range request returned `206`.
- [x] Two media backends confirmed: Spreaker MP3 (`?key=`, newer episodes) and
      S3 HLS (older episodes, public once resolved). A provider resolves on every
      play, so URL durability is not required. Still to observe after a day only
      if a download/capture tool is built.
- [x] Did not bulk-download; only a 256 KB range sample was fetched (in
      `/tmp/opencode`).

**Success criteria:** one playable patron file and a repeatable way to get its URL.
**Met** for the URL; expiry still open.

## Phase 6 — decide what to do with the capability

**Chosen: a read-only Music Assistant provider.** It streams the subscriber
catalogue on demand and stores nothing: no audio, no resolved URLs, no playback
history. There is no private RSS feed, so the provider talks to the same
authenticated gateway the browser uses, and it must keep a refresh token.

Rejected alternatives:

1. **Nothing** — still fine as a fallback, but the library + lazy stream mapping
   is small enough to be worth having.
2. **Scheduled capture** — a second copy of audio with retention and copyright
   weight, for no gain over streaming.
3. **File archive in MA** — needs a downloader, storage and cleanup; violates the
   "no storage" constraint and adds nothing.

Implementation tasks:

- [x] Write the provider package (`manifest.json`, `__init__.py`, `api.py`,
      `setup_flow.py`, `helpers.py`, `strings.json`, `icon.svg`) with the mapping
      in `docs/research-notes.md`: programmes → `Podcast`, episodes → `PodcastEpisode`, likes →
      library, gateway → `StreamDetails`.
- [x] Lazy `get_stream_details`: `StreamType.HTTP` for `.mp3`,
      `StreamType.HLS` for `.m3u8`.
- [x] Refresh the access token from the stored refresh token; rotate and persist
      with `_update_setup_data(..., immediate=True)`.
- [x] Credential mechanism decided: **password once at setup, refresh token in
      `setup_data`** (encrypted by MA, never served). No password stored and no
      bind-mounted session file.
- [x] Validated the package inside the MA container: imports,
      `SUPPORTED_FEATURES`, method signatures, model conversion with real API
      data, and the full HTTP client against the live account (refresh, likes,
      programme, pages, episode, stream URL).
- [x] Enabled in the live Music Assistant as a built-in test copy (`en.json`
      merged, instance `radio357--A2GHjVcv`) and verified end to end: 9 liked
      programmes in the library, 302 episodes with correct positions, and a
      patron episode playing on "Office" (elapsed time advancing).
- [x] Browse support: exactly three folders at the root — Liked programmes,
      All programmes (472, public collection endpoint) and New episodes (newest
      250 across all programmes); a programme opens its episodes.
- [ ] Decide whether to publish: the provider needs its own repository for the
      community catalog; it must not live inside the `shazam_nowplaying` repo.
- [x] Keep the `shazam_nowplaying` provider untouched: it already works on the
      public stream and the patron mount is not higher quality.

Tests: `test_provider_helpers.py` (13 cases, host) and `test_r357.py`
(21 cases) pass; ruff/format/codespell are clean on the sub-project.

## Phase 7 — hygiene

- [x] The password was never typed into a chat or a command line, so no rotation
      is needed for that reason (rotate anyway if the account was shared).
- [x] Session file is `600`; `r357.py logout` removes it.
- [x] No media sample remains in `/tmp/opencode`; the only MP3s there predate
      this project (validation captures).
- [x] This plan and `docs/research-notes.md` carry the phase 6 decision, the credential model
      and the dead ends; `docs/provider-build-notes.md` is the implementation write-up and the
      deployment record.
- [ ] Decide how to keep the built-in test copy alive: a container recreation
      removes the provider folder and the merged `en.json`. Re-run the recipe in
      `docs/provider-build-notes.md`, or publish to the community catalog.

## Risks and stop conditions

| Risk | Signal | Response |
| :-- | :-- | :-- |
| Credential leak | password in history/chat/commit | rotate immediately, stop |
| Account lockout | repeated `401 code 1002` | stop after 2 tries, use browser cookies |
| Cloudflare challenge | HTML/`cf-mitigated` instead of JSON | stop, use browser cookies |
| ToS violation | terms forbid automation | stop, keep it manual |
| Paywall bypass | a request succeeds only by spoofing a patron | do not do it; use the real account state |
| Token expiry mid-run | `401 code 1004` | refresh; if refresh fails, re-login once |
| Rate limiting | `429` | back off, lower the probe rate |

## Acceptance checklist

- [x] `login` works from the credentials file and stores only tokens.
- [x] `account` reports the real state (patron) by inference.
- [x] The endpoint table is complete for the resources that matter.
- [x] One gated episode is resolved and verified as audio.
- [ ] A second run a day later works without the password (refresh is proven,
      timed run pending).
- [x] No secret is in the repository or in shell history.
