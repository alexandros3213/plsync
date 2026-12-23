"""Track metadata from MusicBrainz (no account, no key).

For a Spotify track we know artist, title and duration (and often the album
name from Spotify's page). MusicBrainz is searched for an official studio
recording of the same length; the release that best matches the album name
(or the original album, not a compilation) provides album, album artist,
track/disc number, year and the MusicBrainz IDs, and the Cover Art Archive
provides the cover.

MusicBrainz asks clients to send a descriptive User-Agent and to stay at about
one request per second; both are enforced here. A 503 means "slow down" and is
retried with a growing pause.

Verified against the live API on 2026-11-19 (``tests/fixtures/apis``): a plain
search ranks live bootlegs first, which is why the duration window and the
``status:official`` / ``NOT secondarytype:live`` filters are used.
"""

from __future__ import annotations

from plsync import __version__

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from rapidfuzz import fuzz

from plsync.models import Track
from plsync.resolve.scoring import VARIANT_WORDS, clean_title, fold, spellings, strip_feat

log = logging.getLogger(__name__)

CAA = "https://coverartarchive.org"
_DIGITS = re.compile(r"\d+")


class MusicBrainzError(RuntimeError):
    """MusicBrainz could not be reached (try again later)."""


@dataclass(frozen=True)
class MBMatch:
    recording_id: str
    title: str
    artist_ids: tuple[str, ...]
    release_id: str | None = None
    release_group_id: str | None = None
    album: str | None = None
    album_artist: str | None = None
    track_number: int | None = None
    disc_number: int | None = None
    year: int | None = None
    length_ms: int | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def cover_url(self) -> str | None:
        return f"{CAA}/release/{self.release_id}/front-500" if self.release_id else None


# ---------------------------------------------------------------- pure helpers

def _lucene(text: str) -> str:
    """Quote a value for a MusicBrainz (Lucene) query."""
    return '"' + re.sub(r'([\\"])', r"\\\1", text) + '"'


def build_queries(track: Track, tolerance_s: float) -> list[str]:
    """Strict first (same length, official, not live), then looser."""
    title = clean_title(track.title)
    artist = strip_feat(track.primary_artist)
    base = f"recording:{_lucene(title)} AND artist:{_lucene(artist)}"
    pad = int((tolerance_s + 3) * 1000)
    dur = f" AND dur:[{max(0, track.duration_ms - pad)} TO {track.duration_ms + pad}]" if track.duration_ms else ""
    queries = []
    if track.album:
        # Search results list only some releases per recording; naming the
        # album Spotify shows finds that release directly.
        album = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", clean_title(track.album)).strip() or track.album
        queries.append(f"{base} AND release:{_lucene(album)}{dur}")
    queries += [
        f"{base}{dur} AND status:official AND NOT secondarytype:live",
        f"{base}{dur}",
    ]
    if dur:
        queries.append(base)
    return queries


def _credit_names(credit: list[dict[str, Any]] | None) -> list[str]:
    return [c.get("name") or (c.get("artist") or {}).get("name", "") for c in credit or [] if isinstance(c, dict)]


def _credit_text(credit: list[dict[str, Any]] | None) -> str:
    out = ""
    for c in credit or []:
        out += (c.get("name") or (c.get("artist") or {}).get("name", "")) + (c.get("joinphrase") or "")
    return out.strip()


def _variant_penalty(spotify_title: str, text: str) -> float:
    have = fold(spotify_title)
    words = fold(text)
    return sum(25.0 for w in VARIANT_WORDS
               if re.search(rf"\b{w}\b", words) and not re.search(rf"\b{w}\b", have))


