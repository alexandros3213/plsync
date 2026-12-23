# plsync for Android

Plays the music on your Navidrome server and looks after it with plsync: put a song into a playlist or take it out,
keep a discovery, swap a file that is the wrong song.

![Home, a playlist, the player in the colours of the cover, and lyrics](../../assets/screenshots/android.webp)

- **Playing:** goes on where you stopped, also from a headphone or car button while the app is closed. Shuffle starts
  at a random song. Songs flow into each other (Smart, a plain fade, or off); albums play without gaps.
- **Player:** colours from the cover, time line, lyrics that follow the song, a queue you can reorder.
- **Library:** playlists, albums, artists and loved songs, sorted your way, as a grid or a list. Search finds songs,
  artists, albums and playlists.
- **In the car:** the apps you pick make no sound while the phone is connected to your car. Calls always ring.
- **Notification and lock screen:** cover, time line, shuffle and heart.

It needs Android 8 or newer. Without a server it opens a demo library, with songs you can play.

## Install it

Download `plsync-player-….apk` from the newest release on your phone, open it, and allow your browser to install apps
when Android asks. Then open **Settings** (the gear on Home) and enter your server. The app token for plsync comes from
plsync's own page, under Settings and then Apps.

**In the car:** Settings → In the car → *Quiet messages in the car*. The app asks for two permissions: Bluetooth, to
notice your car, and access to notifications, to keep the chosen apps quiet. Because the app doesn't come from a
store, Android may first call the second one "restricted": the settings page says what to tap.

## Change something in ten minutes

