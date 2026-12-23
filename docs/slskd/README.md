# Your own slskd, for plsync

Since plsync 4.1, slskd is not part of plsync's `docker-compose.yml`. You run
[slskd](https://github.com/slskd/slskd) yourself, in a container of its own, and
tell plsync where it is. That keeps your Soulseek login in one place (slskd),
lets you update slskd on its own schedule, and lets several tools share it.

plsync needs three things from slskd:

| What | Where it goes in plsync |
|---|---|
| slskd's address, as the worker reaches it | `SLSKD_URL` in `.env`, or **Settings → Credentials → slskd** |
| an API key with the `readwrite` role | `SLSKD_API_KEY` in `.env`, or the same Credentials entry |
| the folder slskd downloads into (a host path) | `SLSKD_DOWNLOADS_PATH` in `.env` |

The Soulseek login is set **in slskd** (its `slskd.yml`, or its web UI under
System → Options). plsync never asks for it and never sends it anywhere.

## 1. Run slskd (this folder)

```sh
cp -r docs/slskd ~/docker/slskd && cd ~/docker/slskd
cp .env.example .env                 # PUID/PGID: the same as plsync's
mkdir -p app downloads incomplete shared
cp slskd.yml.example app/slskd.yml   # then edit the four CHANGE lines
docker compose up -d
```

Open slskd's web UI (`http://<BIND_IP>:5030`), sign in with the web login from
`slskd.yml`, and check that it says it is connected to Soulseek. Put what you
want to share back into `shared/` (sharing is expected on Soulseek, and plsync
reminds you).

The compose project is called `slskd`, so Docker makes a network called
`slskd_default`. plsync's worker joins it and reaches slskd as
`http://slskd:5030`.

## 2. Point plsync at it

In plsync's `.env`:

```sh
SLSKD_URL=http://slskd:5030
SLSKD_API_KEY=<the key from slskd.yml>
SLSKD_DOWNLOADS_PATH=/home/you/docker/slskd/downloads   # the same folder as slskd's /downloads
```

Then `docker compose up -d` in plsync's folder. **Settings → Credentials → slskd →
Test** checks the address, the key, and that plsync can write to the downloads
folder; the welcome page's checklist shows the same.

Instead of `.env`, you can enter everything under **Settings → Credentials →
slskd**: the host (`slskd`, or the server's IP), the port (**5030**: slskd's
web/API port; 50300 is the port other Soulseek users connect to), the API key and,
optionally, slskd's web username and password (with them plsync can ask slskd to
reconnect to Soulseek). They are stored encrypted and win over `.env`; **Use .env
instead** forgets them.

## slskd somewhere else

- **On the same machine, but another compose setup:** join its network instead:
  set `SLSKD_NETWORK=<its network>` in plsync's `.env`, and `SLSKD_URL` to the
  container's name.
- **On another machine:** `docker network create slskd_default` once (the
  worker expects that network), set `SLSKD_URL=http://<that machine>:5030`, and
  make slskd's downloads folder reachable from this machine at
  `SLSKD_DOWNLOADS_PATH` (e.g. an NFS or SMB mount). plsync reads finished
  downloads from that folder and moves them into your music library.

## Choosing what you share (plsync 4.3)

Soulseek works because people share. By default slskd shares whatever
`SHARED_PATH` points at (often your whole music folder). To keep some
playlists off Soulseek, let plsync curate a **share folder**:

1. In plsync, Settings → Sharing → **Use plsync's share folder** → Save. After
   the next sync (or **Refresh now**) there is a folder `.plsync-share` inside
   your music folder: hard links to every song except the ones you hide. Hard
   links take no extra space; Navidrome skips the folder.
2. In slskd's `.env`, set `SHARED_PATH` to that folder on the host, e.g.
   `SHARED_PATH=/home/you/music/.plsync-share`, and `docker compose up -d`.
3. Back in plsync, switch off **Share on Soulseek** for any playlist you want
   hidden, and choose whether Discover playlists are shared. A song in a hidden
   playlist stays hidden even if another playlist has it too.

The share folder must stay inside the music folder: Linux can't hard-link
across two mounts, even on one disk.

plsync also keeps your searches gentle (at most 34 per 220 seconds by
default, with a pause between them), so the Soulseek server never bans you
for searching too fast. Tune it under Settings → Soulseek (advanced).

## Moving from the bundled slskd (plsync 4.0 and earlier)

Your old slskd lived in plsync's `data/slskd/` and downloaded into
`data/staging/`. To keep it (its database, search history and login):

1. `docker compose down` in plsync's folder (the old file still has slskd).
2. Make the slskd folder: `mkdir -p ~/docker/slskd && cp -r docs/slskd/. ~/docker/slskd/`.
3. Move the data: `mv data/slskd ~/docker/slskd/app` and
   `mv data/staging/complete ~/docker/slskd/downloads`,
   `mv data/staging/incomplete ~/docker/slskd/incomplete`.
4. In `~/docker/slskd/app/slskd.yml` change `directories` to `/downloads` and
   `/incomplete`, and point `SHARED_PATH` in its `.env` at the folder you shared.
5. `docker compose up -d` there, then update plsync (`SLSKD_URL`,
   `SLSKD_DOWNLOADS_PATH`) and start it again.
