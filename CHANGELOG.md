# Changelog

## 0.1.2 — 2026-12-09

- **Two new browse folders built from Music Assistant's own playlog.** Radio 357 keeps
  listening progress in the browser and exposes no history endpoint, so the folders use the
  progress Music Assistant records locally. *In progress* groups the unfinished episodes by
  programme — one folder per programme, named `Name — N in progress` — and opens into that
  programme's unfinished episodes; *Recently played* is the flat listening log, finished
  episodes included. Both show the user's resume position, so a half-heard episode shows
  where it stopped.
- **A Folder size setting** (25 by default, 0 for everything, up to 500) controls how many
  programmes *In progress* lists and how many episodes *Recently played* shows. Progress
  made on radio357.pl is not visible; only playback through Music Assistant counts.
- **The provider now shows Radio 357's own logo.** The generated placeholder icon was replaced
  with the station's sygnet — the disc with three rings — taken unchanged from the logo on
  radio357.pl. The icon ships with the provider, so a redesign of the site cannot break it.

## 0.1.1 — 2026-12-07

- **A non-patron account no longer breaks the library sync.** The favourites endpoint is itself
  patron-gated (HTTP 403 with an empty body), and the provider treated that as an error, aborted
  the sync and left the previous account's podcasts in the library. It now returns an empty
  library for a non-patron, so the sync completes and clears stale items. Three regression tests
  cover the `/likes` responses.

## 0.1.0 — 2026-12-07

First working version.

- **Sign in with the account's own e-mail and password**, once. The provider keeps only the
  encrypted refresh token and discards the password; the token is rotated and stored again
  on every refresh, so a restart never asks for the password.
- **Library = liked programmes.** `get_library_podcasts` yields the programmes the account
  has liked, and like/unlike from Music Assistant is written back to the account.
- **Browse** with three folders: *Liked programmes*, *All programmes* (the 472-programme
  directory) and *New episodes* (the newest 250 episodes across all programmes). Opening a
  programme lists its episodes, oldest to newest.
- **Lazy stream resolution** through the authenticated gateway, supporting both backends
  the API returns: a direct MP3 and an HLS playlist.
- **Nothing stored**: no audio, no resolved URLs, no playback history.
- The provider is read-only apart from the favourites write-back and makes no library
  changes on Radio 357.
