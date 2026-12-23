# Client API v1

The phone and desktop players talk to plsync through `/api/client/v1`. They
play music from Navidrome (Subsonic API) and ask plsync only for what
Navidrome can't do: keeping a Discover song, sending a wrong song back, and
your Soulseek stats.

**Stability:** inside v1, fields are only ever added. A breaking change gets
`/api/client/v2` and both live side by side for a while. `GET info` lists
`features`; check a feature before using it.

## Auth

Make a token under **Settings → Apps → New app token** (one per device) and
send it as `Authorization: Bearer pls_…`. An app token reaches only
`/api/client/v1/*`; it can't change settings or see other routes. Revoke it
on the same page. The main `WEB_AUTH_TOKEN` and a signed-in browser also work.

Errors: `401` (no or bad token), `404` (plsync doesn't know the song or playlist), `422`
(the action can't be done; `detail` is a sentence for the user), `503`.

## Songs

The apps know songs as Navidrome sees them. Every call that takes a song
takes a **SongRef**; plsync matches it in this order:

```json
{ "id": "dz:123",            // plsync's id, when the app already has it (from lookup)
  "navidrome_id": "abc",     // playlist-edit finds the file with it; elsewhere informational
  "mbid": "…",               // MusicBrainz recording id (OpenSubsonic musicBrainzId)
  "path": "Artist/Album/01 - Title.flac",  // when Navidrome reports real paths
  "artist": "Artist", "title": "Title" }
```

## Endpoints

### `GET /api/client/v1/info`
```json
{ "plsync": "4.4.0", "api": 1, "schema": 13,
  "features": ["keep", "wrong", "wrong.another_song", "lookup", "stats", "mascot", "sharing", "search", "progress",
               "file_playlists", "playlist_edit"],
  "navidrome_url": "http://navidrome:4533", "sync_running": false,
  "wrong_playlist": "plsync · wrong songs", "kept_playlist": "Kept" }
```

### `GET /api/client/v1/playlists`
plsync's playlists: `id, name, kind, songs, share, m3u, discover`. `discover`
is true for Discover, sister-mix and weekly playlists (what rotation may
delete). Navidrome shows them under the same name (from the `.m3u8`).

### `GET /api/client/v1/file-playlists`
*(feature `file_playlists`, plsync 4.3.1)* `{"names": ["bolta 6.2", "Uni-core"]}`:
the playlists Navidrome imports from `.m3u`, `.m3u8` and `.nsp` files anywhere in
the music folder (hidden folders skipped), named as Navidrome names a new one
(a `#PLAYLIST:` line, an `.nsp`'s `name`, otherwise the file name without its
extension). While a playlist's Auto-import is on, Navidrome replaces its songs
from the file on every scan, so a song an app adds there is lost: the apps leave
these out of "Save to playlist". Newer Navidrome also flags them `readonly`
(OpenSubsonic); 0.61 doesn't. The list is remembered for a minute. A playlist
renamed in Navidrome keeps its new name there and isn't matched. With
`playlist_edit`, use `editable-playlists` instead.

### `GET /api/client/v1/editable-playlists`
*(feature `playlist_edit`, plsync 4.4.0)* How each playlist that Navidrome fills
from a **file** can be changed. A playlist that isn't in the answer is an ordinary
Navidrome playlist: change it with Subsonic's `updatePlaylist`.
```json
{ "playlists": [
  { "navidrome_id": "abc", "name": "Night drive", "kind": "plsync", "id": "37i9dQ…",
    "add": true, "remove": true, "note": "" },
  { "navidrome_id": null, "name": "Road trip", "kind": "file", "id": "file:Mine/Road trip.m3u",
    "add": true, "remove": true, "note": "" },
  { "navidrome_id": null, "name": "Most played", "kind": "smart", "id": "file:Most played.nsp",
    "add": false, "remove": false, "note": "This playlist fills itself by rules." } ] }
```
Match by `navidrome_id` first, then by `name` (upper and lower case make no
difference). `navidrome_id` is `null` when plsync can't ask Navidrome's own API,
which needs the Navidrome login under Credentials, best an admin's.

* `plsync`: one of plsync's playlists. Discover, sister-mix and weekly ones fill
  themselves: `remove` only.
* `file`: any other `.m3u` or `.m3u8` in the music folder.
* `smart`: nothing can be changed.
* `note`: a sentence for the user, why something can't be done.

### `POST /api/client/v1/playlist-edit`
*(feature `playlist_edit`)*
```json
{ "playlist": {"id": "37i9dQ…"}, "action": "add",
  "songs": [{"navidrome_id": "abc", "artist": "Artist", "title": "Title"}] }
```
`id` comes from the list above, `action` is `add` or `remove`, and `songs` holds 1 to
500 SongRefs. When removing, each may have a `position` (counted from 0, as
Navidrome shows the playlist): it says which copy goes, if that really is this
song; otherwise the first copy goes. Send `navidrome_id` whenever you have it: it
leads to exactly that file, names may not.
```json
{ "done": true, "message": "Added to “Night drive”.", "changed": 1, "reload_after_s": 6 }
```
* `message` is a sentence for the user. `changed` is the number of songs added or
  taken out: 0 when the song was there already, or wasn't there. Of several songs,
  those plsync can find are done and the message names the rest.
* `reload_after_s`: Navidrome has probably read the file again by then (0: nothing
  changed). plsync asks it for a scan.
* `done: false`: a sync is running; the change is made when it ends.
* `404`: plsync doesn't know the playlist, or none of the songs. `422`: it can't be
  done, `detail` says why.

What happens: in a **plsync** playlist, a song you add is one of *your* songs there
(it survives every sync) and one you take out stays out until you add it again. Your
Spotify playlists never change. A song that is only in Discover is kept as well (see
`keep`), and one plsync didn't know becomes one of your own songs; its file isn't
touched. In **"Kept"**, adding means keeping; a song taken off the list stays in the
library. A playlist **file** is edited line by line, after a copy went to
`playlist-backups/` in plsync's data folder.

### `POST /api/client/v1/lookup`
`{"songs": [SongRef, …]}` (up to 500) → the same number of answers, each
`null` (not plsync's) or:
```json
{ "id": "dz:1", "title": "…", "status": "done", "quality": "FLAC 16-bit 44.1 kHz",
  "file": "Discovery/…/Artist - Title.flac", "kept": false, "discover": true,
  "suspect": null, "playlists": [{"id": "discovery-x", "name": "…", "kind": "discovery"}] }
```
Use it to show a "Keep" button on Discover songs and a "Maybe wrong" mark.

### `POST /api/client/v1/keep`
`{"song": SongRef, "playlist_id": null}`: the song is kept (never deleted by
Discover, joins "Kept", its file moves into the library). With
`playlist_id` (a plsync playlist) it is also added there as your own song.

To save into a **Navidrome** playlist, the app calls Subsonic
`updatePlaylist?songIdToAdd=…` itself and then `keep` (plsync would notice on
its next sync anyway). Answer: `{done, message, song}`; `done: false` means a
sync is running and the change is applied when it ends.

### `POST /api/client/v1/wrong`
```json
{ "song": SongRef, "action": "another_file", "replacement": null, "playlist_id": null }
```
- `another_file`: delete this file (never used again) and search again.
- `another_song`: put another song in its place (`replacement`: a Spotify or
  Deezer link, or `Artist - Title`); the old one is left out of the playlist.

### `POST /api/client/v1/search` and `/pick`
`search` takes a SongRef and returns a live Soulseek search (`query, peers,
files, results[]` with `username, filename, quality, ok, reason`). `pick`
takes `{song, username, filename}` and downloads that file. Searches are paced
(at most 34 per 220 s for the whole server): expect waits.

### `GET /api/client/v1/stats`
```json
{ "downloaded": 812, "uploaded": 1430, "uploaded_bytes": 41200000000,
  "people_served": 377, "shared_files": 9120, "shared_folders": 640, "ratio": 1.76,
  "top_shared": [{"name": "Artist – Title", "file": "…", "times": 31}],
  "top_peers": [{"user": "…", "songs": 40}], "since": "2026-12-18T…",
  "verdict": "praise",
  "mascot": { "verdict": "praise", "text": "…", "leech": null } }
```
`verdict`: `new | praise | fair | nudge | leech`. When `mascot.leech` is set,
show C-90's protest with `leech.text`; offer "Don't show again" only when
`leech.can_silence`. Report it: `POST /api/client/v1/mascot/event` with
`{"kind": "leech_seen"}` when shown, `{"kind": "leech_off"}` for "Don't show
again" (the same counter as the web UI: at most once a day across devices).

### `GET /api/client/v1/progress`
`{running, phase, step, done, total}`, for a small "syncing" indicator.
Poll at most every few seconds, only while visible.
