---
name: plsync for Android
description: A music player in which the cover is the design.
colors:
  page: "#0e0e11"
  bar: "#141418"
  raised: "#27272b"
  line: "#2a2a30"
  accent: "#ffb054"
  text: "#ffffff"
  muted: "#b3b3ba"
  faint: "#8b8b94"
  good: "#4ade80"
  bad: "#ff8a80"
  warn: "#ffc857"
typography:
  page-name:
    fontFamily: "Commissioner"
    fontSize: "28sp"
    fontWeight: 800
    lineHeight: 1.12
    letterSpacing: "-0.02em"
  lyrics:
    fontFamily: "Commissioner"
    fontSize: "27sp"
    fontWeight: 800
    lineHeight: 1.22
    letterSpacing: "-0.015em"
  player-title:
    fontFamily: "Commissioner"
    fontSize: "24sp"
    fontWeight: 800
    lineHeight: 1.15
    letterSpacing: "-0.015em"
  heading:
    fontFamily: "Commissioner"
    fontSize: "20sp"
    fontWeight: 700
    lineHeight: 1.25
    letterSpacing: "-0.01em"
  row-title:
    fontFamily: "Commissioner"
    fontSize: "16sp"
    fontWeight: 600
    lineHeight: 1.25
  row-detail:
    fontFamily: "Commissioner"
    fontSize: "14sp"
    fontWeight: 400
    lineHeight: 1.3
  body:
    fontFamily: "Commissioner"
    fontSize: "15sp"
    fontWeight: 400
    lineHeight: 1.45
  small:
    fontFamily: "Commissioner"
    fontSize: "13sp"
    fontWeight: 500
    lineHeight: 1.3
  app-heading:
    fontFamily: "Silkscreen"
rounded:
  cover-small: "7dp"
  cover-medium: "12dp"
  cover-large: "14dp"
  field: "14dp"
  card: "16dp"
  sheet: "24dp"
  pill: "999dp"
spacing:
  page-margin: "18dp"
  touch: "48dp"
components:
  button-strong:
    backgroundColor: "{colors.text}"
    textColor: "{colors.page}"
    typography: "{typography.row-title}"
    rounded: "{rounded.pill}"
    padding: "10dp 20dp"
    height: "48dp"
  button-quiet:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.text}"
    typography: "{typography.row-title}"
    rounded: "{rounded.pill}"
    padding: "10dp 20dp"
    height: "48dp"
  chip-on:
    backgroundColor: "{colors.text}"
    textColor: "{colors.page}"
    rounded: "{rounded.pill}"
    height: "36dp"
  chip-off:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.text}"
    rounded: "{rounded.pill}"
    height: "36dp"
  search-field:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.text}"
    rounded: "{rounded.field}"
    height: "50dp"
  sheet:
    backgroundColor: "{colors.bar}"
    textColor: "{colors.text}"
    rounded: "{rounded.sheet}"
---

# Design of the Android app

These values are read from the code. When you change one, change it in the code first:
[`ui/theme/`](app/src/main/java/org/plsync/player/ui/theme) for colours and text,
[`ui/components/`](app/src/main/java/org/plsync/player/ui/components) for everything that is used twice.

## Overview

**The cover is the design.** The app is a quiet, near-black room. Colour comes from the music: the open player and the
pages of playlists, albums and artists take their background from the cover. The app's own colour is one amber, and it
only ever says "on" or "playing".

Two things make it plsync's and nobody else's:

- **Pixel letters** for the app's own headings (Home, Library, Popular, Settings …) and pixel icons for the four tabs.
- **C-90**, the cassette with a face. It only appears in small moments: an empty page, an error, the Soulseek page, the
  strike. Never next to music that is playing.

Everything else is what people know from other music players, on purpose: the mini player over the tab bar, a player that
rises with the finger, two big buttons on a playlist, a sheet behind every ⋮.

## Colors

The values above are the palette **C90**, which a new phone starts with. `Palettes.kt` holds six more (Mono, Amber,
Emerald, Nord, Sepia, Blossom); all are dark, and each one defines the same eight colours.

- **page / bar / raised:** three steps of depth. The page, then sheets and the tab bar, then chips, fields and quiet
  buttons.
- **accent:** what is switched on, and the song that is playing. Nothing else: not a heading, not a link, not a button.
- **text / muted / faint:** titles, second lines, hints. `faint` is the darkest text allowed: 4.5 to 1 on the page.
- **good / bad / warn:** the state of something (done, failed, nearly). Always together with a word or an icon.

