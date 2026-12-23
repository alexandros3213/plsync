"""Tag writing for plugins (FLAC and MP3)."""

from __future__ import annotations

from pathlib import Path

from mutagen.flac import FLAC
from mutagen.id3 import ID3, SYLT, TXXX, USLT, ID3NoHeaderError

from plsync.tagging.normalize import detect_format

KEY_RE_OK = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")


def _key(name: str) -> str:
    key = name.strip().upper()
    if not key or not set(key) <= KEY_RE_OK or len(key) > 60:
        raise ValueError(f"tag name {name!r}: letters, digits and _ only")
    return key


def _id3(path: Path) -> ID3:
    try:
        return ID3(path)
    except ID3NoHeaderError:
        return ID3()


def write_tags(path: Path, tags: dict[str, str | list[str] | None]) -> None:
    if detect_format(path) == "mp3":
        id3 = _id3(path)
        for name, value in tags.items():
            key = _key(name)
            id3.delall(f"TXXX:{key}")
            if value is not None:
                id3.add(TXXX(encoding=3, desc=key, text=[value] if isinstance(value, str) else list(value)))
        id3.save(path, v1=0, v2_version=4)
        return
    audio = FLAC(path)
    if audio.tags is None:
        audio.add_tags()
    for name, value in tags.items():
        key = _key(name)
        if value is None:
            audio.pop(key, None)
        else:
            audio[key] = [value] if isinstance(value, str) else list(value)
    audio.save()


def write_lyrics(path: Path, *, lrc: str | None = None, plain: str | None = None,
                 synced: list[tuple[float, str]] | None = None) -> None:
    text = lrc or plain
    if detect_format(path) == "mp3":
        id3 = _id3(path)
        id3.delall("USLT")
        id3.delall("SYLT")
        if text:
            id3.add(USLT(encoding=3, lang="eng", desc="", text=text))
        if synced:
            id3.add(SYLT(encoding=3, lang="eng", format=2, type=1, desc="",
                         text=[(line, max(0, int(round(t * 1000)))) for t, line in synced]))
        id3.save(path, v1=0, v2_version=4)
        return
    audio = FLAC(path)
    if audio.tags is None:
        audio.add_tags()
    if text:
        audio["LYRICS"] = [text]
    else:
        audio.pop("LYRICS", None)
    audio.save()
