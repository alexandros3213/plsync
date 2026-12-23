"""Add and take out songs in a playlist file (.m3u / .m3u8) that plsync didn't write.

Only the lines of those songs change. How the file writes its paths, its text
encoding, its line endings and everything plsync doesn't know (comments, other
``#EXT`` lines) stay as they are. A copy of the old version is kept first, and
the new version replaces the file in one step.

Paths in here start at the music folder and use "/", whatever the file does:
``Artist/Album/01 - Title.flac``.
"""

from __future__ import annotations

import hashlib
import io
import os
import posixpath
import re
import stat
import time
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote

from plsync.library.index import AUDIO_EXTS
from plsync.sync.m3u import write_atomic
from plsync.tagging.normalize import sanitize_component

BACKUPS_KEPT = 10
MAX_BYTES = 8 * 1024 * 1024  # playlists are small text files; anything bigger is something else
MAX_FOLDERS = 64
# Navidrome plays a few formats plsync itself has no use for.
SONG_EXTS = AUDIO_EXTS | {".aac", ".ape", ".dff", ".dsf", ".m4b", ".mka", ".mpc", ".tta", ".webm", ".wv"}
_DRIVE = re.compile(r"[A-Za-z]:(?=/)")
_BREAKS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


class PlaylistFileError(ValueError):
    """This playlist file can't be changed; the message is for the user."""


def path_key(path: str) -> str:
    """For comparing paths as Navidrome does: upper and lower case, and the two
    ways to write an accented letter, make no difference."""
    return unicodedata.normalize("NFC", path).casefold()


def find_audio(music_dir: Path, path: str) -> str | None:
    """The song file a path from Navidrome names, or None. An absolute path
    starts where Navidrome sees the music folder ("/music/..."), so its first
    folders are dropped until a file is there. Never leaves the music folder."""
    text = path.replace("\\", "/")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if not parts or ".." in parts or len(parts) > MAX_FOLDERS or PurePosixPath(parts[-1]).suffix.lower() not in SONG_EXTS:
        return None
    absolute = text.startswith("/") or _DRIVE.match(text)
    for i in range(len(parts) if absolute else 1):
        file = music_dir.joinpath(*parts[i:])
        if os.path.isfile(file) and file.resolve().is_relative_to(music_dir.resolve()):
            return "/".join(parts[i:])
    return None


@dataclass(frozen=True)
class Entry:
    """One song in a playlist file."""

    line: int                 # which line of the file
    file: str | None          # its file; None when that isn't there (Navidrome skips such a line)
    paths: tuple[str, ...]    # what the line can mean, the likeliest first
    label: str = ""           # what its #EXTINF line calls it: "Artist - Title"


@dataclass(frozen=True)
class _Style:
    """How a line writes its path."""

    start: str | None = None  # put before the path ("", "/music/", "D:/Music/"); None: from the playlist's own folder
    dot: str = ""             # "./" in front
    backslash: bool = False   # Windows
    url: bool = False         # file://, with %20 and the like


