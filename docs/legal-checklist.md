# Legal and licence checklist

A working list for publishing plsync. **This is not legal advice**; where it says
"check", a person who knows the law where you live should.

## plsync's own licence

- [ ] `LICENSE`: the full text of the GNU GPL v3.0 (copy it unchanged from
      https://www.gnu.org/licenses/gpl-3.0.txt, or let GitHub add it when creating the
      repository). `pyproject.toml` says `GPL-3.0-or-later`.
- [x] No contributor or tool is credited in a way that implies an endorsement.

## Python dependencies (requirements.txt)

All are compatible with GPL-3.0. Versions are pinned.

| Package | Licence | Note |
|---|---|---|
| fastapi | MIT | |
| uvicorn | BSD-3-Clause | |
| pydantic | MIT | |
| httpx | BSD-3-Clause | |
| beautifulsoup4 | MIT | |
| mutagen | GPL-2.0-or-later | compatible with GPL-3.0 (the "or later") |
| rapidfuzz | MIT | |
| numpy | BSD-3-Clause | |
| APScheduler | MIT | |
| cryptography | Apache-2.0 OR BSD-3-Clause | Apache-2.0 is GPL-3.0-compatible |
| PyYAML | MIT | |
| pytest (dev only) | MIT | not shipped |

The `browser` image adds Playwright (Apache-2.0) on Microsoft's Playwright base
image; plsync talks to it over HTTP only.

## Programs in the Docker image (Debian packages)

`flac` (GPL-2.0 tool, BSD libFLAC), `libchromaprint-tools` (`fpcalc`; LGPL-2.1+ and
MIT), `ffmpeg` (Debian's build is GPL). plsync runs them as separate programs and
doesn't link to them, so they don't change plsync's licence.

- [ ] If you **publish built images** (e.g. on a registry), you distribute these
      packages too: point to Debian's source packages (Debian provides them) in the
      image description. Building the image yourself from this repository needs nothing.

## slskd

slskd is AGPL-3.0. plsync uses the official image unchanged and talks to it only
over its HTTP API, so plsync has no AGPL obligations. Don't copy slskd code into plsync.

## Fonts and icons

- Geist Mono, Departure Mono, Silkscreen, Press Start 2P: SIL Open Font License 1.1;
  the licence files are next to the fonts (`plsync/web/static/fonts/OFL-*.txt`).
- "Press Start 2P" is a **Reserved Font Name**: a modified version must not use that
  name. The `.woff2` files are the Latin subsets distributed by @fontsource.
  - [ ] Check whether a subset counts as a modified version for the RFN. If in doubt,
        ship the full upstream file or rename the font in the CSS and the file.
- Lucide icons: ISC (`plsync/web/static/js/LICENSE-lucide.txt`).
- C-90 (the mascot), the favicon and app icons were drawn for plsync; no third-party art.

## Services plsync talks to

| Service | How | Terms to respect |
|---|---|---|
| Spotify | public playlist/track pages, no account, no API | Spotify's terms of use don't allow automated access to its service. That is a **terms-of-use risk** (Spotify could block it), not a licence issue for plsync's code. plsync uses no Spotify logo or trademark beyond naming the service. |
| Deezer | public API without a key (`api.deezer.com`) | personal use; respect the rate limit (plsync waits between calls); attribute Deezer where its data is shown. |
| MusicBrainz / Cover Art Archive | public API | core data is CC0; a meaningful User-Agent with contact is required (`MUSICBRAINZ_CONTACT`); at most 1 request per second (plsync keeps to it). Cover images keep their owners' rights. |
| LRCLIB (lyrics plugin) | public API | identify the app in the User-Agent (done). Lyrics belong to their writers: personal use only. |
| AcoustID | user's own API key | free for non-commercial use; each user registers their own key. |
| ListenBrainz / Last.fm | user's own token / key | their terms; optional. |

## Wording (no inducement)

US case law (MGM v. Grokster, 2005) makes the *promotion* of infringing use a risk for
the makers of a sharing tool. So:

- [x] README and UI describe plsync as a tool for music you are entitled to have, with
      a "use it lawfully" note; no line encourages downloading music you have no right to.
- [x] C-90's lines are about privacy, open source, anti-DRM and owning your music; a test
      (`tests/test_c90.py`) blocks piracy wording in them.
- [x] The share-back reminder is Soulseek etiquette ("share what you have the right to share").
- [ ] Read README, docs and UI texts once more before publishing.

## Personal data and secrets

- [x] `.gitignore` keeps out: `.env`, `deploy.env`, `secrets/`, `data/`, `private/`,
      `.versions/`, `*.7z`, `HANDOFF*.md`, `instructions.md`, `.claude/`, AI-tool files,
      `tests/fixtures/live/` (recorded real pages).
- [x] Notes with the server's address and paths moved to `private/` (ignored).
- [x] `python scripts/scan_private.py`: 0 findings (with personal words in
      `private/scan-words.txt`). Run it again right before the first commit.
- [ ] Create the repository from a fresh `git init` (no earlier history that could hold secrets).

## Test data

- [x] Spotify page fixtures are generated (`tests/fixtures/make_fixtures.py`); the
      recorded real pages (`tests/fixtures/live/`) stay out of the repository.
- [ ] Some tests use real song titles and artist names as example data (titles are
      facts, not protected works). Optionally replace them with made-up names.
- [x] The API fixtures (`tests/fixtures/apis/`) are MusicBrainz/ListenBrainz answers
      (CC0 data).
