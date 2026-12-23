"""Navidrome smart playlists (.nsp files) that plsync keeps up to date.

Navidrome imports ``.nsp`` files from its playlists folder (where plsync's
.m3u8 files go) and fills them itself from its own database: play counts,
paths, tags. plsync only writes the rules. Only long-standing rule fields are
used (filepath, playcount, notInPlaylist), so they work on any
recent Navidrome.
"""

from __future__ import annotations

import json
from typing import Any

PREFIX = "plsync · "
SMART_PLAYLISTS: dict[str, tuple[str, str]] = {
    "unplayed_discoveries": ("Unplayed discoveries", "Songs from your Discover playlists you haven't played yet."),
    "upgraded": ("Upgraded to lossless", "Songs plsync replaced with a better (lossless) file."),
    "heavy_rotation": ("Played a lot, in no playlist", "Songs you play often that are in none of your playlists."),
}


# Written as a plain .m3u8 by plsync itself (from its database), not as rules.
PLAIN_PLAYLISTS = ("upgraded",)


def filename(key: str) -> str:
    return f"{PREFIX}{SMART_PLAYLISTS[key][0]}.nsp"


def plain_filename(key: str) -> str:
    return f"{PREFIX}{SMART_PLAYLISTS[key][0]}.m3u8"


def rules(key: str, *, discovery_prefix: str, heavy_plays: int,
          playlist_ids: list[str] | None = None) -> dict[str, Any] | None:
    """The .nsp content, or None when it can't be written now (heavy_rotation
    needs Navidrome's playlist ids)."""
    name, comment = SMART_PLAYLISTS[key]
    base: dict[str, Any] = {"name": PREFIX + name, "comment": f"Kept up to date by plsync. {comment}"}
    if key == "unplayed_discoveries":
        return {**base, "all": [{"startsWith": {"filepath": discovery_prefix.rstrip("/") + "/"}},
                                {"is": {"playcount": 0}}],
                "sort": "dateadded", "order": "desc", "limit": 500}
    if key in PLAIN_PLAYLISTS:
        return None
    if key == "heavy_rotation":
        if playlist_ids is None:
            return None
        return {**base, "all": [{"gt": {"playcount": heavy_plays}}]
                + [{"notInPlaylist": {"id": pid}} for pid in playlist_ids],
                "sort": "playcount", "order": "desc", "limit": 200}
    raise KeyError(key)


def render(content: dict[str, Any]) -> str:
    return json.dumps(content, indent=2, ensure_ascii=False) + "\n"
