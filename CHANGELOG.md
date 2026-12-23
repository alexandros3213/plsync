# Changelog

## 4.4.0

- **The players can add and remove songs in every playlist:** also in the ones
  Navidrome fills from a file, which it used to put back at every scan. plsync
  now makes the change where the songs come from
  (`GET /api/client/v1/editable-playlists`, `POST /api/client/v1/playlist-edit`).
- **In plsync's own playlists** a song you add is one of your songs there and
  stays after every sync; a song you take out stays out until you add it again.
  Spotify itself is never changed. Discover and weekly playlists fill
  themselves: you can only take songs out. A song that was only in Discover is
  kept when you add it somewhere.
- **In your own `.m3u` and `.m3u8` files** only the lines of those songs change;
  paths, text format and comments stay as they are. A copy of the old file goes to
  `playlist-backups/` in plsync's data folder first (the original and the last 9
  versions of each playlist).
  When plsync moves or replaces a song later, it corrects the path in the files
  you changed this way, and it doesn't delete songs that are in them.
- **"Kept" is a list you can change:** a song you take off it stays in your
  library.
- **Weekly copies** leave out the songs you took out of the weekly playlist.
- **Songs with several artists** are now found when an app asks about them by name.
- **Actions during a sync:** what you ask for while a sync writes its last files,
  or while another action is busy, is done right after it, not after the next sync.

### The Android app, 0.2.1

A new look and most of what was missing. Playing works with Navidrome alone; changing playlists that come from files
needs plsync 4.4.0.

- **A player page in the colours of the cover:** play, pause, a time line you can drag, shuffle, repeat, the heart, the
  file's quality, and lyrics that follow the song (you can hide them, and the app remembers it). It rises from the small
  player with your finger; swipe the cover for the next song.
- **Headphones and the car start the music with the app closed:** play goes on with the last song, at the second where
  it stopped, and next starts the song after it. A list that is over starts again with its first song.
- **Shuffle starts with a random song** and keeps songs of one artist or album apart. The button is in the player, in
  every playlist and in the notification.
- **Smooth transitions:** the app listens to how a song ends and how the next one starts, and picks a fade that fits.
  Or set a fixed fade of 1 to 8 seconds, or none. Albums play without gaps.
- **Songs with 24 bits keep all of them**, on every phone and also while two songs are mixed. (0.2.0, which was never
  released, played noise on Samsung phones: their FLAC decoder promises one kind of numbers and writes another.)
- **A queue you can see and change:** move songs, take them out, "Play next" and "Add to queue" on every song.
- **Every song's menu:** add to a playlist, take it out of this one, wrong song, details, go to the artist or album.
  "Add to playlist" now lists every playlist. One that can't take a song says why.
- **Playlists as a list or a grid**, a sort button for playlists and for the songs in them, and covers everywhere.
- **Artists:** in the search results, in the library, and with a page of their own.
- **Quiet messages in the car:** while the phone is connected to your car, the apps you pick (Instagram to begin with)
  make no sound. Their messages wait in the notifications; calls always ring.
- **Android 8:** a call that only newer phones know is gone; it would have closed the app at the start.
- **Your sign-in stays on the phone:** Android's own transfer to a new phone leaves it out.
- **Seven palettes**, bigger text without broken pages, long names that aren't cut inside a word on narrow phones, and a
  layout for the phone on its side.
- **For developers:** one small file for every screen and feature, a guide (`clients/android/README.md`), design notes
  (`DESIGN.md`), tests that run on GitHub, a ready-made APK with every release, and a zip with the Rust part, so that
  the app can be changed without installing Rust.

## 4.3.1

- **Save to playlist leaves out playlists from files:** Navidrome rewrites a
  playlist it imports from a `.m3u` file on every scan, so a song saved into one
  was lost again. plsync now tells the apps which playlists come from files
  (`GET /api/client/v1/file-playlists`), and the apps also skip playlists Navidrome
  marks read-only. Save into a new playlist instead.
