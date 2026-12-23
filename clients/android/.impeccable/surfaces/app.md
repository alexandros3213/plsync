---
version: 1
slug: "app"
primary_target: "app"
related_targets: []
---

# Android app: every screen

Mode: Operate (library, search, settings), with one Experience surface inside it: the open player.
Platform: android, Jetpack Compose. Phones from 360 dp wide, upright and lying down.
Audience and job: someone with their own music library who wants to hear it as easily as on Spotify, Apple Music or
TIDAL, on the move, in the car and at home; and who looks after the library from the phone.
Related: `clients/android/PRODUCT.md`. The user approved the direction from a picture on 2026-12-22.

## Direction contract

- **THESIS:** The cover is the design. The app has no picture of its own except C-90; the open player takes its whole
  field of colour from the song. It refuses the streaming-app default of a branded home full of promotions.
- **OWN-WORLD:** Near-black page (#0e0e11), white text, one amber accent that only ever means "on" or "playing".
  Commissioner for everything that is read; Silkscreen pixel letters for the app's own headings; pixel icons for the four
  tabs and thin rounded Material Symbols everywhere else. Covers with small round corners, quiet grey chips.
- **STORY:** Open the app, tap a cover, hear music. The small player rises into the whole screen with the finger. A song's
  menu puts it into any playlist, takes it out, or reports it as the wrong song.
- **FIRST VIEWPORT:** Pixel title and gear; under it two columns of what was played last, each a cover and a name; then
  Shuffle everything; then a row of new Discover songs. The mini player lies over the tab bar as soon as music plays.
- **FORM:** seed: none (pinned) "D: my mix (Recommended)": player in the cover's colours with big lyrics, quick filter chips
  with sort and grid, quality labels; "C-90 plus pixel titles": the cassette only in small moments, but big headings and the
  tab icons stay in pixel style.
- **FINISH:** "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"

## Open decisions

Offline downloads, tablets and other languages are not designed yet.

## Finish review, 2026-12-23

Verdict: fix. Seven findings, all done the same day and looked at again: the player lying down uses the whole width; lyrics
that aren't being sung are brighter and stand on a darker ground; the notification's shuffle button is drawn at full
strength; long titles end softly; the queue fades out at the bottom; "Keep" is white and no longer hides the playing bars;
Shuffle everything stands above Discover.

Not judged by the reviewer: the Soulseek page, the "wrong song" sheet, loading and error states, and the six other
palettes. The build was compared with the approved picture by eye, not measured.
