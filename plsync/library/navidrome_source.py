"""Owned-check through Navidrome's Subsonic ``search3`` API instead of a
folder scan. Navidrome reports each song's ``path`` relative to its music
folder, which is the same folder the worker mounts at MUSIC_DIR; a hit whose
file doesn't exist under MUSIC_DIR is ignored (the mounts differ)."""

from __future__ import annotations

import logging
from pathlib import Path, PurePosixPath
from typing import Any

import httpx

from plsync.common.retry import request_with_retry
from plsync.config import NavidromeConfig
from plsync.library.match import LibraryItem
from plsync.models import Track
from plsync.resolve.scoring import clean_title, strip_feat
from plsync.sync.navidrome import subsonic_auth_params

log = logging.getLogger(__name__)


def songs_to_items(songs: list[dict[str, Any]], music_dir: Path) -> list[LibraryItem]:
    """Pure apart from the existence check."""
    items = []
    for s in songs:
        path = s.get("path")
        if not path or not s.get("title"):
            continue
        rel = PurePosixPath(str(path).lstrip("/"))
        if ".." in rel.parts or not (music_dir.joinpath(*rel.parts)).is_file():
            continue
        artist = s.get("artist") or ""
        duration = s.get("duration")
        items.append(LibraryItem(
            path=str(rel), artists=(artist,) if artist else (), title=str(s["title"]),
            album=s.get("album"),
            duration_ms=int(duration) * 1000 if isinstance(duration, (int, float)) else None,
        ))
    return items


class NavidromeLibrary:
    def __init__(self, cfg: NavidromeConfig, music_dir: Path, client: httpx.Client | None = None) -> None:
        self.cfg = cfg
        self.music_dir = music_dir
        self._client = client or httpx.Client(timeout=cfg.timeout_s)

    def close(self) -> None:
        self._client.close()

    def candidates(self, track: Track) -> list[LibraryItem]:
        if not self.cfg.enabled:
            raise RuntimeError("Navidrome credentials are not set")
        query = f"{strip_feat(track.primary_artist)} {clean_title(track.title)}"
        params = {**subsonic_auth_params(self.cfg.username, self.cfg.password),
                  "query": query, "songCount": "20", "artistCount": "0", "albumCount": "0"}
        resp = request_with_retry(self._client, "GET", f"{self.cfg.base_url}/rest/search3",
                                  params=params, attempts=2)
        body = resp.json().get("subsonic-response", {})
        if body.get("status") != "ok":
            raise RuntimeError(f"Navidrome search failed: {body.get('error')}")
        songs = (body.get("searchResult3") or {}).get("song") or []
        return songs_to_items(songs, self.music_dir)
