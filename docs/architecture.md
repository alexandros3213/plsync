# Architecture

How plsync is put together, for contributors.

## Containers

| Service | Image | Role |
|---|---|---|
| `worker` | built from `Dockerfile` | plsync: the sync, the web UI and API (FastAPI on port 8080), the scheduler |
| `browser` | built from `browser-scraper/` | headless Chromium that reads Spotify playlists longer than the embed shows |

slskd (the Soulseek client) runs in its own container, set up by the user
(`docs/slskd/`): plsync uses its HTTP API with an API key (searches, downloads,
the login state, unread messages) and reads finished downloads from its downloads
folder, mounted in the worker at `/staging/complete`. Navidrome is separate and
shares the music folder. Data lives in `data/` (database,
logs, backups, plugins, covers cache) and `secrets/` (the vault key).

## Code map (`plsync/`)

| Package | What |
|---|---|
| `ingest/` | reading playlists: `spotify.py` (embed and page, `browser` sidecar), `deezer.py`, `inbox.py` (quick drop) |
| `resolve/` | Soulseek: `scoring.py` (queries, filters, scores), `slskd_client.py` (search, download, validate; whole-album matching; peer reputation) |
| `audio/verify.py` | spectrum check (fake lossless) and AcoustID |
| `tagging/` | tags (`normalize.py`), covers (`artwork.py`) |
| `metadata/` | MusicBrainz |
| `library/` | your own files: index, matching, Navidrome as a source, health report; `playlist_files.py` finds the playlist files, `playlist_edit.py` changes one |
| `sync/` | `manager.py` (the sync run and every manual action), `db.py` (SQLite, migrations by `PRAGMA user_version`), `.m3u8` and `.nsp` writers, weekly playlists |
| `discovery/` | suggestions, sister mixes, Release Radar, full albums; `sources.py` has the Deezer, ListenBrainz, Last.fm and Navidrome clients |
| `plugins/` | plugin host, manifest checks and the plugin API |
| `web/` | FastAPI app (`app.py`) and the UI (`static/`: plain ES modules, no build step) |
| `notify.py`, `backup.py`, `mixtape.py`, `wrapped.py`, `vault.py`, `settings_store.py`, `profiles.py` | the rest |

## A sync run

1. Read each playlist (`_sync_membership`): a list counts only when it's complete;
   a read that would remove more than `MAX_REMOVAL_FRACTION` is held back. Changes go
   into the changelog (and the "never forget" playlist).
2. Metadata (MusicBrainz, then Deezer), star/rating rules, orphan handling.
3. Your own files: matched songs use them.
4. Downloads, song by song (`_download`): whole-album hints first, then the resolver
   searches, ranks, downloads and validates; then tag, cover, install, `.m3u8`.
5. Upgrades of lower-quality files, moves after metadata changes, covers.
6. Always (also after an error or a stop): playlist files, smart playlists, a Navidrome
   rescan, the run log.

Only one run at a time (a lock); manual actions during a run are queued and applied
when it ends. Songs an app adds or takes out (`playlist_edits.py`) go the same way for
plsync's own playlists; other playlist files are edited at once. Plugins get `sync_started`, `track_installed` and `sync_finished` on
their own thread.

## Ids

Songs are keyed by their Spotify id; songs from elsewhere have prefixes: `dz:`
(Deezer), `mb:` (MusicBrainz), `up:` (added by you), `in:` (Inbox, e.g. Bandcamp).

## The UI

`web/static/index.html` loads `js/app.js` (router, chrome, live updates over
server-sent events) and `js/pages.js` (one function per page). The theme engine runs
before first paint. `sw.js` is the service worker for the phone app.

## Tests

`python -m pytest`: fakes for slskd, Spotify, Deezer, MusicBrainz and Navidrome; audio
is generated. `scripts/dev_ui.py` serves the real UI on seeded data.