- **Players:** tried on a real phone (see `clients/android/README.md`): addresses
  typed as `http:host:port` work, plsync can be added later without Navidrome's
  password, the layout fits narrow screens, and a connection plsync has already
  closed is no longer reused.

## 4.3.0

- **Keep a Discover song:** save it to one of your own playlists, from the phone
  or desktop app, from the song's ⋮ menu, or from any Subsonic client (plsync
  reads your Navidrome playlists every sync). A kept song is never deleted by
  Discover's rotation, joins "Kept", and its file moves from `Discovery/` into
  your library folders.
- **Wrong songs:** ⋮ → Wrong song… searches for another file (the old one is never
  used again) or puts another song in its place (a link or "Artist - Title").
  From any Subsonic client: add the song to the Navidrome playlist
  **"plsync · wrong songs"**. Downloads that look off (length, file name) wait
  under Review → **Maybe wrong**.
- **Choose what you share:** plsync can keep a share folder of hard links for
  slskd (no extra space): hide playlists from Soulseek, and choose whether
  Discover playlists are shared (Settings → Sharing; docs/slskd).
- **Friendlier to the network:** every search waits its turn: at most 34 per
  220 s (under the server's search ban), a pause between searches, and fewer
  phrasings per song per try (Settings → Soulseek).
- **Your Soulseek stats** on Home: downloaded, shared back, people served, your
  most shared song, the ratio, and C-90's verdict. plsync keeps slskd's uploads,
  which slskd forgets.
- **C-90 has politics now:** leeching is bad for the network. If you take far
  more than you give, it goes on strike (picket sign and all), at most once a
  day; from the third time on it offers "Don't show again".
- **Apps:** app tokens (Settings → Apps) and a versioned client API
  (`/api/client/v1`, docs/client-api.md) for the coming phone and desktop players.
- **Players (preview), in `clients/`:** a shared Rust core (Navidrome, plsync's
  client API, an offline cache), a console-style Windows player (fullscreen with
  exclusive WASAPI audio, gamepad, visualizers, ~70 MB of memory) and the first
  Android app (Kotlin, Compose, Media3; tried on a phone with a real Navidrome). Both
  save to playlists, keep Discover songs and send wrong songs back. See
  `clients/README.md`.
- **Under the hood:** the share folder carries a marker file, and plsync only
  ever empties a share folder it made itself; reading your Navidrome playlists
  for kept songs skips those that did not change since the last sync; the
  "maybe wrong" check no longer flags titles that differ only by "feat." or a
  remaster note; the sync manager is split into smaller modules.
- Keeping a song moves its file from `Discovery/` into your library. Navidrome
  0.55 and newer follow the move (same song, same playlists); older versions
  give the moved file a new id, so it drops out of your playlists. Update
  Navidrome before keeping songs.
- Schema 13.

## 4.2.0

- **slskd connection form** (Settings → Credentials → slskd): host, port (5030, the
  web/API port; 50300 is for Soulseek peers), HTTPS, API key and, optionally, slskd's
  web login, so plsync can ask slskd to reconnect to Soulseek. **Save and test** checks
  the address, the key, the login, the downloads folder and the Soulseek login, and
  says what to fix. **Use .env instead** goes back to the values in `.env`.
- **slskd self-recovery:** before downloading, if slskd is not logged in to Soulseek,
  plsync waits for a state change to finish and, when slskd is stuck (e.g.
  "Disconnecting" for hours), disconnects and reconnects it (needs slskd's web login).
  If that doesn't help, the downloads wait and you are told to restart slskd.
- **Lyrics plugin 1.1:** a search box and the songs grouped by playlist (folded).
  Plugins can read the playlists (`api.playlists()`).
- **For publishing:** the GPL-3.0 `LICENSE` file, `DISCLAIMER.md` (also on the login
  page and under System info), a rewritten README (configuration, troubleshooting),
  a code of conduct and a pull request template.

## 4.1.0

- **Your own slskd:** plsync no longer brings slskd. Run it in its own container
  (`docs/slskd/`: a compose file, a `slskd.yml` example and a guide, also for moving
  from the bundled one) and give plsync its address, API key and downloads folder
  (`SLSKD_URL`, `SLSKD_API_KEY`, `SLSKD_DOWNLOADS_PATH`). The Soulseek login is set
  in slskd; plsync never sees it. Credentials → slskd → Test also checks the
  downloads folder.
- **Files say nothing about you:** downloads keep only the song's metadata (no
  comments, encoder or ripper notes, the uploader's lyrics or extra pictures, no
  plsync marker). **Library health → Clean tags** rewrites files downloaded before.
  "Upgraded to lossless" is now a playlist plsync writes itself.
- **Fast playlists:** a per-playlist switch (on for Discover playlists): MP3 320
  first, upgraded to lossless later. A song in a normal playlist too stays full quality.
- **Download a playlist as .zip** (the files plus its .m3u8), and a **seek bar** on the
  Review page's players.
- **C-90:** long texts wait for a click (an animated arrow), the tape has two sides
  (A: tips and status, B: jokes and sharing), it rides a cassette deck while syncing,
  loves some songs that arrive, reminds you of unread Soulseek messages in slskd, and
  has a "P2P wisdom" button on Home.
- **UI plugins** (`static/ui.js`): plugins can add something to every page. New:
  **Disc, the CD mascot** (`plugins/cd-mascot`), a **plugin template**
  (`plugins/my-plugin`) and the **developer guide**, both downloadable from the
  Plugins page.
- **UI fixes:** centred ⋮ buttons, the real version and logo in the dock, "Sync all"
  moved to the Playlists page, one song count per playlist (with "of N listed"),
  warnings shown as warnings, a key for the progress bars, placeholder covers, a
  sticky songs-table header, quality shown for your own files, consistent words
  ("songs", "Sync all", "Stopped trying") and dates, weekly copies named
  "(week of Nov 16, 2026)", tidier Settings chips and profiles, the peer list folded
  away, no page content showing through the top bar, accessibility labels and
  24 px targets.
- README: a disclaimer (no piracy endorsed, no liability) and "AI assisted in
  building this project".

## 4.0.0

First public release (as **plsync**; earlier versions were private).

- **Name and licence:** plsync, GPL-3.0-or-later. Version 4.0.0.
- **Per-song control:** a ⋮ menu on every song: play, search again for another
  version, use your own file, delete, never include in this playlist; your own search
  names; songs that aren't on Spotify.
- **Running unattended:** stop after the current song, nightly backups, a minimum
  free disk space, phone notifications (ntfy, Discord, Telegram), a deploy script.
- **C-90:** the mascot talks (typed text with its own tape voice), explains every (?)
  help button, and has lore; more motion in the UI.
- **Audio checks:** spectrum check for lossless files made from MP3, AcoustID
  fingerprints, a reputation score per Soulseek peer, Deezer as a metadata source.
- **Deezer playlists**, **live updates** (server-sent events), the **phone app** (PWA)
  and a **login page** (cookie, 90 days).
- **Plugins** (`data/worker/plugins/`) and a **lyrics plugin** (LRCLIB, timing fitted
  to your file, `.lrc` and tags).
- **Discover:** sister mixes, Release Radar, full albums, playlist changelog and
  "never forget".
- **Navidrome:** smart playlists (.nsp) and star/rating rules (Kept, 1★ drops).
- **Library tools:** manual Soulseek search, quick-drop Inbox (Spotify, Deezer,
  Bandcamp, "Artist - Title"), whole-album matching, Library health with a 7-day trash.
- **Mixtapes** (.zip, original/Opus/MP3) and a local **Wrapped**.
- **Your own slskd** (address and API key under Credentials) and a first-run checklist.

## 3.x and earlier (private)

- 3.1: queue and live popup, WAV support, log export, login checks, Discover Weekly,
  pixel fonts, sounds, the cassette mascot, settings profiles.
- 3.0: MusicBrainz metadata, Discover, review of near matches, polish.
- 2.x: your own library first, the review page, quality fallback and upgrades, the
  settings UI, the encrypted vault, the dashboard.
- 1.0: playlists from public Spotify pages to Navidrome through slskd.
