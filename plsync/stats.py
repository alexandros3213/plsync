"""Your Soulseek stats (vision 9 item 6) and C-90's view on them.

slskd forgets finished transfers, so plsync copies its uploads into its own
``upload_log`` every few minutes (``poll_uploads``). The Home card and the
apps read ``soulseek_stats``: what you downloaded, what you gave back, the
most shared songs, and a verdict C-90 comments on ("praise", "nudge",
"leech").
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from plsync.sync.db import StateDB

log = logging.getLogger(__name__)

LEECH_RATIO = 0.1   # gave back less than this share of what you took: a leech
NUDGE_RATIO = 0.5
PRAISE_RATIO = 1.0
MIN_DOWNLOADS = 10  # too few downloads to judge anyone


def flatten_uploads(data: Any) -> list[dict[str, Any]]:
    """slskd's ``GET /transfers/uploads`` ([{username, directories: [{files}]}])
    as flat rows for ``StateDB.record_uploads``."""
    out = []
    for user in data or []:
        for d in (user or {}).get("directories") or []:
            for f in d.get("files") or []:
                if not f.get("id"):
                    continue
                out.append({"id": str(f["id"]), "username": f.get("username") or user.get("username") or "",
                            "filename": f.get("filename") or "", "size": f.get("size"),
                            "bytes": f.get("bytesTransferred"), "state": f.get("state"),
                            "music_rel": share_rel(f.get("filename") or ""),
                            "started_at": f.get("startedAt"), "ended_at": f.get("endedAt")})
    return out


def share_rel(remote: str) -> str | None:
    """``[Music]\\Artist\\Album\\01 - X.flac`` -> ``Artist/Album/01 - X.flac``: the
    share's alias (first part) dropped. The share folder mirrors the music
    folder, so this is the song's music path."""
    parts = [p for p in remote.replace("\\", "/").split("/") if p]
    return "/".join(parts[1:]) if len(parts) > 1 else None


def poll_uploads(fetch: Callable[[], Any], db: StateDB) -> int:
    try:
        rows = flatten_uploads(fetch())
    except Exception as exc:  # noqa: BLE001 - slskd may be down; next time
        log.info("could not read slskd's uploads: %s", exc)
        return 0
    return db.record_uploads(rows) if rows else 0


def verdict(downloads: int, uploads: int, shared_files: int | None) -> str:
    if shared_files == 0:
        return "leech"
    if downloads < MIN_DOWNLOADS:
        return "new"
    ratio = uploads / downloads if downloads else 0.0
    if ratio >= PRAISE_RATIO:
        return "praise"
    if ratio < LEECH_RATIO and (shared_files is None or shared_files < downloads):
        return "leech"
    return "nudge" if ratio < NUDGE_RATIO else "fair"


def soulseek_stats(db: StateDB, shares: dict[str, int] | None = None) -> dict[str, Any]:
    up = db.upload_totals()
    d = db.query("""SELECT COUNT(*) AS n FROM tracks WHERE source='soulseek' AND file_path IS NOT NULL""")[0]["n"]
    peers = db.query("""SELECT src_user AS user, COUNT(*) AS n FROM tracks WHERE source='soulseek'
                        AND src_user IS NOT NULL GROUP BY 1 ORDER BY n DESC LIMIT 3""")
    top = []
    for t in up["top"]:
        row = db.query("SELECT artists_json, title FROM tracks WHERE file_path=? LIMIT 1", (t["file"],))
        if row:
            artists = json.loads(row[0]["artists_json"] or "[]")
            name = f"{', '.join(artists)} – {row[0]['title']}"
        else:
            name = t["file"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        top.append({"name": name, "file": t["file"], "times": t["n"]})
    shared = (shares or {}).get("files")
    return {
        "downloaded": d,
        "uploaded": up["files"],
        "uploaded_bytes": up["bytes"],
        "people_served": up["people"],
        "shared_files": shared,
        "shared_folders": (shares or {}).get("directories"),
        "ratio": round(up["files"] / d, 2) if d else None,
        "top_shared": top,
        "top_peers": [{"user": r["user"], "songs": r["n"]} for r in peers],
        "since": up["since"],
        "verdict": verdict(d, up["files"], shared),
    }
