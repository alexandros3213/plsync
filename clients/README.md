# plsync's players

Two players for a Navidrome library that plsync fills, sharing one Rust core:

| Folder | What |
|---|---|
| `core/` | **plsync-core**: Navidrome through the (Open)Subsonic API, plsync's client API v1 (`docs/client-api.md`), a small SQLite cache (last lists, scrobbles made offline), the play queue. Every network call goes through one `Transport`, so the tests and the demo library run without a server. |
| `desktop/` | **plsync-player** for Windows: a console-style full-screen player (wgpu, WASAPI). |
| `android/` | The Android app: Kotlin, Jetpack Compose and Media3 on top of plsync-core, through UniFFI (`android/bridge`). `android/README.md` is the guide for changing it, no Rust needed. |

Both apps do what vision 9 asks of them: **save a song to one of your playlists**
(a song from a Discover playlist is then kept by plsync: it stays and joins
your library), **Keep** without saving, and **Wrong song…** (another file of
it, or another song in its place) when a download is slightly off.

## Build

Rust 1.85 or newer (`rustup`), on Windows the MSVC toolchain.

```powershell
cd clients
cargo test --workspace
cargo build --release -p plsync-player
```

The player is `target/release/plsync-player.exe` (~16 MB, nothing to install).

## The desktop player

```powershell
.\target\release\plsync-player.exe --demo
```

- **First start:** without a library it opens the built-in demo library
  (playlists, a Discover list, songs that play, Soulseek stats). Settings →
  Navidrome and Settings → plsync connect your own; plsync's app token comes from
  the web UI, Settings → Apps.
- **Keys** (F1 in the app): arrows move, Enter opens or plays, Esc goes back,
  Space plays/pauses, Tab or a right click opens the song menu (save, keep,
  wrong song), N/P next/previous, Shift+←/→ seeks, +/- volume, S/R shuffle and
  repeat, / searches, V the full-screen visualizer, T the theme, F11 or
  Alt+Enter fullscreen. A gamepad works too (A, B, Y menu, X play, LB/RB, LT/RT).
- **Exclusive audio:** in fullscreen the player takes the sound card for itself
  (WASAPI exclusive mode: no Windows mixer, bit-perfect at the file's rate).
  Settings → Audio turns it off, or on in a window too.
- **Visualizers:** spectrum, scope, ribbons, and C-90 dancing to the beat.
- **Themes:** the web UI's six dark palettes.

Flags:

| Flag | |
|---|---|
| `--demo` | the demo library, whatever is set up |
| `--fullscreen` | start in fullscreen |
| `--data <folder>` | settings and cache here (default `%APPDATA%\plsync-player`, cache under `%LOCALAPPDATA%`) |
| `--show-leech` | show C-90's anti-leech scene at once (to see it) |
| `--script "…"` | drive the app for tests: `wait 2; key right; key enter; type abc; shot a.png; quit` (keys: up, down, left, right, enter, esc, tab, space, next, prev, search, help, vis, theme…) |
| `--verbose` | more in `player.log` (in the cache folder) |
| `--play <file> [--exclusive] [--volume v] [--secs n]` | play one file without a window (tests the audio path) |

`WGPU_BACKEND=vulkan` (or `gl`, `dx12`) picks the graphics backend; DX12 is
tried first, it needs the least memory.

**Light by design:** measured on the demo library, idle, release build, DX12:
67 MB private working set (116 MB working set), 0.4 % of one CPU core. It draws
only when something moves (vsync while animating, a frame every 33 ms while
playing, 150 ms when idle, nothing when hidden). Fonts for other scripts
(Segoe UI, Microsoft YaHei, Malgun Gothic) load only when a title needs them.

## Not done yet

- MilkDrop presets (projectM) as a visualizer.
- The desktop player against a real Navidrome and real FLAC files (the demo
  library and the recorded answers in `core/tests` cover the API so far). The
  Android app has run on a phone against a real Navidrome and plsync over
  http; https is untried in both.
- For the Android app see the end of `android/README.md`.
