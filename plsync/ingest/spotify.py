"""Scrape a *public* Spotify playlist without OAuth or API keys.

Strategy
--------
1. Primary: ``https://open.spotify.com/embed/playlist/<id>`` is server-rendered
   by Next.js and carries the playlist in ``<script id="__NEXT_DATA__">``.
2. Fallback: the public page ``https://open.spotify.com/playlist/<id>`` exposes
   OpenGraph ``music:song`` meta tags (track URLs only); each track's public
   page is then read for title / artists / duration.
3. The public playlist page is also read for the advertised track count so we
   can prove the list is complete.

Known limits (all detected, logged, and surfaced in ``ScrapeResult``)
-------------------------------------------------------------------
* The embed historically returns at most ~100 items for long playlists.
* The embed track list carries no album names or track numbers; they are
  filled in by ``enrich_track`` from the track's public page (cached by the
  caller so each track is enriched once).
* Spotify can change either page at any time. Structural failures raise
  ``ScrapeStructureError``; they never produce a silently-empty list.
* Local files and podcast episodes in a playlist have no track page; they are
  skipped with a warning and the result is marked incomplete.

A result whose completeness cannot be proven has ``complete=False``. The sync
manager refuses to act on it unless ALLOW_PARTIAL_PLAYLIST is set, and even
then it never deletes anything based on it.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field, ValidationError, field_validator

from plsync.common.retry import request_with_retry
from plsync.config import SpotifyConfig
from plsync.models import ScrapeResult, Track

log = logging.getLogger(__name__)

SPOTIFY_ID_RE = re.compile(r"^[0-9A-Za-z]{22}$")
_PLAYLIST_URL_RE = re.compile(
    r"open\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?(?:embed/)?playlist/([0-9A-Za-z]{22})"
)
_PLAYLIST_URI_RE = re.compile(r"^spotify:(?:user:[^:]+:)?playlist:([0-9A-Za-z]{22})$")
_TRACK_URI_RE = re.compile(r"^spotify:track:([0-9A-Za-z]{22})$")
_TRACK_URL_RE = re.compile(r"open\.spotify\.com/(?:intl-[a-z-]+/)?track/([0-9A-Za-z]{22})")
_ALBUM_URL_RE = re.compile(r"open\.spotify\.com/(?:intl-[a-z-]+/)?album/([0-9A-Za-z]{22})")
_COUNT_RE = re.compile(r"(\d[\d,.  ]*)\s*(?:songs?|items?|tracks?)\b", re.IGNORECASE)
# "Thriller - Song, Lyrics, and Music Video by Michael Jackson | Spotify"
# (older pages: "Thriller - song and lyrics by Michael Jackson | Spotify")
_TITLE_BY_RE = re.compile(
    r"^(?P<title>.+?) - (?:song|single|track)\b[^|]*?\bby (?P<artists>.+?) \| Spotify$",
    re.IGNORECASE,
)

EMBED_URL = "https://open.spotify.com/embed/playlist/{id}"
PAGE_URL = "https://open.spotify.com/playlist/{id}"
TRACK_URL = "https://open.spotify.com/track/{id}"


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------


class ScrapeError(RuntimeError):
    """Base class for scrape failures."""


class ScrapeStructureError(ScrapeError):
    """The page no longer has the structure we know how to parse."""


class ScrapeValidationError(ScrapeError):
    """Parsed data failed schema validation."""


# --------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------


def normalize_playlist_id(value: str) -> str:
    """Accept a playlist ID, ``spotify:playlist:`` URI, or open.spotify.com URL
    (including ``/intl-xx/`` and ``/embed/`` forms) and return the 22-char ID."""
    value = value.strip()
    if SPOTIFY_ID_RE.match(value):
        return value
    m = _PLAYLIST_URI_RE.match(value) or _PLAYLIST_URL_RE.search(value)
    if m:
        return m.group(1)
    raise ValueError(f"not a Spotify playlist URL, URI or ID: {value!r}")


def playlist_url(playlist_id: str) -> str:
    return PAGE_URL.format(id=playlist_id)


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace(" ", " ")).strip()


def split_artists(subtitle: str, nbsp_mode: bool | None = None) -> list[str]:
    """Split an embed ``subtitle`` into artist names.

    Spotify joins artists with ``",\\u00a0"`` (comma + no-break space) in the
    embed, which lets names containing a plain comma ("Tyler, The Creator")
    survive. ``nbsp_mode`` says whether that convention was seen anywhere in
    the playlist; if so, plain ", " is never treated as a separator. If it is
    unknown and absent, we fall back to splitting on ", " (documented limit).
    """
    if nbsp_mode is None:
        nbsp_mode = ", " in subtitle
    if nbsp_mode:
        parts = subtitle.split(", ")
    else:
        parts = subtitle.split(", ")
    return [_clean_text(p) for p in parts if _clean_text(p)]


def extract_next_data(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if tag is None or not tag.string:
        raise ScrapeStructureError("embed page has no __NEXT_DATA__ script")
    try:
        data = json.loads(tag.string)
    except json.JSONDecodeError as exc:
        raise ScrapeStructureError(f"__NEXT_DATA__ is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ScrapeStructureError("__NEXT_DATA__ is not a JSON object")
    return data


def _dig(data: Any, *path: str) -> Any:
    cur = data
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            raise ScrapeStructureError(f"__NEXT_DATA__ missing key path {'/'.join(path)}")
        cur = cur[key]
    return cur


@dataclass
class EmbedParse:
    name: str
    tracks: list[Track]
    raw_count: int  # entries in the embed list, including skipped ones
    skipped: list[str]
    image_url: str | None = None


_IMAGE_HOSTS = ("https://i.scdn.co/", "https://mosaic.scdn.co/", "https://image-cdn-ak.spotifycdn.com/",
                "https://image-cdn-fa.spotifycdn.com/")
_PREVIEW_HOSTS = ("https://p.scdn.co/",)


def _safe_url(value: Any, hosts: tuple[str, ...]) -> str | None:
    """Only keep https URLs on Spotify's own CDNs (they are fetched later)."""
    return value if isinstance(value, str) and value.startswith(hosts) else None


