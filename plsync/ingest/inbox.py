"""Quick-drop Inbox: links and "Artist - Title" lines turned into songs.

Accepted, one per line (or separated by spaces for links):

- Spotify track links (the public track page)
- Deezer track, album and playlist links (also deezer.page.link share links)
- Bandcamp album and track pages (their JSON-LD data)
- "Artist - Title" lines, found on Deezer (a song needs a known length)

Songs that exist nowhere else get the id ``in:<hash>`` (Bandcamp-only songs).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from plsync.ingest.deezer import SHORT_HOSTS, is_deezer_link, normalize_deezer_playlist, read_playlist
from plsync.models import Track
from plsync.resolve.scoring import fold

SPOTIFY_TRACK = re.compile(r"^https?://open\.spotify\.com/(?:intl-[a-z]{2}/)?track/([A-Za-z0-9]{22})", re.I)
SPOTIFY_ALBUM = re.compile(r"^https?://open\.spotify\.com/(?:intl-[a-z]{2}/)?album/([A-Za-z0-9]{22})", re.I)
DEEZER_ITEM = re.compile(r"^https?://(?:www\.)?deezer\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?(track|album)/(\d{1,15})", re.I)
BANDCAMP = re.compile(r"^https://[a-z0-9-]+\.bandcamp\.com/(?:album|track)/[A-Za-z0-9_-]+/?(?:[?#].*)?$", re.I)
LINE_SPLIT = re.compile(r"\s+[-–—]\s+")
ISO_DURATION = re.compile(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$", re.I)


@dataclass
class InboxResult:
    tracks: list[Track] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def split_items(text: str) -> list[str]:
    """Lines; a line holding only links may hold several (pasted into Ctrl K)."""
    items: list[str] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        words = line.split()
        if len(words) > 1 and all(w.startswith(("http://", "https://")) for w in words):
            items.extend(words)
        else:
            items.append(line)
    return items[:200]


def inbox_id(*parts: str) -> str:
    return "in:" + hashlib.sha1("|".join(fold(p) for p in parts).encode()).hexdigest()[:20]


def iso_seconds(value: str | None) -> float | None:
    m = ISO_DURATION.match(value or "")
    if not m or not any(m.groups()):
        return None
    h, mi, s = (float(g) if g else 0.0 for g in m.groups())
    return h * 3600 + mi * 60 + s


def _deezer_track(item: dict[str, Any], position: int, album: dict[str, Any] | None = None) -> Track:
    album = album or item.get("album") or {}
    date = str(album.get("release_date") or "")
    return Track(spotify_id=f"dz:{item['id']}", artists=((item.get("artist") or {}).get("name") or "Unknown artist",),
                 title=item.get("title") or "", album=album.get("title"), duration_ms=int(item.get("duration") or 0) * 1000,
                 position=position, track_number=item.get("track_position"), disc_number=item.get("disk_number"),
                 cover_url=album.get("cover_xl") or album.get("cover_big"), preview_url=f"deezer:{item['id']}",
                 year=int(date[:4]) if date[:4].isdigit() else None)


def bandcamp_tracks(html: str, url: str) -> list[Track]:
    """Songs from a Bandcamp album or track page (its JSON-LD block)."""
    for block in re.findall(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if not isinstance(data, dict) or data.get("@type") not in ("MusicAlbum", "MusicRecording"):
            continue
        artist = (data.get("byArtist") or {}).get("name") or ""
        if data["@type"] == "MusicRecording":
            album = (data.get("inAlbum") or {}).get("name")
            items = [{"name": data.get("name"), "duration": data.get("duration")}]
        else:
            album = data.get("name")
            items = [e.get("item") or {} for e in (data.get("track") or {}).get("itemListElement") or []]
        out = []
        for i, it in enumerate(items):
            seconds = iso_seconds(it.get("duration"))
            if not it.get("name") or not seconds:
                continue
            by = (it.get("byArtist") or {}).get("name") or artist
            out.append(Track(spotify_id=inbox_id(by, it["name"], album or ""), artists=(by or "Unknown artist",),
                             title=it["name"], album=album, duration_ms=int(seconds * 1000), position=i,
                             track_number=i + 1))
        return out
    return []


class Inbox:
    """Turns pasted items into songs. ``dz`` is the Deezer client
    (plsync.discovery.sources.Deezer); ``spotify`` the page scraper."""

    def __init__(self, dz: Any, spotify: Any | None = None, http: httpx.Client | None = None) -> None:
        self.dz = dz
        self.spotify = spotify
        self.http = http or httpx.Client(timeout=20, follow_redirects=True, max_redirects=5,
                                         headers={"User-Agent": "plsync (self-hosted music library)"})

    def close(self) -> None:
        self.http.close()

    def read(self, text: str) -> InboxResult:
        res = InboxResult()
        for item in split_items(text):
            try:
                got = self._one(item)
            except Exception as exc:  # noqa: BLE001 - one bad item never stops the rest
                res.problems.append(f"{item[:80]}: {exc}")
                continue
            if isinstance(got, str):
                res.problems.append(f"{item[:80]}: {got}")
            else:
                res.tracks.extend(got)
        return res

    def _one(self, item: str) -> list[Track] | str:  # noqa: C901 - one branch per kind
        if m := SPOTIFY_TRACK.match(item):
            if self.spotify is None:
                return "Spotify pages can't be read here"
            return [self.spotify.track(m.group(1))]
        if SPOTIFY_ALBUM.match(item):
            return ("Spotify album pages don't list their songs publicly; paste the album's Deezer link, "
                    "or use “Get the full album” on one of its songs")
        low = item.lower()
        if any(f"//{h}/" in low for h in SHORT_HOSTS):
            final = str(self.http.get(item).url)  # where the share link leads
            if is_deezer_link(final):
                item = final
            elif DEEZER_ITEM.match(final):
                item = final
            else:
                return "the share link doesn't lead to a Deezer track, album or playlist"
        if m := DEEZER_ITEM.match(item):
            kind, num = m.group(1).lower(), m.group(2)
            if kind == "track":
                data = self.dz.api(f"track/{num}")
                return [_deezer_track(data, 0)] if data.get("id") else "Deezer doesn't have this song"
            album = self.dz.api(f"album/{num}")
            if not album.get("id"):
                return "Deezer doesn't have this album"
            rows = self.dz.api(f"album/{num}/tracks", limit="300").get("data") or []
            return [_deezer_track(t, i, album) for i, t in enumerate(r for r in rows if r.get("id"))]
        if is_deezer_link(item):
            return read_playlist(self.dz, normalize_deezer_playlist(item, self.http)).tracks
        if BANDCAMP.match(item):
            r = self.http.get(item)
            r.raise_for_status()
            found = bandcamp_tracks(r.text, item)
            return found or "no songs found on that Bandcamp page"
        if item.startswith(("http://", "https://")):
            return "links from this site aren't supported (Spotify tracks, Deezer and Bandcamp are)"
        parts = LINE_SPLIT.split(item, maxsplit=1)
        if len(parts) != 2 or not all(p.strip() for p in parts):
            return "write it as “Artist - Title”"
        return self._search(parts[0].strip(), parts[1].strip())

    def _search(self, artist: str, title: str) -> list[Track] | str:
        from rapidfuzz import fuzz

        data = self.dz.api("search/track", q=f'artist:"{artist}" track:"{title}"', limit="10")
        best, best_score = None, 0
        for it in data.get("data") or []:
            st = fuzz.token_set_ratio(fold(title), fold(it.get("title") or ""))
            sa = fuzz.token_set_ratio(fold(artist), fold((it.get("artist") or {}).get("name") or ""))
            if st >= 85 and sa >= 80 and st + sa > best_score:
                best, best_score = it, st + sa
        if best is None:
            return "not found on Deezer (a song needs a known length to be matched on Soulseek)"
        return [_deezer_track(best, 0)]
