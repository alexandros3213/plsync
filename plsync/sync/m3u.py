"""M3U8 rendering (pure) and atomic writing."""

from __future__ import annotations

import os
import posixpath
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class M3UEntry:
    duration_s: int
    display: str  # "Artist - Title"
    music_relpath: str  # posix path relative to the Navidrome music folder


def render_m3u(entries: list[M3UEntry], playlist_dir_rel: str = "") -> str:
    """Render an extended M3U. Paths are written relative to the playlist
    file's directory; when the playlist sits in the music folder root that is
    the same as relative to the music folder."""
    lines = ["#EXTM3U"]
    base = playlist_dir_rel.strip("/") or "."
    for e in entries:
        display = e.display.replace("\n", " ").replace("\r", " ")
        rel = posixpath.relpath(e.music_relpath, base) if base != "." else e.music_relpath
        lines.append(f"#EXTINF:{e.duration_s},{display}")
        lines.append(rel)
    return "\n".join(lines) + "\n"


def write_atomic(path: Path, content: str | bytes, mode: int = 0o644) -> None:
    """Write to a temp file in the same directory, fsync, then rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(content.encode("utf-8") if isinstance(content, str) else content)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
