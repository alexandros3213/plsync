# Product

<!-- impeccable:product-schema 1 -->

## Platform

android

## Users

People who keep their own music: plsync fills a library at home, Navidrome serves it, and this app plays it.
They know Spotify, Apple Music or TIDAL and expect the same comfort: open, tap, music.

Three situations matter most:

- **On the move**, one hand, screen mostly off. Headphones, the notification and the lock screen do the work.
- **In the car**, phone in a pocket, music over Bluetooth to an ordinary car radio. Nobody touches the phone.
- **At home**, looking around: playlists, new finds from Discover, lyrics, putting songs where they belong.

A second group is people who want to change the app. They may know Kotlin and have never seen Rust.

## Product Purpose

Play your own library as easily as a streaming service, and take care of it from the phone: put a song into a
playlist or take it out, keep a discovery, report a file that is the wrong song. It works when music starts within
a moment, carries on where it stopped, and never needs the computer.

## Positioning

The player and the library belong together. Tapping "wrong song" makes the server look for a better file, "Keep"
turns a weekly suggestion into part of the library, and the Soulseek tab shows what you give back to the people the
music came from. A streaming service has no such library, and an ordinary Navidrome player can't change it.

## Operating Context

- Talks to a Navidrome server (OpenSubsonic) for browsing and playing, and to plsync for playlists and corrections.
  Both usually run on a small computer at home, reached over the home network or a private network such as Tailscale.
- The server is slow at first contact and sometimes away: the app shows its saved copy and says so.
- Files are FLAC up to 24 bit / 96 kHz, and MP3. Playlists have 10 to several hundred songs.
- Without a server the app opens a built-in demo library that can be played and edited.

## Capabilities and Constraints

- Android 8 or newer, phones first. Kotlin, Jetpack Compose, Media3; the network and library part is Rust, shared
  with the desktop player.
- Sorting, grid or list, filters, search for songs, artists, albums and playlists, lyrics with times, a queue that
  can be reordered, shuffle that starts anywhere, smooth transitions between songs.
- Playback goes on after the app was closed or the phone restarted, from a headphone or car button.
- In the car, sounds of chosen apps are held back; their messages stay in the list. Calls always ring.
- The Spotify account behind a playlist is never changed. A song taken out in the app stays out.
- Undecided: offline downloads, Android Auto, tablets, languages other than English.

## Brand Commitments

- Name: plsync. Mascot: C-90, a cassette in pixel art.
- Pixel letters (Silkscreen) for the app's own headings and pixel icons for the tabs. C-90 appears only in small
  moments: empty, error, loading for longer, the Soulseek tab.
- Voice: short, plain sentences. Says what happened and what to do next. No exclamation marks, no jargon.
- plsync does not endorse piracy; nothing in the app encourages downloading music without the right to.

## Evidence on Hand

- The demo library in `clients/core/src/demo/`: 128 generated songs, 16 covers, 8 playlists, lyrics with times. Use
  it for every picture of the app. Its artists and songs are invented.
- There are no user numbers, reviews or press quotes. Don't invent any.

## Product Principles

1. Music first: nothing may delay or interrupt it, and playing never depends on the screen.
2. The cover leads. The app takes its colours from the music and keeps its own furniture quiet.
3. Known gestures over clever ones: what works in the big players works here.
4. Say what is true: a saved copy is called a saved copy, a failed change is taken back in sight.
5. Easy to change by others: one file per screen or feature.

## Accessibility & Inclusion

Text grows with the system's setting up to 130 % without being cut off, targets are at least 48 dp, contrast is at
least 4.5 to 1, colour never carries a meaning alone, TalkBack names every control, and animations stop when the
system says so.
