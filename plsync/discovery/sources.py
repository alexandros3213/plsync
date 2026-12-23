"""Where Discovery gets its signals and suggestions. All free, no Spotify API.

* **Navidrome** (your server): play counts per song and starred items, via the
  Subsonic API (``search3`` pages, ``getStarred2``, ``getArtists`` for artist
  MusicBrainz IDs). Verified on the Pi on 2026-11-19: 483 of 500 songs carried
  a ``playCount``.
* **Deezer** (public API, no account or key): related artists, an artist's top
  tracks with duration/album/cover, and 30 s previews. The default source.
* **ListenBrainz**: similar artists and a user's top artists are public; an
  artist's most played recordings (``/1/popularity/...``) now answers 401
  without a user token for anything not already cached (seen 2026-11-19), so a
  token (free, from your ListenBrainz settings page) is needed for that.
* **Last.fm** (optional, needs your free API key): similar artists and your
  top artists.
"""

from __future__ import annotations

from plsync import __version__

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from plsync.config import NavidromeConfig
from plsync.resolve.scoring import fold
from plsync.sync.navidrome import subsonic_auth_params

log = logging.getLogger(__name__)

UA = f"plsync/{__version__} (self-hosted playlist sync)"
# The algorithm ListenBrainz's own "similar artists" pages use.
LB_SIMILAR_ALGORITHM = ("session_based_days_7500_session_300_contribution_5_threshold_10_"
                        "limit_100_filter_True_skip_30")


class SourceError(RuntimeError):
    pass


@dataclass
class ArtistSignal:
    name: str
    mbid: str | None
    weight: float
    detail: str  # e.g. "you played 42 times"


@dataclass
class SimilarArtist:
    name: str
    ref: str | None   # artist MBID (ListenBrainz/Last.fm) or Deezer id
    score: float      # 0..1 relative to the most similar one


@dataclass
class Recording:
    id: str                 # "mb:<recording mbid>" or "dz:<deezer track id>"
    title: str
    artist: str
    artist_ref: str | None
    album: str | None
    length_ms: int | None
    popularity: float       # 0..1 within the artist
    release_mbid: str | None = None
    cover_url: str | None = None
    preview_ref: str | None = None  # "deezer:<id>": Deezer preview links expire


class _Http:
    def __init__(self, client: httpx.Client | None, min_interval_s: float,
                 sleep: Callable[[float], None] = time.sleep, headers: dict[str, str] | None = None) -> None:
        self._client = client or httpx.Client(timeout=20, headers={"User-Agent": UA, **(headers or {})})
        self._interval, self._sleep, self._last = min_interval_s, sleep, -1e9

    def close(self) -> None:
        self._client.close()

    def get(self, url: str, params: dict[str, Any] | None = None) -> Any:
        for attempt in range(3):
            wait = self._last + self._interval - time.monotonic()
            if wait > 0:
                self._sleep(wait)
            self._last = time.monotonic()
            try:
                r = self._client.get(url, params=params)
            except httpx.HTTPError as exc:
                if attempt == 2:
                    raise SourceError(str(exc)) from exc
                self._sleep(2 ** attempt)
                continue
            if r.status_code in (429, 503):
                self._sleep(2 ** (attempt + 1))
                continue
            if r.status_code == 401:
                raise SourceError("needs a login token (add it under Settings > Credentials)")
            if r.status_code in (204, 404):
                return None
            if r.status_code >= 400:
                raise SourceError(f"HTTP {r.status_code}")
            return r.json()
        raise SourceError("rate limited; try again later")


# ---------------------------------------------------------------- Navidrome

