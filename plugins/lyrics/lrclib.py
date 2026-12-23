"""LRCLIB (https://lrclib.net): free, open lyrics database; no account or key."""

from __future__ import annotations

import time
from typing import Any

API = "https://lrclib.net/api"
MAX_DURATION_GAP = 10.0  # seconds: a different edit or version beyond this


class Lookup:
    def __init__(self, http: Any, min_interval: float = 0.5) -> None:
        self.http = http
        self.min_interval = min_interval
        self._last = 0.0

    def _get(self, path: str, params: dict[str, Any]) -> Any:
        wait = self._last + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)  # be gentle with a free service
        r = self.http.get(f"{API}/{path}", params=params)
        self._last = time.monotonic()
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    def find(self, artist: str, title: str, album: str | None, duration_s: float) -> dict[str, Any] | None:
        """The best LRCLIB record for the song: the exact match (artist, title,
        album, duration) when there is one, else the closest search result,
        synced lyrics first."""
        params = {"artist_name": artist, "track_name": title, "duration": int(round(duration_s))}
        if album:
            params["album_name"] = album
        hit = self._get("get", params)
        if hit and (hit.get("syncedLyrics") or hit.get("plainLyrics") or hit.get("instrumental")):
            return hit
        found = self._get("search", {"artist_name": artist, "track_name": title}) or []
        best, best_key = None, None
        for item in found if isinstance(found, list) else []:
            gap = abs(float(item.get("duration") or 0) - duration_s)
            if gap > MAX_DURATION_GAP:
                continue
            key = (0 if item.get("syncedLyrics") else 1 if item.get("plainLyrics") else 2, gap)
            if best_key is None or key < best_key:
                best, best_key = item, key
        return best