You need [Android Studio](https://developer.android.com/studio) (2025.2 or newer). No Rust, no server.

1. Get the code (`git clone`, or your fork).
2. Download `plsync-bridge.zip` from the newest release (or from the artifacts of the newest *android* run under
   Actions) and unzip it in `clients/android/bridge`. There is now a folder `clients/android/bridge/prebuilt`.
3. Open the folder `clients/android` in Android Studio and press **Run**.
   The first time takes a few minutes: Gradle fetches the libraries, and Java 21 if your computer doesn't have it.

The app starts with the demo library: 128 invented songs, playlists you can edit, lyrics, and a pretend plsync.
Nothing you do there reaches a server.

Change a text or a colour, press Run again, and you are developing. `prebuilt` is ignored by git; delete it if you
want to build the Rust part yourself (below), and download it again when the build says that something in
`org.plsync.core` is missing: then the Rust part has changed.

## How it is put together

```
   ui/            what you see: one folder per screen, one file per part
    │
    ├── data/     what the app knows: library, search, lyrics, hearts, settings
    │     │
    │     └── bridge/ ── clients/core      Rust: talks to Navidrome and plsync, keeps the saved copy
    │
    ├── playback/ the player, the queue, the notification, headphone buttons
    │     │
    │     └── transitions/                 how one song turns into the next (its own module, no Android in it)
    │
    └── car/      quiet messages in the car
```

`AppGraph.kt` makes one of each and connects them. There is no dependency injection library: read that file and you
have seen how everything hangs together. A screen gets it with `LocalGraph.current`.

| Folder (in `app/src/main/java/org/plsync/player/`) | What is in it |
|---|---|
| `ui/home`, `library`, `search`, `soulseek`, `settings`, `artist` | the screens |
| `ui/songs` | playlist, album and loved songs: one list page, three headers |
| `ui/player` | the player: mini bar, full screen, lyrics, queue |
| `ui/song` | the sheets of a song: menu, add to playlist, wrong song, details |
| `ui/components` | buttons, rows, covers, sheets, empty and error pages, icons |
| `ui/theme` | colours, text sizes, the colours of a cover |
| `ui/Routes.kt`, `Pages.kt`, `Navigator.kt` | every page there is, and going from one to the next |
| `data` | `Shelf.kt` is the idea behind it: a list that shows its saved copy at once and then asks the server |
| `playback` | `PlaybackService.kt` builds the player; each other file does one thing |
| `car` | `CarMode.kt` knows when you are in the car, `MessageMuter.kt` keeps apps quiet, `Alerts.kt` has the rules |

## Where to change what

**A new page.** Add a line to `ui/Routes.kt` and one to `ui/Pages.kt`, and write the screen in its own folder. Open it
with `LocalNavigator.current.open(MyRoute)`.

**Something in a song's menu.** `ui/song/SongMenu.kt`: one `SheetAction` per line.

**A setting.** One line in `data/Settings.kt`, for example `val bigCovers = flag("look.big_covers", false)`. A screen
reads it with `settings.bigCovers.flow.collectAsStateWithLifecycle()` and changes it with
`settings.bigCovers.value = true`. The settings page has one file per part, in `ui/settings`.

**Colours.** One line in `Palettes.all` (`ui/theme/Palettes.kt`); the settings page lists it by itself. A test checks
that its texts are readable.

**An icon.** `ui/components/AppIcons.kt` says how, in its first lines.

**A way to sort songs or playlists.** `data/SongSorting.kt` and `ui/library/LibraryPlaylists.kt`.

**How songs flow into each other.** `transitions/`: `SongEnding.kt` listens to the last seconds of a song,
`SmartPlanner.kt` decides, `Blender.kt` mixes. Listen to the result without a phone:

```powershell
.\gradlew.bat :transitions:mixSongs -Psongs="one.wav;two.wav" -Pout="mix.wav"
```

**Which notifications stay quiet in the car.** `car/Alerts.kt`, a table of rules with a test beside it. In a debug
build you don't need a car:

```powershell
adb shell am broadcast -n org.plsync.player/.car.CarReceiver -a org.plsync.player.PRETEND_CAR --ez in_car true
```

**Something new from the server.** Three steps, from the bottom up, and this one needs Rust: the call in
`clients/core/src/library/`, a line for it in `bridge/src/client.rs`, and then `session.call { it.yourCall() }` in
`data/`. Give the demo library (`clients/core/src/demo/`) an answer too, so that everybody can try it.

## House rules

1. **One file per screen or feature**, small functions, plain names. A comment says why, not what.
2. **Texts** are short, plain sentences, without jargon and exclamation marks. An error says what to do next.
3. **Every list has four states:** loading (grey shapes), empty, error with "Try again", and the saved copy while the
   server is away.
4. **Colours and text sizes** come from `ui/theme`, icons from `AppIcons`. The accent colour only means "on" or
   "playing". Pixel letters are for the app's own headings, never for names of songs or people.
5. **Fast:** `key` in every lazy list, sorting inside `remember`, movement in `graphicsLayer`, nothing slow on the main
   thread. Calls to the core go through `session.call`.
6. **For everyone:** 48 dp to touch, text that may grow to 130 %, a description for every icon that stands alone.
   Look at your page at 360 dp width and lying down.
7. No new library without talking about it first: open an issue.

`DESIGN.md` describes the look, `PRODUCT.md` what the app is for.

## Tests

```powershell
.\gradlew.bat :app:testDebugUnitTest :transitions:test :app:lintDebug
```

They run on the computer, no phone needed: the order of shuffle, the saved queue, sorting, reading lyrics, contrast
of all palettes, the rules for the car, and every kind of transition with generated songs. Lint looks for calls that
older phones don't know (the app promises Android 8) and stops at the first. GitHub runs all of it for each
pull request and keeps the finished APK for two weeks, so that others can try your change: open the run, look under
*Artifacts*.

One thing neither the tests nor the emulator can tell: how the decoders that phone makers build themselves behave.
Samsung's FLAC decoder, for example, says it writes floats and then writes 16-bit numbers, which is noise at full
volume. `SongRenderer.kt` keeps the app away from that, and `SongRendererTest` pretends to be such a decoder. So if you
change how songs are decoded, try real FLAC and MP3 files on a real phone, with the volume down.

If you changed Rust: `cargo test -p plsync-core -p plsync-bridge` in `clients`.

## Build everything yourself, Rust too

One time:

1. Android Studio → Settings → Languages & Frameworks → Android SDK → SDK Tools → tick **NDK (Side by side)** → Apply.
   (Or unzip an NDK anywhere and name it in `clients/android/local.properties`:
   `plsync.ndk.dir=C\:\\path\\to\\android-ndk-r30`.)
2. Install [Rust](https://rustup.rs), then:

```powershell
rustup target add aarch64-linux-android x86_64-linux-android
```

```powershell
cargo install cargo-ndk
```

Then Run in Android Studio, or in `clients/android`:

```powershell
.\gradlew.bat :app:assembleDebug
```

The APK is `app/build/outputs/apk/debug/app-debug.apk`. Before Kotlin is compiled, Gradle does this:

| Task | |
|---|---|
| `bridgeHost` | builds the Rust library for your computer |
| `uniffiBindings` | writes the Kotlin side of it (`org.plsync.core`) into `app/build/generated/uniffi`, with [UniFFI](https://mozilla.github.io/uniffi-rs/) |
| `bridgeAndroid` | builds `libplsync_bridge.so` for phones (arm64-v8a) and the emulator (x86_64) |
| `plsyncRes` | copies the pixel font, the pixel icons and C-90 from `clients/desktop/assets` |
| `bridgeZip` | only when you ask for it: packs the first three for others, as `plsync-bridge.zip` |

`-Pplsync.native=false` skips the phone's library, to see quickly if the Kotlin compiles.
The versions in `gradle/libs.versions.toml` belong together (Android Gradle Plugin 8.13, Kotlin 2.2, SDK 36): raise
them together, and check a release build afterwards, because only that one is shrunk by R8.
`gradle/gradle-daemon-jvm.properties` keeps Gradle on Java 21, because Gradle 8.13 doesn't run on the Java 25 that newer
versions of Android Studio bring.

## Releases

When you publish a release on GitHub, the workflow *android release* tests and builds the app, signs it, and adds
three files to the release: the APK, its checksum, and `plsync-bridge.zip`.

**One time: the signing key.** Android only installs an update if it is signed with the same key as before. Keep the
file and its password in a safe place; without them everybody has to uninstall the app to get the next version.

Make the key (it asks for a new password):

```powershell
& "$env:ProgramFiles\Android\Android Studio\jbr\bin\keytool.exe" -genkeypair -keystore "$HOME\plsync.jks" -alias plsync -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=plsync"
```

Copy it as text:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("$HOME\plsync.jks")) | Set-Clipboard
```

On GitHub open the repository's Settings → Secrets and variables → Actions, and add two secrets:
`PLSYNC_KEYSTORE_BASE64` (paste) and `PLSYNC_KEYSTORE_PASSWORD` (the password).

**Every release:** raise `versionCode` by one and set `versionName` in `app/build.gradle.kts`, commit, and publish the
release. If something went wrong, run the workflow again by hand with the release's tag.

A release build on your own computer (`.\gradlew.bat :app:assembleRelease`) is signed with your debug key: good for
trying it out. A phone that has the app from GitHub wants it uninstalled first. It holds only the Rust library for
phones; to try it on an emulator, add `-Pplsync.abis=x86_64`.

## Good to know

- **Sign-in:** Navidrome's password is turned into a token at once and not saved. plsync gets an app token, which you
  can take back on its page. Both stay in the app's private storage, and backups are off.
- **http:** allowed, because many servers at home have no certificate. Prefer https outside your own network.
- **Certificates** are checked by the Rust part against the Mozilla list, not against the phone's: a self-signed one
  doesn't work, one from Let's Encrypt or Tailscale does.
- **Which playlists can be changed:** with plsync 4.4 or newer all of them, except other people's and smart ones. The
  app says why when one can't be. Without plsync, only the ones made in Navidrome. A song you take out stays out, also
  if it is still in the Spotify playlist; your Spotify account is never touched.
- **What the car part sees:** which app a notification comes from and whether it is a call. Not its text.
- **The anti-leech scene** can be seen without bad numbers in a debug build:
  `adb shell am start -n org.plsync.player/.MainActivity --ez show_leech true`
- Who made the font and the icons: `app/licenses/README.md`.

## Not there yet

Downloads for listening offline, Android Auto on the car's own screen, smaller streams on mobile data, a widget for
the home screen, a layout for tablets, and languages other than English. Pick one and open an issue.