def _opt(data: Any, *path: str) -> Any:
    """Like _dig, for optional fields: None instead of an error."""
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _embed_image(entity: dict[str, Any]) -> str | None:
    sources = _opt(entity, "coverArt", "sources")
    if not isinstance(sources, list):
        return None
    best = None
    for src in sources:
        if isinstance(src, dict) and (url := _safe_url(src.get("url"), _IMAGE_HOSTS)):
            width = src.get("width") or 0
            if best is None or (isinstance(width, int) and width > best[0]):
                best = (width if isinstance(width, int) else 0, url)
    return best[1] if best else None


def parse_embed_next_data(data: dict[str, Any]) -> EmbedParse:
    """Turn embed ``__NEXT_DATA__`` into tracks. Pure; raises
    ScrapeStructureError if the expected structure is not there."""
    entity = _dig(data, "props", "pageProps", "state", "data", "entity")
    if not isinstance(entity, dict):
        raise ScrapeStructureError("entity is not an object")
    if entity.get("type") not in (None, "playlist"):
        raise ScrapeStructureError(f"entity type is {entity.get('type')!r}, expected playlist")
    name = entity.get("name") or entity.get("title")
    if not isinstance(name, str) or not name.strip():
        raise ScrapeStructureError("playlist entity has no name/title")
    track_list = entity.get("trackList")
    if not isinstance(track_list, list):
        raise ScrapeStructureError("playlist entity has no trackList array")

    tracks: list[Track] = []
    skipped: list[str] = []
    nbsp_mode = any(
        isinstance(i, dict) and ", " in str(i.get("subtitle", "")) for i in track_list
    )
    for index, item in enumerate(track_list):
        if not isinstance(item, dict):
            raise ScrapeStructureError(f"trackList[{index}] is not an object")
        uri = item.get("uri", "")
        m = _TRACK_URI_RE.match(uri) if isinstance(uri, str) else None
        if not m:
            skipped.append(f"position {index}: unsupported item {uri!r} (local file or episode?)")
            continue
        title = item.get("title") or item.get("name")
        if isinstance(item.get("artists"), list):
            artists = [
                _clean_text(a.get("name", ""))
                for a in item["artists"]
                if isinstance(a, dict) and a.get("name")
            ]
        else:
            artists = split_artists(str(item.get("subtitle", "")), nbsp_mode)
        duration = item.get("duration")
        if duration is None and isinstance(item.get("duration_ms"), int):
            duration = item["duration_ms"]
        tracks.append(
            Track(
                spotify_id=m.group(1),
                artists=tuple(artists),
                title=_clean_text(str(title or "")),
                album=None,
                duration_ms=int(duration) if isinstance(duration, (int, float)) else 0,
                position=index,
                preview_url=_safe_url(_opt(item, "audioPreview", "url"), _PREVIEW_HOSTS),
            )
        )
    return EmbedParse(name=_clean_text(name), tracks=tracks, raw_count=len(track_list),
                      skipped=skipped, image_url=_embed_image(entity))


