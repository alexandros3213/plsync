# plsync

![Licence: GPL-3.0-or-later](https://img.shields.io/badge/licence-GPL--3.0--or--later-blue)
![Python 3.12](https://img.shields.io/badge/python-3.12-informational)
![Docker: arm64 and amd64](https://img.shields.io/badge/docker-arm64%20%7C%20amd64-informational)

**Keep public Spotify and Deezer playlists as real files in your own music library.**

plsync reads a public playlist (no account, no API key), finds each song on the
Soulseek network through your own [slskd](https://github.com/slskd/slskd) in the
quality you choose, checks the file, tags it, files it into your library and writes
a playlist that [Navidrome](https://www.navidrome.org/) (or any player) picks up. It
keeps doing that: songs added to the playlist arrive, songs removed go (with safety
rules), and lower-quality copies are replaced when a better one turns up.

It runs as two small Docker containers on a home server (a Raspberry Pi 5 is
plenty), next to your slskd, and has a web UI that also installs as an app on your
phone.

> [!IMPORTANT]
> **Use it lawfully. You alone are responsible for how you use plsync.** It is a
> tool for keeping music you are entitled to have: releases you bought, own on
> physical media, or that are freely licensed. Whether downloading a particular file
> is allowed depends on where you live and on the music. plsync does **not** endorse
> piracy, comes **without any warranty**, and its author is **not liable** for any
> damage or misuse. Read the full [DISCLAIMER](DISCLAIMER.md) and
> [docs/legal-checklist.md](docs/legal-checklist.md) before you use it.

## Contents

[What it does](#what-it-does) · [How it works](#how-it-works) ·
[Requirements](#requirements) · [Install](#install) · [Configuration](#configuration) ·
[Phone app](#on-your-phone) · [Updating](#updating) · [Backups](#backups) ·
[Plugins](#plugins) · [Troubleshooting](#troubleshooting) · [FAQ](#faq) ·
[Development](#development) · [Disclaimer](#disclaimer) · [Licence](#licence)

## What it does

- **Playlists:** public Spotify playlists (also over 100 songs) and public Deezer
  playlists, read on a schedule. A read that would remove a large part of a playlist
  is held back until you confirm it. Weekly playlists (Discover Weekly) can be kept
  week by week, as "Discover Weekly (week of Nov 16, 2026)".
- **Quality:** FLAC/WAV/MP3 rules, bit depth and sample rate, a fallback to lower
  quality after N tries (upgraded later), and checks on every download: length,
  format, a spectrum check that spots "lossless" files made from MP3, optional
  AcoustID fingerprints, and a reputation score per Soulseek peer.
- **Fast playlists:** a switch per playlist (on by default for Discover playlists):
  MP3 320 first, replaced by lossless later. A song that is also in a normal
  playlist keeps full quality.
- **Your own files first:** songs you already have (found by tags or file names, or
  through Navidrome) are used instead of downloading them again. plsync never
  changes your own files.
- **Clean metadata:** downloads carry only the song's metadata (title, artists,
  album, numbers, year, cover, Spotify and MusicBrainz IDs). Comments, encoder or
  ripper notes, the uploader's lyrics and extra pictures are removed, so a file says
  nothing about where it came from. **Library health → Clean tags** does the same for
  older downloads.
- **Metadata:** album, track and disc number, year and cover from MusicBrainz, then
  Deezer, then the public Spotify pages.
- **Review:** songs that weren't found, near matches to listen to (with a seek bar)
  and decide, and files at lower quality, each with what you can do about it: your
  own search names, a manual Soulseek search that shows every file, or your own file.
- **Discover:** suggestions from what you play in Navidrome and what's in your
  playlists, delivered as a playlist; sister mixes of one playlist (deep cuts, same
  era, new artists only); Release Radar for new albums by artists you play; full
  albums with one click.
- **Navidrome:** smart playlists plsync keeps current (unplayed discoveries, upgraded
  to lossless, played a lot but in no playlist); 5★ keeps a Discover song for good,
  1★ drops it.
- **Library tools:** a quick-drop Inbox (paste links or "Artist - Title"), Library
  health (formats, suspected fakes, duplicates, leftovers, with a 7-day trash, Clean
  tags), **download a playlist as .zip** (the files plus its .m3u8), mixtape export
  (Opus/MP3), and a local "Wrapped".
- **C-90, the mascot:** a pixel-art cassette that explains every (?) button, shows
  how the sync is going (it rides a cassette deck while syncing), has two sides (A:
  tips, B: jokes and sharing etiquette), reminds you of unread Soulseek messages,
  and can be tucked away or silenced (Theme → Snark: Off).
- **Plugins:** drop a folder into `data/worker/plugins/`. Two come with plsync:
  **Lyrics** (from LRCLIB, timed to your file, as `.lrc` and in the tags, with a
  per-playlist list and a timing editor) and **Disc, the CD mascot** (a second
  mascot on wide screens). A template and a [developer guide](docs/plugins.md) are
  downloadable from the Plugins page.
- **Running unattended:** live progress, phone notifications (ntfy, Discord,
  Telegram), nightly database backups, a minimum free disk space, a clean stop after
  the current song.

## How it works

```mermaid
flowchart LR
  SP[Spotify / Deezer<br>public playlist] -->|read| W[plsync worker]
  W -->|search, download<br>API key| S[your slskd] --> SN[(Soulseek)]
  S -->|downloads folder| W
  W -->|check, tag, file| M[(Music folder)]
  W -->|.m3u8 + .nsp, rescan| N[Navidrome]
  N --- M
  W -->|album, year, cover| MB[MusicBrainz / Deezer]
  U[You: web UI / phone app] --> W
```

plsync's own containers are `worker` (plsync and its UI) and `browser` (a headless
browser for Spotify playlists over 100 songs). **slskd runs in its own container,
set up by you** ([docs/slskd](docs/slskd/README.md)); plsync talks to it over its
HTTP API and picks finished downloads up from its downloads folder. Navidrome runs
separately and shares the music folder.

## Requirements

- Docker with Compose v2, on Linux (arm64 or amd64; tested on a Raspberry Pi 5) or
  Docker Desktop.
- [slskd](https://github.com/slskd/slskd), in a container of its own, with a
  Soulseek account (free; any name) set in slskd. Forwarding TCP port **50300** on
  your router helps other Soulseek users reach you. [docs/slskd](docs/slskd/README.md)
  has a ready compose file and a guide.
- A music folder (Navidrome reads it, plsync writes into it).
- Navidrome is optional but recommended (rescans, stars, play counts, smart playlists).

## Install

**1. slskd first**, in its own folder and container
([docs/slskd/README.md](docs/slskd/README.md)): copy `docs/slskd/`, fill in
`slskd.yml` (your Soulseek login, a web login, an API key for plsync) and run
`docker compose up -d` there.

**2. Then plsync:**

```sh
git clone https://github.com/alexandros3213/plsync.git && cd plsync
cp .env.example .env          # set MUSIC_PATH, WEB_AUTH_TOKEN, BIND_IP and your slskd
                              # (SLSKD_URL, SLSKD_API_KEY, SLSKD_DOWNLOADS_PATH)
sh scripts/init-dirs.sh       # folders and secrets/master.key
docker compose up -d --build
```

**3. Open `http://<BIND_IP>:8080`** and sign in with `WEB_AUTH_TOKEN`. The welcome
page lists what is still needed:

- **Settings → Credentials → slskd:** the host (its container name, e.g. `slskd`, or
  the server's IP), the port (**5030**, slskd's web/API port), the API key and,
  optionally, slskd's web login. **Save and test** checks every step: the address,
  the key, the login, the downloads folder and whether slskd is logged in to
  Soulseek.
- **Credentials → Navidrome:** an admin login, so plsync can ask for a rescan.
- Paste a playlist link. The first sync starts right away.

Logins are stored encrypted with `secrets/master.key`. **Back that key up somewhere
else.**

Navidrome picks up plsync's playlists with `ND_PLAYLISTSPATH=.` and
`ND_AUTOIMPORTPLAYLISTS=true` in Navidrome's own configuration.

## Configuration

Everything under Library, Matching and Sync can be changed in the UI (Settings),
which wins over `.env`. The main `.env` values ([.env.example](.env.example) has
them all, with notes):

| Variable | What |
|---|---|
| `PUID`, `PGID` | the user and group the containers run as (the same as slskd's) |
| `MUSIC_PATH` | your music folder |
| `WEB_AUTH_TOKEN` | the sign-in token (16+ characters; `openssl rand -hex 24`) |
| `BIND_IP`, `WEB_PORT` | where the UI listens (`127.0.0.1` = this machine only) |
| `SLSKD_URL`, `SLSKD_API_KEY` | your slskd (or enter them under Credentials) |
| `SLSKD_WEB_USER`, `SLSKD_WEB_PASSWORD` | optional: slskd's web login |
| `SLSKD_DOWNLOADS_PATH` | the host folder slskd downloads into (required) |
| `SLSKD_NETWORK` | slskd's Docker network (default `slskd_default`) |
| `SYNC_INTERVAL_HOURS` | how often playlists are read |
| `DELETE_REMOVED` | delete files plsync downloaded when a song leaves all playlists |
| `PLSYNC_PLUGINS=off` | list plugins but load none (if one keeps plsync from starting) |

## On your phone

**To listen (Android):** plsync has its own player for your Navidrome library. It
puts songs into playlists and takes them out, keeps discoveries, reports wrong
songs, shows lyrics, and joins songs smoothly. Download
`plsync-player-….apk` from the newest release, or read
[clients/android](clients/android/README.md), also if you want to change it: you
need Android Studio, no server. There is a [player for Windows](clients/README.md) too.

![The Android app: Home, a playlist, the player and lyrics](assets/screenshots/android.webp)

**To look after plsync:** its page installs as an app (Android and iPhone) from an `https://` address. With
Tailscale: switch on HTTPS certificates in the Tailscale admin console, then on the
server run `tailscale serve --bg --https=443 http://<BIND_IP>:8080`, open
`https://<server>.<tailnet>.ts.net` on the phone, sign in, and use **Install** (theme
panel or Ctrl K). The sign-in lasts 90 days per device.

## Updating

On the server: `git pull && docker compose up -d --build`. The database upgrades
itself. Read the [CHANGELOG](CHANGELOG.md) first: 4.1 moved slskd out of plsync's
compose file ([how to move it](docs/slskd/README.md#moving-from-the-bundled-slskd-plsync-40-and-earlier)).

From another computer, `scripts/deploy.sh` does it over SSH: it warns about files
changed on the server, backs up the database and code, lets a running sync finish
its song, copies the code, rebuilds and checks `/health`
(`cp scripts/deploy.env.example deploy.env` once).

## Backups

A copy of the database is made every night (`data/worker/backups/`, 7 kept;
**Settings → Profiles & backup** to download one or make one now). Keep
`secrets/master.key` and `.env` safe as well; the music itself is just files.

## Plugins

A plugin is a folder with a `plugin.json` and a `plugin.py`, copied into
`data/worker/plugins/` and switched on under **Plugins**. It can react to events
(a song arrived, a sync finished), run on a timer, answer its own routes, show a
panel on its card, and add something to every page (`static/ui.js`).

```sh
cp -r plugins/lyrics data/worker/plugins/      # then Plugins → Look for new plugins → switch it on
cp -r plugins/cd-mascot data/worker/plugins/
```

**A plugin is trusted code** that runs inside plsync with full access: only install
plugins you have read or whose author you trust. Writing one:
[docs/plugins.md](docs/plugins.md) and the template in [plugins/my-plugin](plugins/my-plugin).

## Troubleshooting

| Problem | What to check |
|---|---|
| Credentials → slskd says "nothing answers" | slskd is running; the host is its container name **and** both are on the same Docker network (`SLSKD_NETWORK`), or use the server's IP; the port is slskd's **web** port (5030), not 50300 |
| "the API key is not valid" | the key in `slskd.yml` under `web.authentication.api_keys`, role `readwrite`; restart slskd after editing it |
| "downloads folder is not mounted" / "can't write" | `SLSKD_DOWNLOADS_PATH` is the folder slskd downloads into, and slskd and plsync run with the same `PUID`/`PGID` |
| Downloads wait: "slskd is not logged in to Soulseek" | the Soulseek account in slskd (its web UI → System → Options) and the server's internet connection. With slskd's web login, plsync reconnects slskd by itself, even when it is stuck; if it still says so, restart slskd (`docker compose restart slskd` in its folder) |
| A playlist says "Warning: got 100 of 274" | Spotify cut the list short; the `browser` container reads long playlists, so check it is running |
| plsync doesn't start after a plugin | set `PLSYNC_PLUGINS=off` in `.env`, restart, switch the plugin off |
| Anything else | **Logs** in the UI (download them for a bug report), or `docker compose logs worker` |

## FAQ

**Does it use the Spotify API?** No. It reads the public playlist and track pages,
like a browser. That can break when Spotify changes its pages; plsync notices,
changes nothing and tells you.

**Will it delete my music?** Only files it downloaded itself, only when a song leaves
all its playlists, only if `DELETE_REMOVED=true`, and never songs you starred in
Navidrome. Your own files are never touched.

**A song isn't found.** Review → Not found shows why. Try your own search names
("Artist - Title" the way it's spelled on Soulseek), search manually, or give it your
own file.

**Can I run it without Navidrome?** Yes: the files and `.m3u8` playlists work in any
player. Stars, play counts and smart playlists need Navidrome.

**Does plsync share my music?** No; slskd does, from the folder you configure in
slskd. Sharing back is expected etiquette on Soulseek: share what you have the right
to share.

## Development

```sh
pip install -r requirements-dev.txt
python -m pytest                 # the tests (no network needed)
python scripts/dev_ui.py         # the real UI on made-up data at http://127.0.0.1:8765
python scripts/scan_private.py   # before publishing: no personal data, no secrets
```

See [CONTRIBUTING.md](CONTRIBUTING.md), [docs/architecture.md](docs/architecture.md),
[docs/plugins.md](docs/plugins.md) and the [code of conduct](CODE_OF_CONDUCT.md).
Security problems: [SECURITY.md](SECURITY.md).

## Disclaimer

plsync is provided **"as is", without warranty of any kind**. The author and
contributors are **not liable** for any claim, damage, loss or legal consequence
arising from its use or misuse. **You alone are responsible** for how you use it,
for what you download and share, and for following the law where you live and the
terms of the services it talks to. plsync does **not** endorse, encourage or support
piracy or any other infringement of copyright.

plsync is an independent project, not affiliated with or endorsed by Spotify,
Deezer, Soulseek, slskd, Navidrome or any other service named here; their names are
trademarks of their owners. The full text: [DISCLAIMER.md](DISCLAIMER.md).

## Licence

plsync is free software: you can redistribute it and/or modify it under the terms of
the [GNU General Public License](LICENSE) as published by the Free Software
Foundation, version 3 or (at your option) any later version.

## Credits

AI assisted in building this project.

- [slskd](https://github.com/slskd/slskd) and the Soulseek network
- [Navidrome](https://www.navidrome.org/)
- [MusicBrainz](https://musicbrainz.org/) and the Cover Art Archive,
  [Deezer's public API](https://developers.deezer.com/), [LRCLIB](https://lrclib.net/),
  [AcoustID](https://acoustid.org/)
- Libraries: FastAPI, httpx, mutagen, rapidfuzz, numpy, APScheduler, Beautiful Soup,
  cryptography, Playwright
- Icons: [Lucide](https://lucide.dev/) (ISC); in the Android app
  [Material Symbols](https://fonts.google.com/icons) (Apache 2.0). Fonts: Geist Mono,
  Departure Mono, Silkscreen, Press Start 2P and
  [Commissioner](https://github.com/kosbarts/Commissioner) (SIL Open Font License 1.1)