def score_recording(track: Track, rec: dict[str, Any], tolerance_s: float) -> float | None:
    """0-100ish, or None when it is not the same recording."""
    title_score = max(fuzz.token_set_ratio(t, fold(rec.get("title", "")))
                      for t in spellings(clean_title(track.title)))
    names = _credit_names(rec.get("artist-credit"))
    artist_score = max((fuzz.token_set_ratio(a, fold(n)) for a in
                        (s for art in track.artists for s in spellings(art)) for n in names), default=0)
    if title_score < 85 or artist_score < 75:
        return None
    length = rec.get("length")
    delta = abs(length - track.duration_ms) / 1000 if isinstance(length, int) and track.duration_ms else None
    if delta is not None and delta > tolerance_s + 3:
        return None
    penalty = _variant_penalty(track.title, f"{rec.get('title', '')} {rec.get('disambiguation', '')}")
    # "(2014 remaster)", "(radio edit)"... that the Spotify title doesn't have
    extra = fold(rec.get("title", "")).split()
    if len(extra) > len(fold(track.title).split()):
        penalty += 5
    closeness = 15.0 if delta is None else 20.0 * max(0.0, 1 - delta / (tolerance_s + 3))
    mb = float(rec.get("score", 0) or 0)
    return 0.25 * mb + 0.3 * title_score + 0.2 * artist_score + closeness - penalty


def _year(date: str | None) -> int | None:
    m = re.match(r"(\d{4})", date or "")
    return int(m.group(1)) if m else None


def score_release(rel: dict[str, Any], album_hint: str | None) -> float:
    rg = rel.get("release-group") or {}
    secondary = [s.lower() for s in rg.get("secondary-types") or []]
    s = 0.0
    if (rel.get("status") or "").lower() == "official":
        s += 20
    if (rg.get("primary-type") or "").lower() in ("album", "ep", "single"):
        s += 8 if rg.get("primary-type", "").lower() == "album" else 4
    if not secondary:
        s += 15
    elif any(x in secondary for x in ("compilation", "live", "dj-mix", "mixtape/street")):
        s -= 15
    if album_hint:
        hint = fold(clean_title(album_hint))
        sim = fuzz.token_set_ratio(hint, fold(clean_title(rel.get("title", ""))))
        s += 0.5 * sim + (25 if sim >= 90 else 0)
    year = _year(rel.get("date"))
    if year:
        s += max(0.0, 5 - (year - 1950) / 20)  # tie-break: earlier release
    return s


def _track_position(rel: dict[str, Any]) -> tuple[int | None, int | None]:
    for medium in rel.get("media") or []:
        tracks = medium.get("track") or medium.get("tracks") or []
        if not tracks:
            continue
        t = tracks[0]
        number = t.get("number") or ""
        n = int(number) if str(number).isdigit() else None
        if n is None:
            # vinyl numbering ("A3"): use the position on the medium
            offset = medium.get("track-offset")
            n = offset + 1 if isinstance(offset, int) else (
                int(t["position"]) if str(t.get("position", "")).isdigit() else None)
        disc = medium.get("position") if isinstance(medium.get("position"), int) else None
        return n, disc
    return None, None


def pick(track: Track, recordings: list[dict[str, Any]], tolerance_s: float) -> MBMatch | None:
    """Best recording and, within it, the best release."""
    def overall(rec: dict[str, Any]) -> float | None:
        s = score_recording(track, rec, tolerance_s)
        if s is None:
            return None
        # The release matters too: the original album (or the one Spotify
        # names) beats a compilation that happens to carry the same recording.
        best = max((score_release(rel, track.album) for rel in rec.get("releases") or []), default=0.0)
        return s + 0.5 * best
    scored = [(overall(r), r) for r in recordings]
    scored = [(s, r) for s, r in scored if s is not None]
    if not scored:
        return None
    _, rec = max(scored, key=lambda x: x[0])
    releases = sorted(rec.get("releases") or [], key=lambda rel: -score_release(rel, track.album))
    rel = releases[0] if releases else None
    artist_ids = tuple(c["artist"]["id"] for c in rec.get("artist-credit") or []
                       if isinstance(c, dict) and isinstance(c.get("artist"), dict) and c["artist"].get("id"))
    if rel is None:
        return MBMatch(rec["id"], rec.get("title", ""), artist_ids, length_ms=rec.get("length"))
    number, disc = _track_position(rel)
    rg = rel.get("release-group") or {}
    album_artist = _credit_text(rel.get("artist-credit")) or _credit_text(rec.get("artist-credit")) or None
    return MBMatch(
        recording_id=rec["id"], title=rec.get("title", ""), artist_ids=artist_ids,
        release_id=rel.get("id"), release_group_id=rg.get("id"), album=rel.get("title"),
        album_artist=album_artist, track_number=number, disc_number=disc,
        # the album's original year, not a reissue's
        year=min((y for y in (_year(rg.get("first-release-date")), _year(rel.get("date"))) if y), default=None),
        length_ms=rec.get("length"),
    )


