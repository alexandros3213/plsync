"""Album covers: fetch from Spotify's image CDN (cached on disk) and embed.

Files plsync installs used to have every picture stripped. Navidrome 0.61
then had no art for those albums and, for 145 of them, served an unrelated
embedded picture from another album instead. Embedding the real cover (or
keeping the one the source file came with) fixes that at the root.
"""

from __future__ import annotations

from plsync import __version__

import hashlib
import logging
import time
from pathlib import Path

import httpx
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, ID3NoHeaderError

log = logging.getLogger(__name__)

ALLOWED_PREFIXES = ("https://i.scdn.co/image/", "https://mosaic.scdn.co/",
                    "https://image-cdn-ak.spotifycdn.com/", "https://image-cdn-fa.spotifycdn.com/",
                    "https://coverartarchive.org/", "https://cdn-images.dzcdn.net/",
                    "https://e-cdns-images.dzcdn.net/")
# Cover Art Archive answers with a redirect to archive.org; only these hosts may
# serve the final image.
FINAL_HOSTS = ("scdn.co", "spotifycdn.com", "coverartarchive.org", "archive.org", "dzcdn.net")
MISS_TTL_S = 7 * 86400  # a missing cover is asked for again after a week
PREVIEW_PREFIXES = ("https://p.scdn.co/mp3-preview/",)
MAX_BYTES = 5 * 1024 * 1024
FRONT_COVER = 3


def _mime(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def _is_mp3(data: bytes) -> bool:
    return data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0)


def image_mime(data: bytes) -> str:
    return _mime(data) or "application/octet-stream"


class CoverCache:
    """Downloads each cover once; files are named by the URL's hash."""

    def __init__(self, directory: Path, client: httpx.Client | None = None, *,
                 prefixes: tuple[str, ...] = ALLOWED_PREFIXES, kind: str = "image") -> None:
        self.directory = directory
        self.prefixes = prefixes
        self.kind = kind  # image | audio (Spotify's 30 s preview MP3s)
        self._client = client or httpx.Client(timeout=20, follow_redirects=True, max_redirects=5,
                                              headers={"User-Agent": f"plsync/{__version__} (self-hosted playlist sync)"})

    def close(self) -> None:
        self._client.close()

    def get(self, url: str | None) -> bytes | None:
        """Cover bytes for ``url``, or None (never raises)."""
        if not url or not url.startswith(self.prefixes):
            return None
        path = self.directory / f"{hashlib.sha1(url.encode()).hexdigest()}.img"
        miss = path.with_suffix(".miss")
        try:
            if path.is_file():
                return path.read_bytes()
            if miss.is_file() and time.time() - miss.stat().st_mtime < MISS_TTL_S:
                return None
            r = self._client.get(url)
            host = r.url.host or ""
            if not any(host == h or host.endswith("." + h) for h in FINAL_HOSTS):
                log.warning("ignoring %s: redirected to %s", url, host)
                return None
            if r.status_code == 404:
                self.directory.mkdir(parents=True, exist_ok=True)
                miss.touch()
                return None
            r.raise_for_status()
            data = r.content
            ok = _mime(data) is not None if self.kind == "image" else _is_mp3(data)
            if len(data) > MAX_BYTES or not ok:
                log.warning("ignoring %s %s: unexpected content", self.kind, url)
                return None
            self.directory.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(path)
            return data
        except (httpx.HTTPError, OSError) as exc:
            log.warning("could not fetch cover %s: %s", url, exc)
            return None


def read_pictures(path: Path) -> list[tuple[bytes, str]]:
    """Embedded pictures as (data, mime), front cover first."""
    try:
        if path.suffix.lower() == ".flac":
            pics = sorted(FLAC(path).pictures, key=lambda p: p.type != FRONT_COVER)
            return [(p.data, p.mime or "image/jpeg") for p in pics]
        if path.suffix.lower() == ".mp3":
            try:
                tags = ID3(path)
            except ID3NoHeaderError:
                return []
            frames = sorted(tags.getall("APIC"), key=lambda f: f.type != FRONT_COVER)
            return [(f.data, f.mime or "image/jpeg") for f in frames]
    except Exception as exc:  # noqa: BLE001 - unreadable art is not fatal
        log.debug("could not read pictures from %s: %s", path, exc)
    return []


def flac_picture(data: bytes, mime: str | None = None) -> Picture:
    pic = Picture()
    pic.type = FRONT_COVER
    pic.mime = mime or _mime(data) or "image/jpeg"
    pic.desc = "Cover"
    pic.data = data
    return pic


def apic_frame(data: bytes, mime: str | None = None) -> APIC:
    return APIC(encoding=3, mime=mime or _mime(data) or "image/jpeg", type=FRONT_COVER,
                desc="Cover", data=data)


def has_front_cover(path: Path) -> bool:
    return bool(read_pictures(path))

