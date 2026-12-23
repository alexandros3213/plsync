"""Decide whether a Spotify track already exists among library files. Pure.

Order of evidence:
1. a ``SPOTIFY_TRACK_ID`` tag equal to the track's ID (files this tool or a
   previous run tagged) is an exact match;
2. otherwise title + artist + duration must all agree:
   * title: normalised with ``fold``/``clean_title`` (accents, punctuation,
     "feat.", remaster tags removed; all scripts kept);
   * artist: any Spotify artist against any file artist;
   * duration: within the tolerance (a file without a duration can match only
     in fuzzy mode, with a lower score);
   * a variant word (live, remix, acoustic...) in the file title that is not
     in the Spotify title rejects the match, so a live take never stands in
     for a studio recording.

A file hash can't be used: there is no reference file to compare against.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from plsync.models import Track
from plsync.resolve.scoring import VARIANT_WORDS, clean_title, fold, strip_feat

FUZZY_TITLE_MIN = 90.0
FUZZY_ARTIST_MIN = 85.0
STRICT_DURATION_MAX_S = 2.0


@dataclass(frozen=True)
class LibraryItem:
    path: str  # relative to the music folder
    artists: tuple[str, ...]
    title: str | None
    album: str | None = None
    duration_ms: int | None = None
    spotify_id: str | None = None


@dataclass(frozen=True)
class OwnedMatch:
    item: LibraryItem
    score: float
    reason: str


def _norm_title(title: str) -> str:
    return fold(clean_title(title))


def _variant_mismatch(spotify_title: str, file_title: str) -> str | None:
    a, b = fold(spotify_title), fold(file_title)
    for word in VARIANT_WORDS:
        pattern = rf"\b{re.escape(word)}\b"
        if re.search(pattern, b) and not re.search(pattern, a):
            return word
    return None


def _artist_score(track: Track, item: LibraryItem) -> float:
    spotify = [fold(strip_feat(a)) for a in track.artists if a]
    files = [fold(a) for a in item.artists if a]
    if not spotify or not files:
        return 0.0
    return max(float(fuzz.token_set_ratio(s, f)) for s in spotify for f in files)


def score_item(
    track: Track, item: LibraryItem, *, mode: str, duration_tolerance_s: float
) -> OwnedMatch | None:
    """Score one library file against one track; None if it is not a match."""
    if item.spotify_id and item.spotify_id == track.spotify_id:
        return OwnedMatch(item, 100.0, "SPOTIFY_TRACK_ID tag")
    if not item.title:
        return None
    t_track, t_item = _norm_title(track.title), _norm_title(item.title)
    if not t_track or not t_item:
        return None
    if _variant_mismatch(track.title, item.title):
        return None

    tolerance = min(duration_tolerance_s, STRICT_DURATION_MAX_S) if mode == "strict" \
        else duration_tolerance_s
    if item.duration_ms is not None:
        delta_s = abs(item.duration_ms - track.duration_ms) / 1000
        if delta_s > tolerance:
            return None
    elif mode == "strict":
        return None
    else:
        delta_s = None

    artist = _artist_score(track, item)
    if mode == "strict":
        artists_equal = {fold(strip_feat(a)) for a in track.artists} & {fold(a) for a in item.artists}
        if t_track != t_item or not artists_equal:
            return None
        title = 100.0
    else:
        title = float(fuzz.token_sort_ratio(t_track, t_item))
        if title < FUZZY_TITLE_MIN or artist < FUZZY_ARTIST_MIN:
            return None

    score = 0.5 * title + 0.35 * artist
    if delta_s is None:
        score += 0.0
        reason = f"title {title:.0f}, artist {artist:.0f}, duration unknown"
    else:
        score += 15 * max(0.0, 1 - delta_s / max(tolerance, 0.001))
        reason = f"title {title:.0f}, artist {artist:.0f}, duration ±{delta_s:.1f}s"
    return OwnedMatch(item, round(score, 2), reason)


def find_owned(
    track: Track,
    items: list[LibraryItem] | dict[str, list[LibraryItem]],
    *,
    mode: str = "fuzzy",
    duration_tolerance_s: float = 3.0,
) -> OwnedMatch | None:
    """Best library match for ``track`` or None. ``items`` may be a plain list
    or the index built by ``build_title_index`` (much faster on big libraries)."""
    if isinstance(items, dict):
        candidates = list(items.get(f"id:{track.spotify_id}", []))
        for key in _title_keys(track.title):
            candidates += items.get(key, [])
    else:
        candidates = items
    best: OwnedMatch | None = None
    seen: set[str] = set()
    for item in candidates:
        if item.path in seen:
            continue
        seen.add(item.path)
        m = score_item(track, item, mode=mode, duration_tolerance_s=duration_tolerance_s)
        if m and (best is None or (m.score, m.item.path) > (best.score, best.item.path)):
            best = m
    return best


def _title_keys(title: str | None) -> list[str]:
    """Blocking keys: tracks can only match files sharing one of these. Each
    word of the normalised title is a key, so small fuzzy differences elsewhere
    in the title still meet."""
    if not title:
        return []
    words = _norm_title(title).split()
    return [f"w:{w}" for w in dict.fromkeys(words)]


def build_title_index(items: list[LibraryItem]) -> dict[str, list[LibraryItem]]:
    index: dict[str, list[LibraryItem]] = {}
    for item in items:
        if item.spotify_id:
            index.setdefault(f"id:{item.spotify_id}", []).append(item)
        for key in _title_keys(item.title):
            index.setdefault(key, []).append(item)
    return index