**Colours from a cover** (`CoverColors.kt`): the cover's pixels are sorted by hue in OKLCH, and the strongest ones make
two background tones and three soft lights. Every tone is held dark enough for white text, whatever the cover looks
like. On such a page grey surfaces become a light veil (`Veil`), never a grey from the palette.

## Typography

- **Commissioner** (variable, weights 400 to 800) for everything that is read. It has Latin, Greek and Cyrillic, because
  song names do too. Figures have equal width, so times and counts don't jump.
- **Silkscreen** only for the app's own words. It has no Greek, so a name from the library never uses it.

Hierarchy comes from weight and size, not from colour or capitals. There are no small labels above headings. Sizes are
`sp` and grow with the phone's setting; pages are checked at 1.3.

## Layout

- **18 dp** at the left and right of every page. Shelves that scroll sideways start at the same line and run off the
  edge.
- **48 dp** at least for everything a finger presses, however small its picture is.
- Lists are rows with a cover, two lines and at most one button. A grid has as many columns as fit: at least 130 dp for
  a playlist or album, 96 dp for an artist. On most phones that is two and three.
- The four tabs are at the bottom; with the phone on its side they stand at the left, and the player shows the cover
  next to its controls.
- The tab bar and the mini player lie over the page, so every list ends with room for both (`LocalBottomSpace`).

## Elevation & Depth

Flat. Depth is a lighter grey, or a cover's own colours. Only big covers throw a shadow (10 to 18 dp), because they lie
on a coloured page: in the open player, on the page of a playlist, album or artist, and on Home's Discover card. No
glass and no blur; the soft lights behind the player are gradients.

What goes on beyond an edge fades out instead of being cut off (`SoftEdges.kt`): lyrics and the queue by 32 dp, a title
that is too long by 18 dp. Behind lyrics the whole player gets a quarter darker, because the lines that aren't being sung
are partly see-through and still need 3 to 1.

## Shapes

- Covers keep small corners (7, 12 or 14 dp, by size), so that a picture stays a picture. Artists are circles: that is
  how you tell them apart in a list.
- What you press is a pill or a circle.
- Sheets have 24 dp corners at the top, cards 16, fields 14.

## Components

- **Strong button:** white pill, for the one thing a page is about: Play, Send it back. One on a page.
- **Quiet button:** grey pill for what comes next to it. On a cover's colours it is a veil.
- **Filter chips:** Playlists, Albums, Artists, Loved. The one that is on is white; no accent.
- **Song row:** cover, title, artist, length, ⋮. A song that is playing has its title in the accent and three moving
  bars; they stand still when the music does.
- **Quality label:** a thin frame with the format and its numbers (`FLAC 24/96`). Only shown when the server knows them.
- **Sheet:** everything behind a ⋮. It starts with what it is about (cover, title, artist), then rows with an icon and a
  verb. What can't be done stays in the list and says why.
- **Empty page:** C-90, one line that says what is the case, one that says what to do. With little height the words
  stand next to the cassette.
- **Keep** (on a Discover song): a thin frame around white text. Not in the accent: it is something to do, not a state.
- **Mini player and player** are one thing in two sizes. It follows the finger; the cover travels between them.
- **Loading:** grey shapes in the places of what is coming. No spinner for a page.

**Motion.** Things move because a finger moved them, or to show where they came from. Opening a page takes 320 ms,
going back 240, changing tabs 160 (a fade only). Lyrics glide to the next line in 620 ms. When animations are off in
Android's settings, nothing glides.

## Do's and Don'ts

- **Do** let the cover be the loudest thing on every page.
- **Do** write what happened and what to do next, in plain words. Name things the way the person sees them.
- **Do** keep the accent for "on" and "playing".
- **Do** keep words whole: a name on several lines gets `autoSize = WholeWords(style)`, so a long word becomes smaller
  instead of being cut in two.
- **Don't** put C-90 on a page that works. It is for small moments.
- **Don't** use pixel letters for names, long text or numbers.
- **Don't** use emoji or Unicode signs as icons. Take one from `AppIcons`, or add a Material Symbol (rounded, weight 400).
- **Don't** add a colour, a text size or a corner in a screen. If one is missing, it belongs in the theme.
