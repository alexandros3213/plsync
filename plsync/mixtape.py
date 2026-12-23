"""Mixtapes: a playlist as a .zip you can hand to a friend's player.

The zip holds ``NN - Artist - Title.ext`` (the original files or a transcode
made with ffmpeg), a relative ``.m3u8``, the covers found in the files and a
README. Built in the background; deleted after KEEP_HOURS.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import subprocess
import threading
import uuid
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


log = logging.getLogger(__name__)

KEEP_HOURS = 24
# format -> (label, file extension, ffmpeg codec arguments, estimated kbit/s)
FORMATS: dict[str, tuple[str, str | None, list[str], int]] = {
    "original": ("Original files", None, [], 0),
    "opus128": ("Opus 128 kbps", ".opus", ["-c:a", "libopus", "-b:a", "128k", "-vbr", "on"], 128),
    "opus192": ("Opus 192 kbps", ".opus", ["-c:a", "libopus", "-b:a", "192k", "-vbr", "on"], 192),
    "mp3v0": ("MP3 V0", ".mp3", ["-c:a", "libmp3lame", "-q:a", "0", "-id3v2_version", "3"], 260),
    "mp3320": ("MP3 320 kbps", ".mp3", ["-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3"], 320),
}
UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def safe_name(text: str, limit: int = 120) -> str:
    return UNSAFE.sub("_", text).strip(" .")[:limit] or "untitled"


class MixtapeError(RuntimeError):
    pass


class Mixtapes:
    def __init__(self, db: Any, music_dir: Callable[[], Path], out_dir: Path, *,
                 min_free_gb: Callable[[], float] = lambda: 0.0,
                 transcode: Callable[[Path, Path, list[str]], None] | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.db = db
        self.music_dir = music_dir
        self.out_dir = out_dir
        self.min_free_gb = min_free_gb
        self._transcode = transcode or self._ffmpeg
        self.clock = clock
        self.jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    # -- jobs ------------------------------------------------------------------------

    def _songs(self, playlist_id: str) -> list[dict[str, Any]]:
        out = []
        for r in self.db.playlist_entries(playlist_id):
            if r["excluded"] or r["status"] not in ("done", "owned") or not r["file_path"]:
                continue
            path = self.music_dir().joinpath(*Path(r["file_path"]).parts)
            if path.is_file():
                artists = json.loads(r["artists_json"] or "[]")
                out.append({"id": r["spotify_id"], "artist": ", ".join(artists) or "Unknown artist",
                            "title": r["title"] or path.stem, "duration_s": int((r["duration_ms"] or 0) / 1000),
                            "path": path})
        return out

    def start(self, playlist_id: str, fmt: str, *, background: bool = True) -> dict[str, Any]:
        if fmt not in FORMATS:
            raise MixtapeError(f"format must be one of {', '.join(FORMATS)}")
        p = self.db.playlist(playlist_id)
        if p is None:
            raise MixtapeError("there is no such playlist")
        songs = self._songs(playlist_id)
        if not songs:
            raise MixtapeError("this playlist has no playable songs yet")
        kbps = FORMATS[fmt][3]
        estimate = sum(s["path"].stat().st_size for s in songs) if not kbps else \
            sum(s["duration_s"] * kbps * 125 for s in songs)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(self.out_dir).free
        floor = self.min_free_gb() * 1e9
        if free - 2 * estimate < floor:
            raise MixtapeError(f"not enough free space: the mixtape needs about {estimate / 1e9:.1f} GB and "
                               f"{floor / 1e9:g} GB must stay free")
        self.prune()
        job = {"id": uuid.uuid4().hex[:12], "playlist_id": playlist_id, "name": p["name"] or playlist_id,
               "format": fmt, "label": FORMATS[fmt][0], "state": "building", "done": 0, "total": len(songs),
               "message": "Starting", "created_at": self.clock().isoformat(timespec="seconds"), "size": None}
        with self._lock:
            self.jobs[job["id"]] = job
        if background:
            threading.Thread(target=self._build, args=(job, songs), name="mixtape", daemon=True).start()
        else:
            self._build(job, songs)
        return dict(job)

    def path(self, job_id: str) -> Path | None:
        job = self.jobs.get(job_id)
        if job is None or job["state"] != "done":
            return None
        p = self.out_dir / f"{job_id}.zip"
        return p if p.is_file() else None

    def download_name(self, job_id: str) -> str:
        job = self.jobs[job_id]
        return f"{safe_name(job['name'])} - mixtape ({job['label']}).zip"

    def delete(self, job_id: str) -> bool:
        with self._lock:
            job = self.jobs.pop(job_id, None)
        (self.out_dir / f"{job_id}.zip").unlink(missing_ok=True)
        shutil.rmtree(self.out_dir / job_id, ignore_errors=True)
        return job is not None

    def list(self) -> list[dict[str, Any]]:
        self.prune()
        return sorted((dict(j) for j in self.jobs.values()), key=lambda j: j["created_at"], reverse=True)

    def prune(self) -> None:
        """Mixtapes are kept for KEEP_HOURS, then deleted."""
        cutoff = self.clock() - timedelta(hours=KEEP_HOURS)
        for job_id, job in list(self.jobs.items()):
            if job["state"] != "building" and datetime.fromisoformat(job["created_at"]) < cutoff:
                self.delete(job_id)
        if self.out_dir.is_dir():  # zips from before a restart
            for z in self.out_dir.glob("*.zip"):
                if z.stem not in self.jobs and datetime.fromtimestamp(z.stat().st_mtime, UTC) < cutoff:
                    z.unlink(missing_ok=True)

    # -- building ---------------------------------------------------------------------

    @staticmethod
    def _ffmpeg(src: Path, dest: Path, codec: list[str]) -> None:
        if shutil.which("ffmpeg") is None:
            raise MixtapeError("ffmpeg is not installed")
        # Song metadata only: drop comments, encoder notes and lyrics that a
        # file may carry, and don't stamp ffmpeg's own encoder tag.
        scrub = [x for k in ("comment", "description", "encoded_by", "encoder", "lyrics", "unsyncedlyrics")
                 for x in ("-metadata", f"{k}=")]
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(src), "-map", "0:a", *codec,
                        "-map_metadata", "0", *scrub, "-fflags", "+bitexact", str(dest)],
                       check=True, capture_output=True, timeout=600)

    def _build(self, job: dict[str, Any], songs: list[dict[str, Any]]) -> None:
        from plsync.tagging.artwork import read_pictures

        _label, ext, codec, _kbps = FORMATS[job["format"]]
        work = self.out_dir / job["id"]
        work.mkdir(parents=True, exist_ok=True)
        tmp_zip = self.out_dir / f".{job['id']}.zip.partial"
        width = max(2, len(str(len(songs))))
        m3u = ["#EXTM3U"]
        listing = []
        seen_covers: set[str] = set()
        try:
            with zipfile.ZipFile(tmp_zip, "w", allowZip64=True) as z:
                for i, s in enumerate(songs, 1):
                    job["message"] = f"{s['artist']} – {s['title']}"
                    base = safe_name(f"{i:0{width}d} - {s['artist']} - {s['title']}", 150)
                    name = base + (ext or s["path"].suffix.lower())
                    if ext is None:
                        z.write(s["path"], name, compress_type=zipfile.ZIP_STORED)
                    else:
                        out = work / name
                        self._transcode(s["path"], out, codec)
                        z.write(out, name, compress_type=zipfile.ZIP_STORED)
                        out.unlink(missing_ok=True)
                    try:
                        pics = read_pictures(s["path"])
                    except Exception:  # noqa: BLE001 - a cover is a nice-to-have
                        pics = []
                    if pics:
                        data, mime = pics[0]
                        digest = hashlib.sha1(data).hexdigest()
                        if digest not in seen_covers:
                            seen_covers.add(digest)
                            z.writestr(f"covers/{base}.{'png' if 'png' in mime else 'jpg'}", data)
                    m3u += [f"#EXTINF:{s['duration_s']},{s['artist']} - {s['title']}", name]
                    listing.append(f"{i:>{width}}. {s['artist']} – {s['title']}")
                    job["done"] = i
                z.writestr(f"{safe_name(job['name'])}.m3u8", "\n".join(m3u) + "\n",
                           compress_type=zipfile.ZIP_DEFLATED)
                z.writestr("README.txt", (
                    f"{job['name']}\n{'=' * len(job['name'])}\n\n"
                    f"A mixtape of {len(songs)} songs ({job['label']}), made {self.clock():%Y-%m-%d}.\n\n"
                    "Open the .m3u8 file in a music player to play the songs in order; the "
                    "covers folder has the album covers.\n\n" + "\n".join(listing) + "\n\n"
                    "For your own listening. Please only pass on music you have the right to share.\n"),
                    compress_type=zipfile.ZIP_DEFLATED)
            tmp_zip.replace(self.out_dir / f"{job['id']}.zip")
            job.update(state="done", size=(self.out_dir / f"{job['id']}.zip").stat().st_size,
                       message=f"Ready: {len(songs)} songs")
        except Exception as exc:  # noqa: BLE001 - shown in the UI
            log.exception("mixtape %s failed", job["id"])
            tmp_zip.unlink(missing_ok=True)
            job.update(state="failed", message=f"Stopped: {exc}")
        finally:
            shutil.rmtree(work, ignore_errors=True)