def _meta(soup: BeautifulSoup, key: str) -> list[str]:
    values: list[str] = []
    for tag in soup.find_all("meta"):
        if tag.get("name") == key or tag.get("property") == key:
            content = tag.get("content")
            if isinstance(content, str):
                values.append(content)
    return values


def parse_count(text: str) -> int | None:
    m = _COUNT_RE.search(text.replace(" ", " "))
    if not m:
        return None
    digits = re.sub(r"[^\d]", "", m.group(1))
    return int(digits) if digits else None


@dataclass
class PageParse:
    name: str | None
    track_ids: list[str]
    expected_total: int | None


def parse_playlist_page(html: str) -> PageParse:
    """Parse the public playlist page's metadata. Pure."""
    soup = BeautifulSoup(html, "html.parser")
    titles = _meta(soup, "og:title")
    name = _clean_text(titles[0]) if titles else None

    total: int | None = None
    for raw in _meta(soup, "music:song_count"):
        if raw.strip().isdigit():
            total = int(raw.strip())
            break
    if total is None:
        for desc in _meta(soup, "og:description") + _meta(soup, "description"):
            total = parse_count(desc)
            if total is not None:
                break

    ids: list[str] = []
    for url in _meta(soup, "music:song"):
        m = _TRACK_URL_RE.search(url)
        if m:
            ids.append(m.group(1))
    return PageParse(name=name, track_ids=ids, expected_total=total)


@dataclass
class TrackPageParse:
    title: str | None
    artists: list[str]
    duration_ms: int | None
    album_id: str | None
    album_name: str | None
    track_number: int | None
    disc_number: int | None
    image_url: str | None = None


def parse_track_page(html: str) -> TrackPageParse:
    """Parse a public track page's OpenGraph metadata. Pure."""
    soup = BeautifulSoup(html, "html.parser")
    og_title = _meta(soup, "og:title")
    title = _clean_text(og_title[0]) if og_title else None

    # Best source: one music:musician_description per artist (exact names).
    artists = [_clean_text(a) for a in _meta(soup, "music:musician_description") if a.strip()]
    if not artists:
        page_title = soup.title.string if soup.title and soup.title.string else ""
        m = _TITLE_BY_RE.match(_clean_text(page_title))
        if m:
            artists = [a.strip() for a in m.group("artists").split(", ") if a.strip()]
            if title is None:
                title = m.group("title").strip()

    # og:description is "Artist · Album · Song · Year" on current pages.
    album_name: str | None = None
    desc = _meta(soup, "og:description")
    if desc:
        parts = [_clean_text(p) for p in desc[0].split("·")]
        if len(parts) >= 4 and parts[-2].lower() in {"song", "single"}:
            album_name = parts[1] or None
            if not artists and parts[0]:
                artists = [parts[0]]

    duration_ms: int | None = None
    for raw in _meta(soup, "music:duration"):
        if raw.strip().isdigit():
            duration_ms = int(raw.strip()) * 1000
            break

    album_id = None
    for raw in _meta(soup, "music:album"):
        am = _ALBUM_URL_RE.search(raw)
        if am:
            album_id = am.group(1)
            break

    def _first_int(key: str) -> int | None:
        for raw in _meta(soup, key):
            if raw.strip().isdigit():
                return int(raw.strip())
        return None

    return TrackPageParse(
        title=title,
        artists=artists,
        duration_ms=duration_ms,
        album_id=album_id,
        album_name=album_name,
        track_number=_first_int("music:album:track"),
        disc_number=_first_int("music:album:disc"),
        image_url=next((u for u in (_safe_url(i, _IMAGE_HOSTS) for i in _meta(soup, "og:image")) if u), None),
    )


