# Writing a plsync plugin

A plugin adds a feature to plsync: lyrics, extra tags, a notification, a report.
It is a folder with a `plugin.json` and a `plugin.py`, copied into
`data/worker/plugins/` on the server. The **Plugins** page lists it; you switch
it on there.

> **A plugin is trusted code.** It runs inside the plsync worker as ordinary
> Python, with no sandbox. The permissions in `plugin.json` are enforced by the
> plugin API's own helpers (network, music files) and shown on the Plugins page,
> but nothing stops plugin code from going around them. Only install plugins
> you have read or whose author you trust.

Three examples come with plsync:

- [`plugins/my-plugin/`](../plugins/my-plugin/): the **template**, a small working
  plugin with every part (settings, an event, a timer, a route, a panel and a
  `ui.js`). Start here. The Plugins page has a **Plugin template (.zip)**
  button, and a **Developer guide (.md)** button for this file.
- [`plugins/lyrics/`](../plugins/lyrics/): a real plugin that uses the network,
  reads audio and writes lyrics.
- [`plugins/cd-mascot/`](../plugins/cd-mascot/): a UI plugin, a second mascot
  that lives on every page (see [A plugin on every page](#a-plugin-on-every-page-staticuijs)).

## Your first plugin, step by step

1. Download the template from the Plugins page (or copy `plugins/my-plugin/`),
   unzip it and rename the folder **and** `"id"` in `plugin.json` to your
   plugin's id, e.g. `play-counter`.
2. Edit `plugin.json`: name, description, the permissions you need (start with
   none) and your settings.
3. Edit `plugin.py`: keep `register(api)`, change the hooks. Each one is a
   plain function; print-debug with `api.log(...)` (shown on the plugin's card).
4. Copy the folder to `data/worker/plugins/` on the server, open **Plugins**,
   press **Look for new plugins** and switch it on. Problems in `plugin.json`
   are listed on its card; errors in your code show in its log with the file
   and line.
5. Change something, copy again, switch the plugin off and on: that reloads it.

Working on your computer instead: `python scripts/dev_ui.py` runs the real UI
on made-up data; put your folder in the `data/plugins/` folder it prints.

## Installing one

1. Copy the folder: `cp -r plugins/lyrics data/worker/plugins/` (the folder name
   must equal the plugin's `id`).
2. In plsync open **Plugins** (Ctrl K → Plugins, or Settings → Plugins ↗), press
   **Look for new plugins**, and switch it on.
3. To update it, copy the new folder over the old one and switch the plugin off
   and on again (that reloads its code).

If a plugin keeps plsync from starting, set `PLSYNC_PLUGINS=off` in `.env`:
plugins are then listed but none is loaded.

## The folder

```
my-plugin/
  plugin.json        what it is, what it may touch, its settings
  plugin.py          register(api)
  *.py               more modules, imported with "from . import helper"
  static/panel.js    optional: a panel shown on the Plugins page
  static/ui.js       optional: something on every page (a mascot, a widget)
  static/*           other files for the two above (images, JSON), served as is
```

## plugin.json

```json
{
  "id": "my-plugin",
  "name": "My plugin",
  "version": "1.0.0",
  "author": "you",
  "description": "One or two sentences for the Plugins page.",
  "homepage": "https://example.org",
  "api_version": 1,
  "permissions": {
    "network": ["example.org"],
    "music": "read"
  },
  "settings": [
    { "key": "enabled_thing", "type": "bool", "label": "Do the thing", "default": true, "help": "Shown under the label." },
    { "key": "per_hour", "type": "int", "label": "How many per hour", "default": 10, "min": 0, "max": 100 },
    { "key": "ratio", "type": "float", "label": "Ratio", "default": 1.5, "min": 1, "max": 5 },
    { "key": "name", "type": "text", "label": "Name", "default": "" },
    { "key": "mode", "type": "choice", "label": "Mode", "choices": ["a", "b"], "labels": ["Mode A", "Mode B"], "default": "a" }
  ]
}
```

- `id`: 1-40 lower-case letters, digits, `-` or `_`; the folder's name.
- `api_version`: the plugin API it was written for. This plsync provides **1**.
- `permissions.network`: host names the plugin may connect to (sub-domains
  included). Empty: no internet.
- `permissions.music`: `none`, `read` (list songs, read their audio) or `write`
  (also write tags and `.lrc` files). Writing only ever touches files plsync
  downloaded, **never the user's own files**.
- `settings`: shown on the Plugins page; values are checked against the type,
  `min`/`max` and `choices`.

Problems in `plugin.json` are all listed on the plugin's card.

## plugin.py

```python
def register(api):
    @api.on("track_installed")
    def new_song(song, **_):
        api.log(f"new: {song['artist']} – {song['title']}")

    @api.every(60)
    def hourly():
        ...

    @api.route("status")
    def status(query, body):
        return {"songs_seen": api.get("seen", 0)}
```

`register(api)` runs when the plugin is switched on (and at every start of
plsync while it is on). Do the work in the hooks, not in `register`.

### Events: `@api.on(name)`

Handlers get keyword arguments. Always accept `**_`, so a field added in a later
plsync doesn't break your plugin.

| Event | Arguments |
|---|---|
| `sync_started` | `run_id`, `trigger` (`manual`, `scheduled`, …) |
| `track_installed` | `song`: a song got a new or replaced file (download, upgrade, your accepted near match, a file you gave) |
| `sync_finished` | `run_id`, `status` (`ok`, `cancelled`, `error`), `summary`, `report` (counts) |
| `settings_changed` | `settings`: the plugin's new settings |

A **song** is a dict: `id`, `artists`, `artist`, `title`, `album`,
`duration_ms`, `isrc`, `status`, `file_path` (inside the music folder), `path`
(absolute), `managed` (True when plsync downloaded the file: only those may be
written).

### Timers: `@api.every(minutes)`

At least 5 minutes. The first call comes one interval after the plugin starts.

### Routes: `@api.route(path, methods=("GET",))`

Answers `/api/plugins/<id>/r/<path>` (login required). The function gets
`query` (a dict of strings) and `body` (the JSON body, or None) and returns
anything JSON can encode. `raise api.Error(409, "message")` answers with that
status. Paths: lower-case letters, digits, `_ - /`.

### How plugin code runs

- All events and timers of all plugins run **one at a time on one "plugins"
  thread**. A slow plugin never holds up a sync, and you don't need locks
  between your own handlers.
- Routes answer web requests directly, on other threads. Keep them quick; for
  slow work call `api.run_later(fn, *args)` and return at once.
- An exception is caught, written to the plugin's log with your file and line,
  and counted. **After 5 errors in a row plsync switches the plugin off** and
  shows why on its card; switching it on again starts the count over.

### The api object

| | |
|---|---|
| `api.version` | 1 |
| `api.id`, `api.manifest` | the plugin's id and its parsed plugin.json |
| `api.settings`, `api.setting(key)` | current setting values |
| `api.get(key, default)`, `api.put(key, value)`, `api.delete(key)` | the plugin's own storage (JSON values, up to 1 MB each), kept in plsync's database and its backups |
| `api.items(prefix)`, `api.keys(prefix)` | stored entries whose key starts with `prefix` |
| `api.log(message, level="info")` | a line in the plugin's log (`info`, `warning`, `error`) |
| `api.data_dir` | a folder of the plugin's own, for caches and files |
| `api.http` | an [httpx](https://www.python-httpx.org/) client limited to `permissions.network`: `get`, `post`, `request`. Generic User-Agent, no personal data |
| `api.songs(limit, offset)`, `api.song(id)` | songs with a file (needs `music: read`) |
| `api.playlists()` | the playlists: `id`, `name`, `kind`, `song_ids` in order (needs `music: read`; plsync 4.2+, so check `hasattr(api, "playlists")` if your plugin should run on older versions) |
| `api.decode(song, rate=11025)` | the audio as mono float32 numpy samples, or None (uses ffmpeg) |
| `api.write_tags(song, {"NAME": "value"})` | FLAC: Vorbis comments; MP3: TXXX frames; `None` removes (needs `music: write`) |
| `api.write_lyrics(song, lrc=..., plain=..., synced=[(seconds, text)])` | FLAC `LYRICS`; MP3 `USLT` (+ `SYLT` when `synced` is given) |
| `api.write_sidecar(song, ".lrc", text)`, `api.remove_sidecar(song, ".lrc")` | a file next to the song. plsync moves and deletes it with the song. Only `.lrc` for now |
| `api.run_later(fn, *args)` | run `fn` soon on the plugins thread |
| `api.Error(status, message)` | raise it from a route |

**Files carry the song's metadata only.** Since plsync 4.1 a file plsync
downloaded holds nothing about where it came from or who had it: title,
artists, album, numbers, year, cover, Spotify and MusicBrainz IDs, and lyrics.
Plugins keep to that: `write_tags` is for facts about the song (BPM, key, mood,
ISRC, a genre), never the user's name, paths, dates of download, plsync's or
your plugin's name, or anything from Soulseek.

Lyrics written with `write_lyrics` are remembered as yours and kept when
plsync rewrites the file's other tags; lyrics that came inside a download are
removed. Tags written with `write_tags` are replaced when plsync re-tags the
file (new metadata, a move): write them again from `track_installed` or a
timer if you need them to stay.

## static/panel.js

An ES module shown inside the plugin's card while it is on:

```js
export default function mount(el, ctx) {
  ctx.call("status").then((r) => { el.textContent = `${r.songs_seen} songs seen`; });
  return () => { /* optional: clean up when the page closes */ };
}
```

`ctx` has `id`, `call(path, {method, body})` (your routes; returns the JSON),
`audioUrl(songId)` (the song's file, for an `<audio>` element), and the UI
helpers `esc`, `icon`, `toast`, `fmtDur`. Use the page's CSS variables
(`var(--foreground)`, `var(--border)`, …) so the panel follows the theme. Other
files in `static/` are served at `/api/plugins/<id>/static/<file>`.

## A plugin on every page: static/ui.js

A plugin can add something to the whole app, not only to its card: a second
mascot, a small widget, a sound. When the plugin is on, plsync imports
`static/ui.js` once when the app opens and calls its default export:

```js
export default async function start(host) {
  const el = document.createElement("button");
  el.textContent = "♪";
  el.style.cssText = "position:fixed;right:16px;top:80px";
  el.onclick = () => host.c90.say("My plugin says hi!");
  host.layer.append(el);
  const off = host.on("song", (s) => host.toast(`New: ${s.artist} – ${s.title}`));
  return () => { off(); el.remove(); };   // called when the plugin is switched off
}
```

| `host.` | |
|---|---|
| `id`, `name`, `version`, `settings` | the plugin and its current setting values |
| `layer` | a `<div>` of the plugin's own in a fixed layer over the page. The layer lets clicks through; elements you put in it receive them |
| `asset(path)` | the URL of a file in your `static/` folder |
| `on(event, fn)` | `progress` (the sync's live progress), `sync_started`, `sync_finished`, `song` (`{artist, title}`: a download that just arrived), `c90said` (`{text}`: what the C-90 mascot just said). Returns a function that stops listening |
| `c90.say(text)`, `c90.side()`, `c90.mood()` | talk to C-90 (it stays quiet while tucked away or with Snark Off); which side of the tape is up (`A` tips, `B` jokes); its mood (`idle`, `syncing`, `error`, …) |
| `call(path, {method, body})` | your plugin's routes |
| `motion()` | the theme's motion level: `full`, `default` or `reduced` (keep still for `reduced`) |
| `esc(text)`, `toast(text, kind)` | escape text for HTML; show a toast |

Switching the plugin off on the Plugins page calls your cleanup and removes the
layer at once; switching it on loads it again. Keep it light: the code runs on
every page, on phones too. Use the theme's CSS variables (`var(--card)`,
`var(--border)`, `var(--primary)`) so it follows the theme, and hide it on
narrow screens if it needs room.

### Walkthrough: Disc, the CD mascot (`plugins/cd-mascot/`)

- `plugin.json` has no network and no music access, and three settings (size,
  "talk with C-90", how often to chat). `plugin.py` only logs; everything else
  is in the browser.
- The sprites are pixel art made in Aseprite from `assets/aseprite/cd_mascot_src.py`
  (`cd.png` with rows idle, spin, talk, happy; `player.png`; `tower.png`), each
  with a JSON file giving the frame size and rows. `ui.js` steps through a row
  with CSS `steps()`, the same way C-90 is animated.
- `start(host)` builds the scene in `host.layer`: the tower, the tall glass
  six-disc player and Disc, sized from the JSON (2x on very wide screens, 1x on
  wide ones, hidden on narrow ones).
- `host.on("sync_started")` moves Disc into the player's free slot with a CSS
  transition and plays the spin row; `sync_finished` brings it back to the
  tower, happy.
- `host.on("c90said")` lets Disc answer C-90 now and then (with a cooldown), and
  a timer starts a little chat: Disc says an opener from `lines.json`, then
  `host.c90.say(...)` makes C-90 answer.
- The cleanup function removes its listeners, timers, style and elements.

## Versions

`api_version` 1 is what this document describes. A later plsync that changes
the API in a way that breaks plugins will provide a new version number and keep
loading version 1 plugins for as long as it reasonably can.