class PlaylistText:
    """A playlist file's text, line by line. ``rel``: the file's own path."""

    def __init__(self, data: bytes, rel: str, music_dir: Path) -> None:
        self.music_dir = music_dir
        self.folder = posixpath.dirname(rel)
        self._on_disk: dict[str, str | None] = {"": ""}
        self._listed: dict[str, dict[str, str]] = {}
        text, self.encoding = _decode(data)
        self.lines = list(io.StringIO(text, newline=""))  # each keeps its own line ending
        self.entries = self._read()
        styles = Counter(s for e in self.entries if e.file and (s := self._style_of(self.lines[e.line], e.file)))
        endings = Counter(line[len(line.rstrip("\r\n")):] for line in self.lines)
        del endings[""]
        self._style = styles.most_common(1)[0][0] if styles else _Style()
        self._ending = endings.most_common(1)[0][0] if endings else "\n"

    def data(self) -> bytes:
        return "".join(self.lines).encode(self.encoding)

    # -- changing ----------------------------------------------------------------

    def add(self, file: str, label: str = "", seconds: int | None = None) -> bool:
        """Put a song at the end, written the way the other lines are. False
        when it is in the playlist already."""
        if path_key(file) in self._have:
            return False
        new = [self._spell(file, self._style)]
        if self.labelled:
            text = _BREAKS.sub(" ", label).encode(self.encoding, "replace").decode(self.encoding)
            new.insert(0, f"#EXTINF:{seconds or -1},{text}")
        open_end = self._open_end()
        if open_end:
            self.lines[-1] += self._ending
        self.lines += [line + self._ending for line in new]
        if open_end:
            self.lines[-1] = new[-1]
        self.entries.append(Entry(len(self.lines) - 1, file, (file,), label))
        self._have.add(path_key(file))
        return True

    def remove(self, gone: Iterable[Entry]) -> None:
        """Take songs out, each with its own #EXTINF line (and the #EXT lines
        between the two). Other comments stay."""
        drop: set[int] = set()
        for entry in gone:
            drop.add(entry.line)
            for i in range(entry.line - 1, -1, -1):
                text = self.lines[i].strip()
                if text and not text.startswith("#"):
                    break  # the song before this one
                if _is_extinf(text):
                    drop.update(j for j in range(i, entry.line) if self.lines[j].lstrip().startswith("#EXT"))
                    break
        open_end = self._open_end()
        self.lines = [line for i, line in enumerate(self.lines) if i not in drop]
        if open_end and self.lines:
            self.lines[-1] = self.lines[-1].rstrip("\r\n")
        self.entries = self._read()

    def follow(self, moves: dict[str, str]) -> int:
        """Name the new file of songs that moved (old path -> new path).
        Returns how many lines changed."""
        new = {path_key(old): to for old, to in moves.items()}
        changed = 0
        for entry in self.entries:
            old = next((p for p in ((entry.file,) if entry.file else entry.paths) if path_key(p) in new), None)
            if old is None:
                continue
            line = self.lines[entry.line]
            text = line.rstrip("\r\n")
            self.lines[entry.line] = (self._spell(new[path_key(old)], self._style_of(text, old) or self._style)
                                      + line[len(text):])
            changed += 1
        return changed

    def _open_end(self) -> bool:
        """The last line has no line break. Kept that way."""
        return bool(self.lines) and not self.lines[-1].endswith(("\r", "\n"))

    # -- reading -------------------------------------------------------------------

    def _read(self) -> list[Entry]:
        entries, label = [], ""
        for i, line in enumerate(self.lines):
            text = line.strip()
            if _is_extinf(text):
                label = text.partition(",")[2].strip()
            elif text and not text.startswith("#"):
                paths = self._paths(text)
                entries.append(Entry(i, next((f for p in paths if (f := self._file(p))), None), paths, label))
                label = ""
        self._have = {path_key(e.file) for e in entries if e.file}
        self.labelled = any(_is_extinf(line) for line in self.lines)  # it names its songs in #EXTINF lines
        return entries

    def _paths(self, text: str) -> tuple[str, ...]:
        if text.lower().startswith("file://"):
            text = "/" + unquote(text[7:])
        text = text.replace("\\", "/")
        if len(text) > 4096 or text.count("/") > MAX_FOLDERS:
            return ()
        drive = _DRIVE.match(text)
        if drive or text.startswith("/"):  # it starts at some other root: see find_audio
            parts = [p for p in posixpath.normpath(text[drive.end() if drive else 0:]).split("/") if p]
            parts = parts[1:] if parts and _DRIVE.match(parts[0] + "/") else parts  # file:///D:/Music/...
            return tuple("/".join(parts[i:]) for i in range(len(parts)))
        both = (posixpath.normpath(posixpath.join(self.folder, text)), posixpath.normpath(text))
        return tuple(dict.fromkeys(p for p in both if p != ".." and not p.startswith("../")))

    def _file(self, path: str) -> str | None:
        found = self._real(path) if PurePosixPath(path).suffix.lower() in SONG_EXTS else None
        return found if found and os.path.isfile(self.music_dir.joinpath(found)) else None

    def _real(self, path: str) -> str | None:
        """The path as the disk has it (see ``path_key``), None when it isn't there."""
        if path not in self._on_disk:
            found: str | None = path
            if not os.path.exists(self.music_dir.joinpath(path)):
                parent, name = posixpath.split(path)
                folder = self._real(parent)
                name = self._names(folder).get(path_key(name), "") if folder is not None else ""
                found = posixpath.join(folder or "", name) if name else None
            self._on_disk[path] = found
        return self._on_disk[path]

    def _names(self, folder: str) -> dict[str, str]:
        if folder not in self._listed:
            try:
                names = os.listdir(self.music_dir.joinpath(folder))
            except OSError:
                names = []
            self._listed[folder] = {path_key(n): n for n in names}
        return self._listed[folder]

    # -- how paths are written --------------------------------------------------------

    def _style_of(self, line: str, file: str) -> _Style | None:
        """How ``line`` writes the path of ``file``."""
        text = line.strip()
        url = text.lower().startswith("file://")
        if url:
            text = unquote(text[7:])
        backslash = "\\" in text and "/" not in text
        text = text.replace("\\", "/") if backslash else text
        dot = "./" if text.startswith("./") else ""
        text = text[len(dot):]
        if not url and path_key(text) == path_key(self._from_folder(file)):
            return _Style(dot=dot, backslash=backslash)
        have, want = text.split("/"), file.split("/")
        if path_key("/".join(have[-len(want):])) != path_key(file):
            return None
        return _Style("".join(f"{p}/" for p in have[:-len(want)]), dot, backslash, url)

    def _spell(self, file: str, style: _Style) -> str:
        """The line for ``file``."""
        if "\n" in file or "\r" in file:
            raise PlaylistFileError("This song's file name has a line break in it, which a playlist file can't hold.")
        text = self._from_folder(file) if style.start is None else style.start + file
        if style.url:
            text = "file://" + quote(text, safe="/:")
        else:
            text = style.dot + text
            if text.startswith("#") or text != text.lstrip():
                text = "./" + text  # else it reads as a comment, or loses its first space
            if style.backslash:
                text = text.replace("/", "\\")
        try:
            text.encode(self.encoding)
        except UnicodeEncodeError as exc:
            raise PlaylistFileError("This playlist file is in an old text format that can't hold the file name "
                                    f"“{posixpath.basename(file)}”.") from exc
        return text

    def _from_folder(self, file: str) -> str:
        return posixpath.relpath(file, self.folder) if self.folder else file


