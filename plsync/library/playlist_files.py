"""Playlist files in the music folder, named the way Navidrome names them.

Navidrome imports every .m3u / .m3u8 / .nsp file it finds and, while the
playlist's Auto-import is on, replaces its songs from the file on each scan.
A song an app adds to such a playlist in Navidrome is lost at the next scan:
the file has to change (``sync/playlist_edits.py``). Navidrome 0.61's Subsonic
API does not say which playlists come from files; plsync can, because it sees
the same folder.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

PLAYLIST_EXTS = {".m3u", ".m3u8", ".nsp"}
HEAD_BYTES = 64 * 1024  # a #PLAYLIST: line sits in the header; never read a whole big file
CACHE_S = 60.0


@dataclass(frozen=True)
class PlaylistFile:
    rel: str   # its path from the music folder, with "/"
    name: str  # what Navidrome calls a new playlist from it


def navidrome_name(path: Path) -> str:
    """The name Navidrome gives a new playlist from this file: a ``#PLAYLIST:``
    line (m3u), the ``name`` field (nsp, JSON), otherwise the file name
    without its extension. (Navidrome keeps a name you change there later.)"""
    try:
        with path.open("rb") as f:
            head = f.read(HEAD_BYTES).decode("utf-8", errors="replace").lstrip("\ufeff")
    except OSError:
        return path.stem
    if path.suffix.lower() == ".nsp":
        try:
            name = json.loads(head).get("name")
        except (ValueError, AttributeError):
            name = None
        return str(name).strip() if name and str(name).strip() else path.stem
    for line in head.splitlines():
        line = line.strip()
        if line.startswith("#PLAYLIST:") and line[len("#PLAYLIST:"):].strip():
            return line[len("#PLAYLIST:"):].strip()
    return path.stem


def find_playlist_files(music_dir: Path) -> list[PlaylistFile]:
    """The playlist files Navidrome imports from under ``music_dir`` (hidden
    folders skipped, as Navidrome does), sorted by name."""
    found: list[PlaylistFile] = []
    stack = [music_dir]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if entry.name.startswith("."):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file() and Path(entry.name).suffix.lower() in PLAYLIST_EXTS:
                            path = Path(entry.path)
                            file = PlaylistFile(path.relative_to(music_dir).as_posix(), navidrome_name(path))
                            if _utf8(file.rel + file.name):
                                found.append(file)
                    except OSError:
                        continue
        except OSError as exc:
            log.warning("cannot list %s: %s", current, exc)
    return sorted(found, key=lambda f: (f.name.casefold(), f.rel))


def _utf8(text: str) -> bool:
    """False for a name in some other text encoding: it can't be sent to the apps."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def playlist_file_names(music_dir: Path) -> list[str]:
    """Their names, each once."""
    return _names(find_playlist_files(music_dir))


def _names(files: list[PlaylistFile]) -> list[str]:
    return list(dict.fromkeys(f.name for f in files))


class PlaylistFiles:
    """The playlist files, remembered for a minute: the apps ask each time they
    open "Add to playlist", and walking the folder costs a moment."""

    def __init__(self, music_dir: Callable[[], Path], ttl: float = CACHE_S) -> None:
        self._music_dir = music_dir
        self._ttl = ttl
        self._cached: tuple[float, Path, list[PlaylistFile]] | None = None

    def files(self) -> list[PlaylistFile]:
        root = self._music_dir()
        now = time.monotonic()
        c = self._cached
        if c is not None and c[1] == root and now - c[0] < self._ttl:
            return c[2]
        found = find_playlist_files(root) if root.is_dir() else []
        self._cached = (now, root, found)
        return found

    def names(self) -> list[str]:
        return _names(self.files())

    def forget(self) -> None:
        """Look again next time (a playlist file was changed)."""
        self._cached = None