def parse_album_page(html: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    titles = _meta(soup, "og:title")
    return _clean_text(titles[0]) if titles else None


# --------------------------------------------------------------------------
# Schema validation and completeness
# --------------------------------------------------------------------------


class _TrackSchema(BaseModel):
    spotify_id: str = Field(pattern=r"^[0-9A-Za-z]{22}$")
    artists: list[str] = Field(min_length=1)
    title: str = Field(min_length=1)
    album: str | None
    duration_ms: int = Field(gt=0, lt=6 * 60 * 60 * 1000)
    position: int = Field(ge=0)

    @field_validator("artists")
    @classmethod
    def _non_empty_names(cls, v: list[str]) -> list[str]:
        if any(not a.strip() for a in v):
            raise ValueError("artist names must be non-empty")
        return v


def validate_tracks(tracks: list[Track]) -> None:
    """Raise ScrapeValidationError if any track is malformed or positions are
    not strictly increasing."""
    errors: list[str] = []
    last_pos = -1
    for t in tracks:
        try:
            _TrackSchema(
                spotify_id=t.spotify_id,
                artists=list(t.artists),
                title=t.title,
                album=t.album,
                duration_ms=t.duration_ms,
                position=t.position,
            )
        except ValidationError as exc:
            errors.append(f"position {t.position} ({t.spotify_id}): {exc.errors()[0]['msg']} "
                          f"[{'.'.join(str(p) for p in exc.errors()[0]['loc'])}]")
        if t.position <= last_pos:
            errors.append(f"position {t.position} is not after {last_pos}")
        last_pos = t.position
    if errors:
        preview = "; ".join(errors[:5])
        more = f" (+{len(errors) - 5} more)" if len(errors) > 5 else ""
        raise ScrapeValidationError(f"{len(errors)} invalid track(s): {preview}{more}")


def parse_browser_payload(data: dict[str, Any]) -> tuple[str, list[Track], int | None, int]:
    """Convert the browser sidecar's JSON to Tracks (pure)."""
    tracks = [
        Track(
            spotify_id=str(t["spotify_id"]),
            artists=tuple(str(a) for a in t["artists"]),
            title=str(t["title"]),
            album=None if t.get("album") is None else str(t["album"]),
            duration_ms=int(t["duration_ms"]),
            position=i,
            track_number=None if t.get("track_number") is None else int(t["track_number"]),
            disc_number=None if t.get("disc_number") is None else int(t["disc_number"]),
        )
        for i, t in enumerate(data["tracks"])
    ]
    total = data.get("total")
    return str(data.get("name") or ""), tracks, (None if total is None else int(total)), int(data.get("skipped") or 0)


def assess_completeness(
    raw_count: int,
    skipped: int,
    expected_total: int | None,
    truncation_limit: int,
) -> tuple[bool, list[str]]:
    """Decide whether a scraped list can be trusted as the whole playlist.
    Pure; returns (complete, warnings)."""
    warnings: list[str] = []
    complete = True
    if expected_total is not None:
        if raw_count < expected_total:
            complete = False
            warnings.append(
                f"got {raw_count} of {expected_total} tracks; the source truncated the playlist"
            )
        elif raw_count > expected_total:
            warnings.append(
                f"got {raw_count} tracks but the page advertises {expected_total}; "
                "the advertised count is probably stale"
            )
    else:
        if raw_count == 0:
            complete = False
            warnings.append("scrape returned 0 tracks and the real total is unknown")
        elif raw_count >= truncation_limit:
            complete = False
            warnings.append(
                f"got {raw_count} tracks (>= the known truncation limit of {truncation_limit}) "
                "and the real total could not be read; assuming truncation"
            )
        else:
            warnings.append("advertised track count not found; completeness unverified")
    if skipped:
        complete = False
        warnings.append(f"{skipped} item(s) are local files or episodes and cannot be mirrored")
    return complete, warnings


# --------------------------------------------------------------------------
# Network client
# --------------------------------------------------------------------------


class SpotifyScraper:
    def __init__(self, config: SpotifyConfig, client: httpx.Client | None = None) -> None:
        self.config = config
        self._client = client or httpx.Client(
            timeout=config.timeout_s,
            follow_redirects=True,
            headers={
                "User-Agent": config.user_agent,
                "Accept-Language": "en-US,en;q=0.9",
                "Accept": "text/html,application/xhtml+xml",
            },
        )
        self._album_cache: dict[str, str | None] = {}

    def close(self) -> None:
        self._client.close()

    def _get(self, url: str) -> str:
        return request_with_retry(self._client, "GET", url).text

    def _expected_total(self, playlist_id: str) -> tuple[int | None, PageParse | None]:
        try:
            page = parse_playlist_page(self._get(PAGE_URL.format(id=playlist_id)))
        except (httpx.HTTPError, ScrapeError) as exc:
            log.warning("could not read public playlist page for %s: %s", playlist_id, exc)
            return None, None
        return page.expected_total, page

    def scrape(self, playlist: str, on_progress: Callable[[str], None] | None = None) -> ScrapeResult:
        """Scrape a playlist. Never returns a list it has not validated; the
        ``complete`` flag says whether it is provably the whole playlist.
        ``on_progress`` receives short sentences for the UI."""
        say = on_progress or (lambda _m: None)
        playlist_id = normalize_playlist_id(playlist)
        say("Reading the public playlist page (name and track count)")
        expected_total, page = self._expected_total(playlist_id)
        if expected_total is not None:
            say(f"Spotify lists {expected_total} track(s)")
        warnings: list[str] = []
        say("Reading the track list")

        try:
            embed = parse_embed_next_data(
                extract_next_data(self._get(EMBED_URL.format(id=playlist_id)))
            )
            name, tracks, raw_count, skipped = embed.name, embed.tracks, embed.raw_count, embed.skipped
            image_url = embed.image_url
            source = "embed"
        except (httpx.HTTPError, ScrapeStructureError) as exc:
            log.warning("embed strategy failed for %s (%s); falling back to public page",
                        playlist_id, exc)
            warnings.append(f"embed failed: {exc}")
            say("The track list could not be read; trying the public page instead")
            if page is None:
                raise ScrapeError(f"both strategies failed for playlist {playlist_id}") from exc
            name, tracks, raw_count, skipped = self._from_page(playlist_id, page)
            image_url = None
            source = "page"

        for msg in skipped:
            log.warning("playlist %s: skipped %s", playlist_id, msg)
        validate_tracks(tracks)

        complete, completeness_warnings = assess_completeness(
            raw_count, len(skipped), expected_total, self.config.embed_truncation_limit
        )
        warnings.extend(completeness_warnings)
        for w in completeness_warnings:
            log.warning("playlist %s (%s): %s", playlist_id, name, w)

        say(f"Got {len(tracks)} track(s) from the {'embed' if source == 'embed' else 'public page'}")
        if not complete and self.config.browser_url:
            say(f"Spotify only shows the first {len(tracks)} here; opening the full playlist in a "
                "headless browser (this can take 15–60 s)")
            browsed = self._from_browser(playlist_id)
            if browsed is None:
                say("The headless browser could not read the playlist")
            if browsed is not None:
                b_name, b_tracks, b_total, b_skipped = browsed
                validate_tracks(b_tracks)
                accounted = len(b_tracks) + b_skipped
                b_complete = b_total is not None and accounted >= b_total and bool(b_tracks)
                b_warnings = warnings + ["full playlist read through the browser sidecar"]
                if b_skipped:
                    b_warnings.append(f"{b_skipped} item(s) are not mirrorable tracks")
                if not b_complete:
                    b_warnings.append(
                        f"browser sidecar returned {accounted} of {b_total} items")
                say(f"The headless browser returned {len(b_tracks)} track(s)")
                if b_complete or len(b_tracks) > len(tracks):
                    previews = {t.spotify_id: t.preview_url for t in tracks if t.preview_url}
                    b_tracks = [replace(t, preview_url=t.preview_url or previews.get(t.spotify_id))
                                for t in b_tracks]
                    log.info("playlist %s (%s): browser sidecar returned %d tracks (total %s)",
                             playlist_id, b_name, len(b_tracks), b_total)
                    return ScrapeResult(
                        playlist_id=playlist_id,
                        name=b_name or name,
                        tracks=b_tracks,
                        source="browser",
                        expected_total=b_total,
                        complete=b_complete,
                        warnings=b_warnings,
                        image_url=image_url,
                    )

        return ScrapeResult(
            playlist_id=playlist_id,
            name=name,
            tracks=tracks,
            source=source,
            expected_total=expected_total,
            complete=complete,
            warnings=warnings,
            image_url=image_url,
        )

    def _from_browser(
        self, playlist_id: str
    ) -> tuple[str, list[Track], int | None, int] | None:
        """Ask the browser sidecar for the whole playlist. None on any failure
        (the caller then keeps the truncated result and its safety rules)."""
        try:
            resp = httpx.get(
                f"{self.config.browser_url}/playlist/{playlist_id}",
                timeout=self.config.browser_timeout_s,
            )
            resp.raise_for_status()
            return parse_browser_payload(resp.json())
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            log.warning("browser sidecar failed for %s: %s", playlist_id, exc)
            return None

    def _from_page(
        self, playlist_id: str, page: PageParse
    ) -> tuple[str, list[Track], int, list[str]]:
        if not page.track_ids:
            raise ScrapeStructureError("public page lists no music:song entries")
        tracks: list[Track] = []
        for position, track_id in enumerate(page.track_ids):
            time.sleep(self.config.request_delay_s)
            info = parse_track_page(self._get(TRACK_URL.format(id=track_id)))
            album = info.album_name
            if info.album_id and album is None:
                album = self._album_name(info.album_id)
            tracks.append(
                Track(
                    spotify_id=track_id,
                    artists=tuple(info.artists),
                    title=info.title or "",
                    album=album,
                    duration_ms=info.duration_ms or 0,
                    position=position,
                    track_number=info.track_number,
                    disc_number=info.disc_number,
                )
            )
        return page.name or playlist_id, tracks, len(page.track_ids), []

    def _album_name(self, album_id: str) -> str | None:
        if album_id not in self._album_cache:
            try:
                self._album_cache[album_id] = parse_album_page(
                    self._get(f"https://open.spotify.com/album/{album_id}")
                )
            except httpx.HTTPError as exc:
                log.warning("could not read album page %s: %s", album_id, exc)
                self._album_cache[album_id] = None
        return self._album_cache[album_id]

    def track(self, track_id: str) -> Track:
        """One song from its public track page (for the Inbox)."""
        info = parse_track_page(self._get(TRACK_URL.format(id=track_id)))
        if not info.title or not info.artists or not info.duration_ms:
            raise ScrapeError("the Spotify track page didn't show the song's name and length")
        album = info.album_name or (self._album_name(info.album_id) if info.album_id else None)
        return Track(spotify_id=track_id, artists=tuple(info.artists), title=info.title, album=album,
                     duration_ms=info.duration_ms, position=0, track_number=info.track_number,
                     disc_number=info.disc_number, cover_url=info.image_url)

    def enrich_track(self, track: Track) -> Track:
        """Fill album / track number / cover from the track's public page. Best
        effort: on failure the track is returned unchanged. ``cover_url`` comes
        back as "" when the page has no usable image (so it isn't asked again)."""
        if track.album and track.track_number and track.cover_url is not None:
            return track
        time.sleep(self.config.request_delay_s)
        try:
            info = parse_track_page(self._get(TRACK_URL.format(id=track.spotify_id)))
        except httpx.HTTPError as exc:
            log.warning("enrichment failed for %s: %s", track.spotify_id, exc)
            return track
        album = track.album or info.album_name
        if album is None and info.album_id:
            album = self._album_name(info.album_id)
        return replace(
            track,
            album=album,
            track_number=track.track_number or info.track_number,
            disc_number=track.disc_number or info.disc_number,
            cover_url=track.cover_url or info.image_url or "",
        )


def main(argv: list[str] | None = None) -> int:
    """``python -m plsync.ingest.spotify <url> [--enrich]`` prints the scrape
    as JSON. Exit code 2 if the list is not provably complete."""
    import argparse
    import sys

    from plsync.common.logging_setup import configure_logging

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("playlist", help="playlist URL, URI or ID")
    parser.add_argument("--enrich", action="store_true", help="fetch album names per track")
    args = parser.parse_args(argv)
    configure_logging("INFO", stream=sys.stderr)  # stdout carries the JSON
    scraper = SpotifyScraper(SpotifyConfig())
    try:
        result = scraper.scrape(args.playlist)
        if args.enrich:
            result.tracks = [scraper.enrich_track(t) for t in result.tracks]
    finally:
        scraper.close()
    sys.stdout.write(result.to_json() + "\n")
    return 0 if result.complete else 2


if __name__ == "__main__":
    raise SystemExit(main())
