"""Incremental index of the audio files in the music folder.

Each file's (size, mtime) is compared with the cached row; tags are re-read
only for new or changed files, so a rescan of an unchanged library touches the
filesystem metadata only. Untagged files get artist/title guessed from the
path ("Artist - Title.flac", "Artist/Album/01 - Title.flac") and are marked
``tag_source='filename'``.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import mutagen

from plsync.library.match import LibraryItem
from plsync.sync.db import StateDB

log = logging.getLogger(__name__)

AUDIO_EXTS = {".flac", ".mp3", ".m4a", ".mp4", ".ogg", ".oga", ".opus", ".wav", ".aiff", ".aif", ".wma"}
_TRACKNO_RE = re.compile(r"^\s*(?:\d{1,3}(?:[-.]\d{1,3})?)\s*[-._)\]]*\s*")


@dataclass
class ScanReport:
    files: int = 0
    read: int = 0
    removed: int = 0
    errors: int = 0


def _first(values: Any) -> str | None:
    if values is None:
        return None
    if isinstance(values, (list, tuple)):
        values = values[0] if values else None
    if values is None:
        return None
    text = str(values).strip()
    return text or None


def _all(values: Any) -> list[str]:
    if values is None:
        return []
    if not isinstance(values, (list, tuple)):
        values = [values]
    out: list[str] = []
    for v in values:
        text = str(v).strip()
        if text:
            out.extend(p.strip() for p in text.split("\x00") if p.strip())
    return out


def read_tags(path: Path) -> dict[str, Any]:
    """Artist(s), title, album, duration and SPOTIFY_TRACK_ID for any format
    mutagen understands. Raises mutagen.MutagenError / OSError on bad files."""
    audio = mutagen.File(path)
    if audio is None:
        raise mutagen.MutagenError("unrecognised audio format")
    tags = audio.tags
    out: dict[str, Any] = {
        "fmt": type(audio).__name__.lower(),
        "duration_ms": int(audio.info.length * 1000) if getattr(audio.info, "length", 0) else None,
        "artists": [], "title": None, "album": None, "spotify_id": None,
    }
    if tags is None:
        return out
    keys = {str(k) for k in tags.keys()}
    if any(k.startswith(("TIT2", "TPE1")) for k in keys) or "TXXX:SPOTIFY_TRACK_ID" in keys:
        def frame(name: str) -> Any:
            f = tags.get(name)
            return list(f.text) if f is not None and hasattr(f, "text") else None
        out["artists"] = _all(frame("TPE1"))
        out["title"] = _first(frame("TIT2"))
        out["album"] = _first(frame("TALB"))
        out["spotify_id"] = _first(frame("TXXX:SPOTIFY_TRACK_ID"))
    elif "\xa9nam" in keys or "\xa9ART" in keys:  # MP4
        out["artists"] = _all(tags.get("\xa9ART"))
        out["title"] = _first(tags.get("\xa9nam"))
        out["album"] = _first(tags.get("\xa9alb"))
        sid = tags.get("----:com.apple.iTunes:SPOTIFY_TRACK_ID")
        out["spotify_id"] = _first([bytes(v).decode("utf-8", "ignore") for v in sid]) if sid else None
    else:  # Vorbis comments (FLAC, Ogg, Opus) and other dict-like tags
        lower = {str(k).lower(): v for k, v in tags.items()}
        out["artists"] = _all(lower.get("artist"))
        out["title"] = _first(lower.get("title"))
        out["album"] = _first(lower.get("album"))
        out["spotify_id"] = _first(lower.get("spotify_track_id"))
    return out


def guess_from_path(rel: PurePosixPath) -> tuple[list[str], str | None]:
    """Artist(s) and title from a path, for untagged files."""
    stem = _TRACKNO_RE.sub("", rel.stem).strip() or rel.stem
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        artist = _TRACKNO_RE.sub("", artist).strip()
        if artist:
            return [artist], title.strip() or None
    parents = rel.parent.parts
    artist = parents[-2] if len(parents) >= 2 else (parents[-1] if parents else "")
    return ([artist] if artist else []), stem or None


def _walk(root: Path) -> list[tuple[str, os.stat_result]]:
    found: list[tuple[str, os.stat_result]] = []
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if entry.name.startswith("."):
                        continue  # hidden files, our own .partial / .tmp files
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file() and Path(entry.name).suffix.lower() in AUDIO_EXTS:
                            rel = Path(entry.path).relative_to(root).as_posix()
                            found.append((rel, entry.stat()))
                    except OSError:
                        continue
        except OSError as exc:
            log.warning("cannot list %s: %s", current, exc)
    return found


def scan(db: StateDB, music_dir: Path, *, batch: int = 200) -> ScanReport:
    """Bring ``library_files`` up to date with the music folder."""
    report = ScanReport()
    if not music_dir.is_dir():
        log.warning("music folder %s does not exist; library index left unchanged", music_dir)
        return report
    known = db.library_snapshot()
    present: set[str] = set()
    pending: list[dict[str, Any]] = []
    for rel, st in _walk(music_dir):
        present.add(rel)
        report.files += 1
        if known.get(rel) == (st.st_size, st.st_mtime_ns):
            continue
        row: dict[str, Any] = {"path": rel, "size": st.st_size, "mtime_ns": st.st_mtime_ns,
                               "fmt": None, "album": None, "duration_ms": None,
                               "spotify_id": None, "tag_source": "tags"}
        try:
            tags = read_tags(music_dir / rel)
            row.update(fmt=tags["fmt"], album=tags["album"], duration_ms=tags["duration_ms"],
                       spotify_id=tags["spotify_id"])
            artists, title = tags["artists"], tags["title"]
        except (mutagen.MutagenError, OSError, ValueError, KeyError) as exc:
            log.debug("unreadable %s: %s", rel, exc)
            report.errors += 1
            artists, title = [], None
        if not title:
            g_artists, title = guess_from_path(PurePosixPath(rel))
            artists = artists or g_artists
            row["tag_source"] = "filename"
        row["artists_json"] = json.dumps(artists, ensure_ascii=False)
        row["title"] = title
        pending.append(row)
        report.read += 1
        if len(pending) >= batch:
            db.upsert_library_files(pending)
            pending = []
    db.upsert_library_files(pending)
    gone = [p for p in known if p not in present]
    db.delete_library_files(gone)
    report.removed = len(gone)
    log.info("library scan: %d files, %d (re)read, %d removed, %d unreadable",
             report.files, report.read, report.removed, report.errors)
    return report


def load_items(db: StateDB, exclude: set[str] | None = None) -> list[LibraryItem]:
    exclude = exclude or set()
    return [
        LibraryItem(
            path=r["path"], artists=tuple(json.loads(r["artists_json"] or "[]")),
            title=r["title"], album=r["album"], duration_ms=r["duration_ms"],
            spotify_id=r["spotify_id"],
        )
        for r in db.library_files() if r["path"] not in exclude
    ]
