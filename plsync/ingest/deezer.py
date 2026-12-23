"""Public Deezer playlists, read through Deezer's open API (no account, no key).

A playlist is stored with the id ``dz-<number>`` and kind ``deezer``; its songs
get ids ``dz:<deezer track id>`` (the same ids Discover uses for Deezer songs).
The same safety rule as for Spotify applies: the list counts as complete only
when the number of songs read equals the number Deezer says the playlist has.
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from plsync.discovery.sources import SourceError
from plsync.ingest.spotify import ScrapeError
from plsync.models import ScrapeResult, Track

PREFIX = "dz-"
PAGE = 100
_ID_RE = re.compile(r"^dz-(\d{1,15})$")
_URL_RE = re.compile(r"^https?://(?:www\.)?deezer\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?playlist/(\d{1,15})(?:[/?#]|$)", re.I)
# Share links that redirect to a playlist page.
SHORT_HOSTS = ("deezer.page.link", "dzr.page.link", "link.deezer.com")


def is_deezer_link(value: str) -> bool:
    v = value.strip().lower()
    return bool(_ID_RE.match(v) or _URL_RE.match(v)) or any(f"//{h}/" in v for h in SHORT_HOSTS)


def normalize_deezer_playlist(value: str, client: httpx.Client | None = None) -> str:
    """``dz-<id>`` from a playlist link, a share link or an id. Share links are
    followed (only to deezer.com) to find the playlist."""
    value = value.strip()
    if m := _ID_RE.match(value):
        return value
    if m := _URL_RE.match(value):
        return PREFIX + m.group(1)
    if any(f"//{h}/" in value.lower() for h in SHORT_HOSTS):
        c = client or httpx.Client(timeout=10, follow_redirects=True, max_redirects=5,
                                   headers={"User-Agent": "plsync (self-hosted playlist sync)"})
        try:
            r = c.get(value)
            final = str(r.url)
        except httpx.HTTPError as exc:
            raise ValueError(f"could not open the Deezer share link: {exc}") from exc
        finally:
            if client is None:
                c.close()
        if m := _URL_RE.match(final):
            return PREFIX + m.group(1)
        raise ValueError("the Deezer share link doesn't lead to a playlist")
    raise ValueError(f"not a Deezer playlist link: {value!r}")


def deezer_playlist_url(playlist_id: str) -> str:
    return f"https://www.deezer.com/playlist/{playlist_id.removeprefix(PREFIX)}"


def to_track(item: dict[str, Any], position: int) -> Track:
    album = item.get("album") or {}
    return Track(
        spotify_id=f"dz:{item['id']}",
        artists=((item.get("artist") or {}).get("name") or "Unknown artist",),
        title=item.get("title") or item.get("title_short") or "",
        album=album.get("title") or "",
        duration_ms=int(item.get("duration") or 0) * 1000,
        position=position,
        track_number=None,
        cover_url=album.get("cover_xl") or album.get("cover_big"),
    )


def read_playlist(dz: Any, playlist_id: str) -> ScrapeResult:
    """Every song of a public playlist, page by page. ``dz`` is the Deezer
    client of ``plsync.discovery.sources`` (shared quota handling)."""
    try:
        return _read(dz, playlist_id)
    except (SourceError, httpx.HTTPError) as exc:
        raise ScrapeError(f"Deezer: {exc}") from exc


def _read(dz: Any, playlist_id: str) -> ScrapeResult:
    num = playlist_id.removeprefix(PREFIX)
    head = dz.api(f"playlist/{num}")
    if not head or not head.get("id"):
        raise ScrapeError("Deezer doesn't show this playlist (private, deleted or a wrong link)")
    total = int(head.get("nb_tracks") or 0)
    tracks: list[Track] = []
    seen: set[str] = set()
    warnings: list[str] = []
    index = 0
    while index < max(total, 1) and index < 10_000:
        page = dz.api(f"playlist/{num}/tracks", index=str(index), limit=str(PAGE))
        items = (page or {}).get("data") or []
        if not items:
            break
        for item in items:
            if not item.get("id"):
                continue
            if item.get("readable") is False:
                warnings.append(f"not available on Deezer in this country: {item.get('title')}")
            t = to_track(item, len(tracks))
            if t.spotify_id in seen:
                continue  # the same song twice in a playlist: kept once, like Spotify
            seen.add(t.spotify_id)
            tracks.append(t)
        index += len(items)
    read = index
    complete = read >= total
    if not complete:
        warnings.append(f"read {read} of {total} songs")
    return ScrapeResult(playlist_id=playlist_id, name=head.get("title") or playlist_id, tracks=tracks,
                        source="deezer", expected_total=total, complete=complete, warnings=warnings,
                        image_url=head.get("picture_xl") or head.get("picture_big"))