# ---------------------------------------------------------------- client

class MusicBrainz:
    def __init__(
        self,
        base_url: str = "https://musicbrainz.org",
        user_agent: str = f"plsync/{__version__} (self-hosted playlist sync)",
        client: httpx.Client | None = None,
        *,
        min_interval_s: float = 1.1,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=20, headers={
            "User-Agent": user_agent, "Accept": "application/json"})
        self._interval = min_interval_s
        self._sleep, self._clock = sleep, clock
        self._last = -1e9

    def close(self) -> None:
        self._client.close()

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any] | None:
        for attempt in range(4):
            wait = self._last + self._interval - self._clock()
            if wait > 0:
                self._sleep(wait)
            self._last = self._clock()
            try:
                r = self._client.get(f"{self.base_url}/ws/2/{path}", params={**params, "fmt": "json"})
            except httpx.HTTPError as exc:
                if attempt == 3:
                    raise MusicBrainzError(f"MusicBrainz unreachable: {exc}") from exc
                self._sleep(2 ** (attempt + 1))
                continue
            if r.status_code == 404:
                return None
            if r.status_code in (429, 503):  # rate limited: back off and retry
                if attempt == 3:
                    raise MusicBrainzError(f"MusicBrainz is busy (HTTP {r.status_code})")
                self._sleep(2 ** (attempt + 1))
                continue
            if r.status_code >= 400:
                raise MusicBrainzError(f"MusicBrainz HTTP {r.status_code}")
            return r.json()
        return None  # pragma: no cover

    def search_recordings(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        data = self._get("recording/", {"query": query, "limit": str(limit)})
        return list((data or {}).get("recordings") or [])

    def recording(self, mbid: str) -> dict[str, Any] | None:
        return self._get(f"recording/{mbid}", {"inc": "releases+artist-credits+release-groups+media"})

    def find_artist(self, name: str) -> tuple[str, str] | None:
        data = self._get("artist/", {"query": f"artist:{_lucene(name)}", "limit": "5"})
        best = None
        for a in (data or {}).get("artists") or []:
            sim = fuzz.ratio(fold(name), fold(a.get("name", "")))
            score = sim + (int(a.get("score", 0)) / 10)
            if sim >= 90 and (best is None or score > best[0]):
                best = (score, a["id"], a.get("name", name))
        return (best[1], best[2]) if best else None

    # -- high level -------------------------------------------------------------

    def lookup(self, track: Track, tolerance_s: float = 3.0) -> MBMatch | None:  # noqa: C901
        """Best MusicBrainz match for a Spotify (or Discovery) track, or None."""
        if track.mb_recording_id or track.spotify_id.startswith("mb:"):
            rid = track.mb_recording_id or track.spotify_id.removeprefix("mb:")
            rec = self.recording(rid)
            if rec is None:
                return None
            rec.setdefault("score", 100)
            # Trust the id; only the release is chosen here.
            loose = Track(track.spotify_id, tuple(_credit_names(rec.get("artist-credit"))) or track.artists,
                          rec.get("title", track.title), track.album, rec.get("length") or track.duration_ms, 0)
            return pick(loose, [rec], tolerance_s)
        fallback: MBMatch | None = None
        for query in build_queries(track, tolerance_s):
            match = pick(track, self.search_recordings(query), tolerance_s)
            if match is None:
                continue
            if match.album_artist and fold(match.album_artist) == "various artists" and fallback is None:
                fallback = match  # keep looking for the artist's own release
                continue
            return match
        return fallback
