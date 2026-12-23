"""Detect folder-level cover images that Navidrome would show for every album
in a folder.

Navidrome picks an album's cover from a fixed list (``CoverArtPriority``). Its
default puts ``cover.*``, ``folder.*`` and ``front.*`` files *before* the
picture embedded in the songs, so a single ``folder.jpg`` in a folder that
holds songs from many albums (the per-playlist layout, or a flat download
folder) becomes the cover of all of them. Tools such as Lidarr's Kodi/Emby
metadata writer create exactly such files.

plsync never writes these images and never deletes them (they may be the
user's). It reports them so the user can act, and the README tells Navidrome to
prefer embedded covers.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

# File names Navidrome treats as album art (stems from its default priority).
FOLDER_ART_RE = re.compile(r"^(cover|folder|front)\.(jpe?g|png|webp|gif|bmp)$", re.IGNORECASE)


@dataclass
class FolderArtIssue:
    folder: str                      # posix path relative to the music folder ("" = root)
    images: list[str]                # offending file names
    albums: int                      # distinct albums among the songs in the folder
    examples: list[str] = field(default_factory=list)

    def message(self) -> str:
        where = self.folder or "the music folder root"
        return (f"{where}: {', '.join(self.images)} sits next to songs from {self.albums} "
                "different albums; Navidrome may show it as the cover of all of them")


def _album_key(album: str | None) -> str | None:
    if not album:
        return None
    key = " ".join(album.casefold().split())
    return key or None


def find_shared_folder_art(
    files: Iterable[tuple[str, str | None]],
    list_dir: Callable[[str], list[str]],
    *,
    min_albums: int = 2,
) -> list[FolderArtIssue]:
    """Pure apart from ``list_dir``.

    ``files``: (path relative to the music folder, album tag) for every song.
    ``list_dir(folder)``: names of the entries in that folder ([] if missing).
    Returns one issue per folder that mixes albums and holds a folder image.
    """
    albums: dict[str, dict[str, str]] = defaultdict(dict)
    for rel, album in files:
        key = _album_key(album)
        if key is None:
            continue
        folder = rel.replace("\\", "/").rpartition("/")[0]
        albums[folder].setdefault(key, album or "")
    issues: list[FolderArtIssue] = []
    for folder in sorted(albums):
        found = albums[folder]
        if len(found) < min_albums:
            continue
        images = sorted(n for n in list_dir(folder) if FOLDER_ART_RE.match(n))
        if images:
            issues.append(FolderArtIssue(folder, images, len(found),
                                         sorted(found.values())[:3]))
    return issues


def scan_music_folder(root: Path, files: Iterable[tuple[str, str | None]]) -> list[FolderArtIssue]:
    def list_dir(folder: str) -> list[str]:
        try:
            return [p.name for p in (root / folder).iterdir() if p.is_file()]
        except OSError:
            return []
    return find_shared_folder_art(files, list_dir)
