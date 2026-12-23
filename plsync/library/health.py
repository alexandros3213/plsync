"""Library health: what the music plsync manages looks like, and leftovers to clean.

Cleanup never deletes: files move to a trash folder (``data/trash/<day>/``)
and are deleted after TRASH_DAYS. Your own files are never touched.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import UTC, date, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from plsync.sync.weekly import song_key

TRASH_DAYS = 7
AUDIO = {".flac", ".mp3", ".wav"}
QUALITY_RE = re.compile(r"(\d+)-bit/([\d.]+) khz", re.I)


def _resolution(quality: str | None) -> str | None:
    """hires | cd | lossy | None, from plsync's quality label."""
    q = (quality or "").lower()
    if q.startswith("mp3"):
        return "lossy"
    m = QUALITY_RE.search(q)
    if not m:
        return None
    bits, khz = int(m.group(1)), float(m.group(2))
    return "hires" if bits > 16 or khz > 48 else "cd"


def report(db: Any, music_dir: Path, library_subdir: str = "") -> dict[str, Any]:
    tracks = db.query("""SELECT spotify_id, artists_json, title, status, managed, file_path, quality, verdict,
                                cutoff_hz, mb_recording_id, art_embedded FROM tracks
                         WHERE status IN ('done', 'owned') AND file_path IS NOT NULL""")
    managed = [t for t in tracks if t["managed"]]
    formats: dict[str, int] = {}
    for f in db.query("SELECT fmt, COUNT(*) AS n FROM library_files GROUP BY fmt"):
        formats[f["fmt"] or "other"] = int(f["n"])
    total = sum(formats.values()) or 0
    lossless = sum(n for k, n in formats.items() if k in ("flac", "wav"))
    res = {"hires": 0, "cd": 0, "lossy": 0, "unknown": 0}
    for t in managed:
        res[_resolution(t["quality"]) or "unknown"] += 1

    def song(t: Any) -> dict[str, Any]:
        artists = json.loads(t["artists_json"] or "[]")
        return {"id": t["spotify_id"], "artist": ", ".join(artists), "title": t["title"], "path": t["file_path"],
                "quality": t["quality"]}

    fakes = [{**song(t), "cutoff_hz": t["cutoff_hz"]} for t in managed if t["verdict"] == "lossy"]
    no_mbid = [song(t) for t in managed if not t["mb_recording_id"] and not t["spotify_id"].startswith("up:")]
    no_cover = [song(t) for t in managed if not t["art_embedded"]]

    # Your own copy and a downloaded copy of the same song.
    used = {t["file_path"] for t in tracks}
    own_keys: dict[str, str] = {}
    managed_paths = {t["file_path"] for t in managed}
    for f in db.query("SELECT path, artists_json, title FROM library_files WHERE title IS NOT NULL"):
        if f["path"] in managed_paths:
            continue
        for a in json.loads(f["artists_json"] or "[]")[:1]:
            own_keys.setdefault(song_key(a, f["title"]), f["path"])
    duplicates = []
    for t in managed:
        artists = json.loads(t["artists_json"] or "[]")
        own = own_keys.get(song_key(artists[0] if artists else "", t["title"]))
        if own and own != t["file_path"]:
            duplicates.append({**song(t), "own_path": own})

    # Leftovers: audio files in plsync's own folder that no song points to.
    orphans: list[dict[str, Any]] = []
    note = None
    sub = library_subdir.strip("/")
    if not sub:
        note = ("plsync shares the music folder with your own files, so it can't tell its leftovers apart "
                "(set a library subfolder to get this check)")
    else:
        root = music_dir / sub
        if root.is_dir():
            for p in sorted(root.rglob("*")):
                if p.suffix.lower() in AUDIO and p.is_file() and not p.name.startswith("."):
                    rel = p.relative_to(music_dir).as_posix()
                    if rel not in used:
                        orphans.append({"path": rel, "size": p.stat().st_size})
                if len(orphans) >= 1000:
                    break
    return {
        "files": total, "formats": formats, "lossless_share": round(lossless / total, 3) if total else None,
        "resolution": res, "managed": len(managed), "owned": len(tracks) - len(managed),
        "fakes": fakes[:300], "fakes_n": len(fakes), "no_mbid_n": len(no_mbid), "no_mbid": no_mbid[:100],
        "no_cover_n": len(no_cover), "no_cover": no_cover[:100],
        "duplicates": duplicates[:300], "duplicates_n": len(duplicates),
        "orphans": orphans, "orphans_n": len(orphans), "orphans_note": note,
    }


def to_trash(music_dir: Path, rel: str, trash_dir: Path, today: date | None = None) -> Path:
    """Move one file (and its .lrc) into today's trash folder, keeping its path."""
    src = music_dir.joinpath(*PurePosixPath(rel).parts)
    if not src.resolve().is_relative_to(music_dir.resolve()):
        raise ValueError(f"{rel}: outside the music folder")
    day = (today or datetime.now(UTC).date()).isoformat()
    dest = trash_dir / day / PurePosixPath(rel)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), dest)
    lrc = src.with_suffix(".lrc")
    if lrc.exists():
        shutil.move(str(lrc), dest.with_suffix(".lrc"))
    return dest


def prune_trash(trash_dir: Path, today: date | None = None, days: int = TRASH_DAYS) -> int:
    """Delete trash folders older than ``days``. Returns how many went."""
    if not trash_dir.is_dir():
        return 0
    cutoff = (today or datetime.now(UTC).date()) - timedelta(days=days)
    gone = 0
    for d in trash_dir.iterdir():
        try:
            when = date.fromisoformat(d.name)
        except ValueError:
            continue
        if d.is_dir() and when < cutoff:
            shutil.rmtree(d, ignore_errors=True)
            gone += 1
    return gone
