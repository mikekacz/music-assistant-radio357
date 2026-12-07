# Changelog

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