def _is_extinf(line: str) -> bool:
    return line.lstrip()[:8].upper() == "#EXTINF:"


def _decode(data: bytes) -> tuple[str, str]:
    """The text and its encoding: UTF-8 with or without a byte order mark, else
    Latin-1 (old .m3u files)."""
    if b"\0" in data:
        raise PlaylistFileError("This playlist file has an unusual text format, so plsync leaves it alone.")
    encoding = "utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8"
    try:
        return data.decode(encoding), encoding
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


# -- the file on disk ------------------------------------------------------------------


def why_not(music_dir: Path, rel: str) -> str:
    """Why plsync can't change this playlist file; "" when it can."""
    try:
        file = _path(music_dir, rel).resolve(strict=True)
        inside = file.is_relative_to(music_dir.resolve())
    except OSError:
        return "plsync can't read this playlist's file."
    if not inside:  # a link to somewhere else
        return "This playlist's file is outside your music folder."
    if not (os.access(file, os.W_OK) and os.access(file.parent, os.W_OK)):
        return "plsync is not allowed to change this playlist's file."
    return ""


def edit(music_dir: Path, rel: str, backups: Path, change: Callable[[PlaylistText], int]) -> int:
    """Let ``change`` work on a playlist file. It returns how many songs it
    changed; with 0 nothing is written."""
    problem = why_not(music_dir, rel)
    if problem:
        raise PlaylistFileError(problem)
    file = _path(music_dir, rel).resolve()  # a link: the file it points to
    text = read(music_dir, rel)
    old = text.data()
    changed = change(text)
    if changed:
        new, was = text.data(), file.stat()
        _keep_copy(old, rel, backups)
        write_atomic(file, new, stat.S_IMODE(was.st_mode))
        if hasattr(os, "chown"):  # matters when plsync runs as root: the file stays yours
            with suppress(OSError):
                os.chown(file, was.st_uid, was.st_gid)
    return changed


def read(music_dir: Path, rel: str) -> PlaylistText:
    file = _path(music_dir, rel)
    if file.stat().st_size > MAX_BYTES:
        raise PlaylistFileError("This file is too big to be a playlist, so plsync leaves it alone.")
    return PlaylistText(file.read_bytes(), rel, music_dir)


def edited_before(rel: str, backups: Path) -> bool:
    """plsync changed this playlist file at some time (there are copies)."""
    return _copies(rel, backups).is_dir()


def _path(music_dir: Path, rel: str) -> Path:
    return music_dir.joinpath(*PurePosixPath(rel).parts)


def _copies(rel: str, backups: Path) -> Path:
    name = sanitize_component(PurePosixPath(rel).stem, "playlist", max_bytes=80)
    return backups / f"{name}-{hashlib.sha256(rel.encode()).hexdigest()[:8]}"


def _keep_copy(data: bytes, rel: str, backups: Path) -> None:
    """The very first copy stays for good: the file before plsync touched it."""
    folder = _copies(rel, backups)
    folder.mkdir(parents=True, exist_ok=True)
    while (copy := folder / f"{datetime.now(UTC):%Y-%m-%d_%H%M%S_%f}{PurePosixPath(rel).suffix.lower()}").exists():
        time.sleep(0.001)
    copy.write_bytes(data)
    for old in sorted(folder.iterdir())[1:1 - BACKUPS_KEPT]:
        old.unlink(missing_ok=True)
