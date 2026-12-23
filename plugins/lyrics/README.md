# Lyrics (plsync plugin)

Finds lyrics for the songs plsync downloads, fits their timing to your file,
and saves them where Navidrome and its apps look for them.

- **Source:** [LRCLIB](https://lrclib.net), a free and open lyrics database (no
  account, no key). It is asked with the song's artist, title, album and length;
  nothing else is sent.
- **Timing:** lyrics on LRCLIB are timed against some release of the song. The
  plugin listens for where the singing starts in *your* file and shifts or
  stretches the timing to match. When it isn't sure, it times the lyrics by the
  song length only and marks the song **Needs check**.
- **Saved as:** `Song.lrc` next to `Song.flac`, and inside the file (FLAC:
  `LYRICS`; MP3: `USLT` and `SYLT`). plsync moves and deletes the `.lrc` file
  together with the song. Your own files are never changed.

## Install

```sh
cp -r plugins/lyrics data/worker/plugins/
```

Then in plsync: **Plugins → Look for new plugins**, and switch **Lyrics** on.
New downloads get lyrics right away; songs already in the library are looked up
30 per hour (a setting).

## Fixing the timing

On the Plugins page the plugin lists every song with its lyrics state. **Open**
a song: it plays with the current line highlighted. Move the lyrics with
**Shift** (±0.1 s) and **Stretch** (±0.1 %), click a line to jump there, then
**Save timing**. That writes the `.lrc` file and the tag again and marks the song
"checked by you".

## Settings

| Setting | Default | |
|---|---|---|
| Look up lyrics for new songs | on | right after each download |
| Songs already in the library, per hour | 30 | 0 = only new songs |
| Save a .lrc file next to the song | on | |
| Save the lyrics inside the file | on | |
| Fit the timing to the file | on | off = trust LRCLIB's timing (scaled by length) |
| How sure the fit must be | 2.5 | below it: "Needs check" |

## Licence

Part of plsync (GPL-3.0). The lyrics themselves belong to their writers: keep
them for your own listening.