class NavidromeSignals:
    def __init__(self, cfg: NavidromeConfig, client: httpx.Client | None = None) -> None:
        self.cfg = cfg
        self._client = client or httpx.Client(timeout=30)

    def close(self) -> None:
        self._client.close()

    def _call(self, endpoint: str, **params: str) -> dict[str, Any]:
        r = self._client.get(f"{self.cfg.base_url}/rest/{endpoint}",
                             params={**subsonic_auth_params(self.cfg.username, self.cfg.password), **params})
        r.raise_for_status()
        body = r.json().get("subsonic-response", {})
        if body.get("status") != "ok":
            raise SourceError(f"Navidrome {endpoint}: {body.get('error', {}).get('message', 'error')}")
        return body

    def artist_mbids(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for index in self._call("getArtists").get("artists", {}).get("index", []):
            for a in index.get("artist", []):
                if a.get("musicBrainzId"):
                    out[fold(a.get("name", ""))] = a["musicBrainzId"]
        return out

    def plays(self, max_songs: int = 20000) -> list[ArtistSignal]:
        """Play counts summed per artist."""
        totals: dict[str, list[Any]] = {}
        offset = 0
        while offset < max_songs:
            songs = self._call("search3", query="", songCount="500", songOffset=str(offset),
                               artistCount="0", albumCount="0").get("searchResult3", {}).get("song", [])
            for s in songs:
                n = int(s.get("playCount") or 0)
                if n and s.get("artist"):
                    entry = totals.setdefault(fold(s["artist"]), [s["artist"], 0])
                    entry[1] += n
            if len(songs) < 500:
                break
            offset += 500
        mbids = self.artist_mbids() if totals else {}
        return [ArtistSignal(name, mbids.get(key), float(n), f"you played them {n} time{'s' if n != 1 else ''}")
                for key, (name, n) in totals.items()]

    def rated_songs(self, max_songs: int = 50000) -> list[dict[str, Any]]:
        """Songs you rated or starred: artist, title, rating (0-5), starred."""
        out: list[dict[str, Any]] = []
        offset = 0
        while offset < max_songs:
            songs = self._call("search3", query="", songCount="500", songOffset=str(offset),
                               artistCount="0", albumCount="0").get("searchResult3", {}).get("song", [])
            for s in songs:
                rating, starred = int(s.get("userRating") or 0), bool(s.get("starred"))
                if (rating or starred) and s.get("title"):
                    out.append({"artist": s.get("artist") or "", "title": s["title"], "rating": rating,
                                "starred": starred})
            if len(songs) < 500:
                break
            offset += 500
        return out

    def song_plays(self, max_songs: int = 50000) -> dict[str, int]:
        """Play counts per song (weekly.song_key: artist + title), for Wrapped."""
        from plsync.sync.weekly import song_key

        out: dict[str, int] = {}
        offset = 0
        while offset < max_songs:
            songs = self._call("search3", query="", songCount="500", songOffset=str(offset),
                               artistCount="0", albumCount="0").get("searchResult3", {}).get("song", [])
            for s in songs:
                n = int(s.get("playCount") or 0)
                if n and s.get("title"):
                    key = song_key(s.get("artist") or "", s["title"])
                    out[key] = out.get(key, 0) + n
            if len(songs) < 500:
                break
            offset += 500
        return out

    def playlists(self) -> list[dict[str, str]]:
        """Navidrome's playlists: id and name."""
        rows = self._call("getPlaylists").get("playlists", {}).get("playlist", [])
        return [{"id": str(p["id"]), "name": p.get("name") or ""} for p in rows if p.get("id")]

    def playlists_full(self) -> list[dict[str, Any]]:
        """Navidrome's playlists with owner and song count (vision 9)."""
        rows = self._call("getPlaylists").get("playlists", {}).get("playlist", [])
        return [{"id": str(p["id"]), "name": p.get("name") or "", "owner": p.get("owner") or "",
                 "songs": int(p.get("songCount") or 0), "changed": p.get("changed") or ""}
                for p in rows if p.get("id")]

    def playlist_songs(self, playlist_id: str) -> list[dict[str, Any]]:
        """The songs of one playlist, in order: id, artist, title, path and
        MusicBrainz recording id (OpenSubsonic; may be missing)."""
        entries = self._call("getPlaylist", id=playlist_id).get("playlist", {}).get("entry", [])
        return [{"id": str(e.get("id") or ""), "artist": e.get("artist") or "", "title": e.get("title") or "",
                 "path": e.get("path") or "", "mbid": e.get("musicBrainzId") or "",
                 "duration": int(e.get("duration") or 0)} for e in entries]

    def create_playlist(self, name: str) -> str:
        body = self._call("createPlaylist", name=name)
        pl = body.get("playlist") or {}
        if pl.get("id"):
            return str(pl["id"])
        for p in self.playlists():  # older servers answer without the playlist
            if p["name"] == name:
                return p["id"]
        raise SourceError(f"Navidrome did not create the playlist {name!r}")

    def remove_from_playlist(self, playlist_id: str, indexes: list[int]) -> None:
        """Remove entries by position (Subsonic ``songIndexToRemove``)."""
        if not indexes:
            return
        r = self._client.get(f"{self.cfg.base_url}/rest/updatePlaylist",
                             params=[*subsonic_auth_params(self.cfg.username, self.cfg.password).items(),
                                     ("playlistId", playlist_id),
                                     *(("songIndexToRemove", str(i)) for i in sorted(set(indexes)))])
        r.raise_for_status()
        body = r.json().get("subsonic-response", {})
        if body.get("status") != "ok":
            raise SourceError(f"Navidrome updatePlaylist: {body.get('error', {}).get('message', 'error')}")

    def starred_song_keys(self) -> set[str]:
        """Starred songs as weekly.song_key()s (artist + title; Navidrome may
        report made-up paths, so paths are not compared)."""
        from plsync.sync.weekly import song_key

        songs = self._call("getStarred2").get("starred2", {}).get("song", [])
        return {song_key(s.get("artist") or "", s.get("title") or "") for s in songs if s.get("title")}

    def starred(self) -> list[ArtistSignal]:
        st = self._call("getStarred2").get("starred2", {})
        weights: dict[str, list[Any]] = {}
        for kind, w in (("artist", 5.0), ("album", 3.0), ("song", 1.0)):
            for item in st.get(kind, []):
                name = item.get("name") if kind == "artist" else item.get("artist")
                if name:
                    entry = weights.setdefault(fold(name), [name, 0.0])
                    entry[1] += w
        mbids = self.artist_mbids() if weights else {}
        return [ArtistSignal(name, mbids.get(key), w, "you starred them") for key, (name, w) in weights.items()]


# ---------------------------------------------------------------- ListenBrainz

class ListenBrainz:
    def __init__(self, api_url: str = "https://api.listenbrainz.org",
                 labs_url: str = "https://labs.api.listenbrainz.org",
                 client: httpx.Client | None = None, *, token: str = "", min_interval_s: float = 0.3,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.api_url, self.labs_url = api_url.rstrip("/"), labs_url.rstrip("/")
        self.has_token = bool(token)
        headers = {"Authorization": f"Token {token}"} if token else None
        self.http = _Http(client, min_interval_s, sleep, headers)

    def close(self) -> None:
        self.http.close()

    def similar_artists(self, artist_mbid: str, limit: int = 25) -> list[SimilarArtist]:
        data = self.http.get(f"{self.labs_url}/similar-artists/json",
                             {"artist_mbids": artist_mbid, "algorithm": LB_SIMILAR_ALGORITHM}) or []
        rows = [d for d in data if isinstance(d, dict) and d.get("artist_mbid") != artist_mbid][:limit]
        top = max((float(d.get("score") or 0) for d in rows), default=0) or 1.0
        return [SimilarArtist(d.get("name", ""), d.get("artist_mbid"), float(d.get("score") or 0) / top)
                for d in rows if d.get("name")]

    def top_recordings(self, artist_mbid: str) -> list[Recording]:
        data = self.http.get(f"{self.api_url}/1/popularity/top-recordings-for-artist/{artist_mbid}") or []
        top = max((float(d.get("total_listen_count") or 0) for d in data), default=0) or 1.0
        out = []
        for d in data:
            if not d.get("recording_mbid") or not d.get("recording_name"):
                continue
            release = d.get("caa_release_mbid") or d.get("release_mbid")
            out.append(Recording(
                id=f"mb:{d['recording_mbid']}", title=d["recording_name"], artist=d.get("artist_name", ""),
                artist_ref=(d.get("artist_mbids") or [None])[0], album=d.get("release_name"),
                length_ms=d.get("length") if isinstance(d.get("length"), int) else None,
                popularity=float(d.get("total_listen_count") or 0) / top, release_mbid=release,
                cover_url=f"https://coverartarchive.org/release/{release}/front-500" if release else None))
        return out

    def user_top_artists(self, user: str, count: int = 50) -> list[ArtistSignal]:
        data = self.http.get(f"{self.api_url}/1/stats/user/{user}/artists",
                             {"range": "quarter", "count": str(count)})
        artists = ((data or {}).get("payload") or {}).get("artists") or []
        return [ArtistSignal(a.get("artist_name", ""), a.get("artist_mbid"), float(a.get("listen_count") or 0),
                             f"{a.get('listen_count', 0)} listens on ListenBrainz")
                for a in artists if a.get("artist_name")]


# ---------------------------------------------------------------- Last.fm

class LastFm:
    URL = "https://ws.audioscrobbler.com/2.0/"

    def __init__(self, api_key: str, client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        if not api_key:
            raise SourceError("Last.fm needs an API key (Settings > Credentials)")
        self.api_key = api_key
        self.http = _Http(client, 0.25, sleep)

    def close(self) -> None:
        self.http.close()

    def _get(self, method: str, **params: str) -> dict[str, Any]:
        data = self.http.get(self.URL, {"method": method, "api_key": self.api_key, "format": "json",
                                        **params}) or {}
        if "error" in data:
            raise SourceError(f"Last.fm {method}: {data.get('message', data['error'])}")
        return data

    def similar_artists(self, name: str, mbid: str | None = None, limit: int = 25) -> list[SimilarArtist]:
        params = {"mbid": mbid} if mbid else {"artist": name}
        rows = self._get("artist.getsimilar", limit=str(limit), autocorrect="1", **params) \
            .get("similarartists", {}).get("artist", [])
        return [SimilarArtist(a.get("name", ""), a.get("mbid") or None, float(a.get("match") or 0))
                for a in rows if a.get("name")]

    def user_top_artists(self, user: str, count: int = 50) -> list[ArtistSignal]:
        rows = self._get("user.gettopartists", user=user, period="3month", limit=str(count)) \
            .get("topartists", {}).get("artist", [])
        return [ArtistSignal(a.get("name", ""), a.get("mbid") or None, float(a.get("playcount") or 0),
                             f"{a.get('playcount', 0)} scrobbles on Last.fm") for a in rows if a.get("name")]


# ---------------------------------------------------------------- Deezer

class Deezer:
    """Deezer's public API: no account, no key. Quota ~50 requests / 5 s."""

    API = "https://api.deezer.com"

    def __init__(self, client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.http = _Http(client, 0.12, sleep)
        self._sleep = sleep
        self._artists: dict[str, tuple[int, str] | None] = {}

    def close(self) -> None:
        self.http.close()

    def _get(self, path: str, **params: str) -> dict[str, Any]:
        for _attempt in range(3):
            data = self.http.get(f"{self.API}/{path}", params or None) or {}
            err = data.get("error") if isinstance(data, dict) else None
            if not err:
                return data
            if err.get("code") == 4:  # quota exceeded: wait and retry
                self._sleep(5)
                continue
            if err.get("code") == 800:  # no data
                return {}
            raise SourceError(f"Deezer {path}: {err.get('message', err)}")
        raise SourceError(f"Deezer {path}: quota exceeded")

    def api(self, path: str, **params: str) -> dict[str, Any]:
        """One API call (quota and "no data" handled); used for playlists."""
        return self._get(path, **params)

    def track_metadata(self, artist: str, title: str, length_s: float, tolerance: float = 3.0) -> dict[str, Any] | None:
        """Album, track/disc number, year and ISRC of a song (for songs
        MusicBrainz doesn't know). Needs the same length, title and artist."""
        from rapidfuzz import fuzz

        data = self._get("search/track", q=f'artist:"{artist}" track:"{title}"', limit="10")
        for item in data.get("data") or []:
            if abs(int(item.get("duration") or 0) - length_s) > tolerance + 1:
                continue
            if fuzz.token_set_ratio(fold(title), fold(item.get("title") or "")) < 85:
                continue
            if fuzz.token_set_ratio(fold(artist), fold((item.get("artist") or {}).get("name") or "")) < 80:
                continue
            detail = self._get(f"track/{item['id']}")
            album = detail.get("album") or item.get("album") or {}
            date = str(detail.get("release_date") or album.get("release_date") or "")
            return {"album": album.get("title"), "track_number": detail.get("track_position"),
                    "disc_number": detail.get("disk_number"), "year": int(date[:4]) if date[:4].isdigit() else None,
                    "isrc": detail.get("isrc"), "cover_url": album.get("cover_xl") or album.get("cover_big")}
        return None

    def find_artist(self, name: str) -> tuple[int, str] | None:
        key = fold(name)
        if key in self._artists:
            return self._artists[key]
        found = None
        for a in self._get("search/artist", q=name, limit="5").get("data") or []:
            if fold(a.get("name", "")) == key:
                found = (int(a["id"]), a["name"])
                break
        self._artists[key] = found
        return found

    def related(self, artist_id: int | str, limit: int = 20) -> list[SimilarArtist]:
        rows = (self._get(f"artist/{artist_id}/related", limit=str(limit)).get("data") or [])[:limit]
        n = len(rows) or 1
        return [SimilarArtist(a.get("name", ""), str(a.get("id")), 1 - i / n)
                for i, a in enumerate(rows) if a.get("name")]

    def top_tracks(self, artist_id: int | str, limit: int = 10) -> list[Recording]:
        rows = self._get(f"artist/{artist_id}/top", limit=str(limit)).get("data") or []
        top = max((float(t.get("rank") or 0) for t in rows), default=0) or 1.0
        out = []
        for t in rows:
            if not t.get("id") or not t.get("title") or t.get("readable") is False:
                continue
            album = t.get("album") or {}
            artist = t.get("artist") or {}
            out.append(Recording(
                id=f"dz:{t['id']}", title=t.get("title_short") or t["title"], artist=artist.get("name", ""),
                artist_ref=str(artist.get("id") or artist_id), album=album.get("title"),
                length_ms=int(t["duration"]) * 1000 if t.get("duration") else None,
                popularity=float(t.get("rank") or 0) / top,
                cover_url=album.get("cover_xl") or album.get("cover_big"),
                preview_ref=f"deezer:{t['id']}"))
        return out

    def preview_url(self, track_id: str) -> str | None:
        """A fresh preview link (they are signed and expire)."""
        return self._get(f"track/{track_id}").get("preview") or None
