"""Tag files with the scraped metadata and place them in the library.

* MP3: every existing ID3v1/ID3v2/APEv2 tag is removed, then a fresh ID3v2.4
  tag is written (TPE1, TPE2, TIT2, TALB, TRCK, TXXX:SPOTIFY_TRACK_ID).
* FLAC: Vorbis comments and any prepended ID3 are removed, then ARTIST,
  ALBUMARTIST, TITLE, ALBUM, TRACKNUMBER, SPOTIFY_TRACK_ID are written.
* Cover: when the Spotify album cover is given it becomes the only embedded
  picture; otherwise the file's own embedded front cover is kept (re-added
  with a neutral description). (Stripping all art made Navidrome show an
  unrelated album's cover for these albums.)
* Nothing else survives (v4.1): no comments, encoder or ripper notes, the
  uploader's lyrics or extra pictures, FLAC APPLICATION/CUESHEET blocks; the
  FLAC vendor string is the flac tool's. A file shared back on Soulseek says
  nothing about where it came from. Lyrics are kept only when a plugin wrote
  them.

TPE2/ALBUMARTIST (the primary artist) is added beyond the four required
frames so Navidrome does not split an album across featured-artist variants.

Everything is idempotent: tags are rebuilt from scratch with fixed padding,
so tagging the same file twice gives byte-identical output, and the target
path is a pure function of the track.
"""

from __future__ import annotations

import logging
import os
import shutil
import unicodedata
from collections.abc import Callable
from pathlib import Path, PurePosixPath

import mutagen
from mutagen.apev2 import APENoHeaderError, APEv2
from mutagen.flac import FLAC
from mutagen.id3 import ID3, TALB, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK, TXXX, UFID, ID3NoHeaderError
from mutagen.id3 import delete as id3_delete
from mutagen.mp3 import MP3

from plsync.models import Track
from plsync.tagging.artwork import apic_frame, flac_picture
from plsync.tagging.convert import is_wav, wav_to_flac

log = logging.getLogger(__name__)

UNKNOWN_ARTIST = "Unknown Artist"
UNKNOWN_ALBUM = "Unknown Album"
MAX_COMPONENT_BYTES = 120
TAG_PADDING = 1024

_FORBIDDEN = set('<>:"/\\|?*')
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class TaggingError(RuntimeError):
    pass


def sanitize_component(value: str, fallback: str = "Unknown", max_bytes: int = MAX_COMPONENT_BYTES) -> str:
    """Make one path component safe on ext4, exFAT, NTFS and SMB shares."""
    text = unicodedata.normalize("NFC", value)
    text = "".join(
        "_" if (c in _FORBIDDEN or ord(c) < 32 or ord(c) == 127) else c for c in text
    )
    text = " ".join(text.split())  # collapse whitespace
    text = text.strip(" .")  # no leading/trailing dots or spaces
    if not text:
        text = fallback
    if text.split(".")[0].upper() in _WINDOWS_RESERVED:
        text = f"_{text}"
    encoded = text.encode("utf-8")
    if len(encoded) > max_bytes:
        text = encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip(" .")
    return text or fallback


def library_relpath(track: Track, ext: str, layout: str = "artist_album",
                    playlist: str | None = None) -> PurePosixPath:
    """Where a file goes in the library, by ``layout``:

    * ``artist_album`` (default): ``Artist/Album/NN - Title.ext``
    * ``album``: ``Artist - Album/NN - Title.ext``
    * ``artist``: ``Artist/Title.ext``
    * ``playlist``: ``<playlist>/Artist - Title.ext`` (the first playlist the
      track is in; falls back to ``artist_album`` when there is none)
    * ``discovery``: ``Discovery/<batch>/Artist - Title.ext``
    * ``weekly``: ``<playlist>/<year>/Artist - Title.ext`` with ``playlist``
      given as ``"<name>/<year>"`` (Discover Weekly)

    NN is the album track number, or 00 when Spotify did not expose one. Tags
    are the same in every layout, so Navidrome groups albums identically.
    """
    ext = ext.lower().lstrip(".")
    artist = sanitize_component(track.primary_artist, UNKNOWN_ARTIST)
    album = sanitize_component(track.album or UNKNOWN_ALBUM, UNKNOWN_ALBUM)
    number = f"{track.track_number:02d}" if track.track_number else "00"
    # leave room for the number prefix and extension within the byte budget
    title = sanitize_component(track.title, "Untitled", MAX_COMPONENT_BYTES - 16)
    if layout == "album":
        folder = sanitize_component(f"{track.primary_artist} - {track.album or UNKNOWN_ALBUM}", UNKNOWN_ALBUM)
        return PurePosixPath(folder, f"{number} - {title}.{ext}")
    if layout == "artist":
        return PurePosixPath(artist, f"{title}.{ext}")
    if layout == "discovery" and playlist:
        name = sanitize_component(f"{track.primary_artist} - {track.title}", "Untitled",
                                  MAX_COMPONENT_BYTES - 8)
        return PurePosixPath("Discovery", sanitize_component(playlist, "Discovery"), f"{name}.{ext}")
    if layout == "weekly" and playlist:
        folder, _, year = playlist.rpartition("/")
        name = sanitize_component(f"{track.primary_artist} - {track.title}", "Untitled",
                                  MAX_COMPONENT_BYTES - 8)
        return PurePosixPath(sanitize_component(folder or playlist, "Weekly"),
                             sanitize_component(year, "Undated"), f"{name}.{ext}")
    if layout == "playlist" and playlist:
        name = sanitize_component(f"{track.primary_artist} - {track.title}", "Untitled",
                                  MAX_COMPONENT_BYTES - 8)
        return PurePosixPath(sanitize_component(playlist, "Playlist"), f"{name}.{ext}")
    return PurePosixPath(artist, album, f"{number} - {title}.{ext}")


def disambiguate(relpath: PurePosixPath, spotify_id: str) -> PurePosixPath:
    """Variant of ``relpath`` used when a *different* track already owns it."""
    return relpath.with_name(f"{relpath.stem} [{spotify_id[:8]}]{relpath.suffix}")


def detect_format(path: Path) -> str:
    try:
        audio = mutagen.File(path)
    except mutagen.MutagenError as exc:
        raise TaggingError(f"{path.name}: unreadable audio file: {exc}") from exc
    if isinstance(audio, FLAC):
        return "flac"
    if isinstance(audio, MP3):
        return "mp3"
    raise TaggingError(f"{path.name}: unsupported or unreadable audio file")


def _mb_tags(track: Track) -> dict[str, list[str]]:
    """MusicBrainz IDs (Picard's tag names); Navidrome uses them for grouping
    and scrobblers for matching."""
    out: dict[str, list[str]] = {}
    if track.mb_recording_id:
        out["MUSICBRAINZ_TRACKID"] = [track.mb_recording_id]
    if track.mb_release_id:
        out["MUSICBRAINZ_ALBUMID"] = [track.mb_release_id]
    if track.mb_release_group_id:
        out["MUSICBRAINZ_RELEASEGROUPID"] = [track.mb_release_group_id]
    if track.mb_artist_ids:
        out["MUSICBRAINZ_ARTISTID"] = list(track.mb_artist_ids)
    return out


_MP3_MB = {"MUSICBRAINZ_ALBUMID": "MusicBrainz Album Id",
           "MUSICBRAINZ_RELEASEGROUPID": "MusicBrainz Release Group Id",
           "MUSICBRAINZ_ARTISTID": "MusicBrainz Artist Id"}


LYRICS_KEYS = ("LYRICS", "UNSYNCEDLYRICS")  # FLAC lyrics tags

# Files carry only the song's own metadata (v4.1): nothing that tells where a
# file came from, who had it or which tool fetched it. Everything else in the
# downloaded file (comments, encoder notes, the uploader's lyrics, extra
# pictures, ripper logs, ReplayGain from another master...) is dropped.
# Lyrics stay only when a plugin wrote them (``keep_lyrics``).
NEUTRAL_VENDOR = "reference libFLAC 1.4.3 20230623"  # what the flac tool writes
FLAC_DROP_BLOCKS = (2, 5)  # APPLICATION (e.g. ripper data), CUESHEET
PLSYNC_NOTE = "plsync:"  # old marker (until v4.0): "plsync:upgraded <date>" comments, now removed


def _mp3_lyrics(path: Path) -> list:
    """Lyrics frames (USLT/SYLT) already in the file."""
    try:
        old = ID3(path)
    except (ID3NoHeaderError, OSError, ValueError):
        return []
    return old.getall("USLT") + old.getall("SYLT")


def upgrade_note(path: Path) -> str | None:
    """The day from an old "plsync:upgraded <day>" comment, if the file has one
    (moved into the database by the Clean tags job)."""
    try:
        if detect_format(path) == "mp3":
            try:
                comments = [str(t) for f in ID3(path).getall("COMM") for t in f.text]
            except ID3NoHeaderError:
                return None
        else:
            comments = list(FLAC(path).get("COMMENT", []))
    except (OSError, ValueError, mutagen.MutagenError):
        return None
    for c in comments:
        if c.startswith(f"{PLSYNC_NOTE}upgraded "):
            return c.split(" ", 1)[1].strip() or None
    return None


def _front_cover(path: Path) -> tuple[bytes, str] | None:
    """The file's own front cover (front cover first), kept when no cover was
    fetched; it is re-added with a neutral description. Read by the file's
    content, not its name: retags work on a temporary ".retag" copy."""
    try:
        if detect_format(path) == "mp3":
            try:
                frames = sorted(ID3(path).getall("APIC"), key=lambda f: f.type != 3)
            except ID3NoHeaderError:
                return None
            return (frames[0].data, frames[0].mime or "image/jpeg") if frames else None
        pics = sorted(FLAC(path).pictures, key=lambda p: p.type != 3)
        return (pics[0].data, pics[0].mime or "image/jpeg") if pics else None
    except (TaggingError, OSError, ValueError, mutagen.MutagenError):
        return None


def _write_mp3(path: Path, track: Track, cover: bytes | None, mb_ids: bool = True,
               keep_lyrics: bool = False) -> None:
    keep = None if cover else _front_cover(path)
    lyrics = _mp3_lyrics(path) if keep_lyrics else []
    id3_delete(path, delete_v1=True, delete_v2=True)
    try:
        APEv2(path).delete(path)
    except APENoHeaderError:
        pass
    tags = ID3()
    tags.add(TPE1(encoding=3, text=list(track.artists)))
    tags.add(TPE2(encoding=3, text=[track.album_artist or track.primary_artist]))
    tags.add(TIT2(encoding=3, text=[track.title]))
    tags.add(TALB(encoding=3, text=[track.album or UNKNOWN_ALBUM]))
    if track.track_number:
        tags.add(TRCK(encoding=3, text=[str(track.track_number)]))
    if track.disc_number:
        tags.add(TPOS(encoding=3, text=[str(track.disc_number)]))
    if track.year:
        tags.add(TDRC(encoding=3, text=[str(track.year)]))
    if track.has_spotify_page:
        tags.add(TXXX(encoding=3, desc="SPOTIFY_TRACK_ID", text=[track.spotify_id]))
    if mb_ids:
        for key, values in _mb_tags(track).items():
            if key == "MUSICBRAINZ_TRACKID":
                tags.add(UFID(owner="http://musicbrainz.org", data=values[0].encode()))
            else:
                tags.add(TXXX(encoding=3, desc=_MP3_MB[key], text=values))
    if cover:
        tags.add(apic_frame(cover))
    elif keep:
        tags.add(apic_frame(*keep))
    for frame in lyrics:
        tags.add(frame)
    tags.save(path, v1=0, v2_version=4, padding=lambda _info: TAG_PADDING)


def _write_flac(path: Path, track: Track, cover: bytes | None, mb_ids: bool = True,
                keep_lyrics: bool = False) -> None:
    audio = FLAC(path)
    keep = None if cover else _front_cover(path)
    audio.clear_pictures()  # every picture, whatever its type or description
    if cover:
        audio.add_picture(flac_picture(cover))
    elif keep:
        audio.add_picture(flac_picture(*keep))
    audio.metadata_blocks[:] = [b for b in audio.metadata_blocks
                                if getattr(b, "code", None) not in FLAC_DROP_BLOCKS]
    if audio.tags is None:
        audio.add_tags()
    assert audio.tags is not None
    lyrics = {k: audio[k] for k in LYRICS_KEYS if k in audio} if keep_lyrics else {}
    audio.tags.clear()
    audio.tags.vendor = NEUTRAL_VENDOR
    for key, values in lyrics.items():
        audio[key] = values
    audio["ARTIST"] = list(track.artists)
    audio["ALBUMARTIST"] = [track.album_artist or track.primary_artist]
    audio["TITLE"] = [track.title]
    audio["ALBUM"] = [track.album or UNKNOWN_ALBUM]
    if track.track_number:
        audio["TRACKNUMBER"] = [str(track.track_number)]
    if track.disc_number:
        audio["DISCNUMBER"] = [str(track.disc_number)]
    if track.year:
        audio["DATE"] = [str(track.year)]
    if track.has_spotify_page:
        audio["SPOTIFY_TRACK_ID"] = [track.spotify_id]
    if mb_ids:
        for key, values in _mb_tags(track).items():
            audio[key] = values
    audio.save(deleteid3=True, padding=lambda _info: TAG_PADDING)


def write_tags(path: Path, track: Track, cover: bytes | None = None, *, mb_ids: bool = True,
               keep_lyrics: bool = False) -> str:
    """Replace all tags on ``path`` with ``track``'s metadata (and ``cover``,
    if given): song metadata only. ``keep_lyrics``: keep the lyrics already in
    the file (only when a plugin wrote them). Returns the format ("mp3" / "flac")."""
    fmt = detect_format(path)
    if fmt == "mp3":
        _write_mp3(path, track, cover, mb_ids, keep_lyrics)
    else:
        _write_flac(path, track, cover, mb_ids, keep_lyrics)
    return fmt


def read_tags(path: Path) -> dict[str, list[str]]:
    """Normalized view of the tags we write (used by tests and diagnostics)."""
    fmt = detect_format(path)
    if fmt == "mp3":
        tags = ID3(path)
        mapping = {"TPE1": "artist", "TPE2": "albumartist", "TIT2": "title",
                   "TALB": "album", "TRCK": "tracknumber"}
        out = {name: [str(t) for t in tags[frame].text] for frame, name in mapping.items() if frame in tags}
        if "TXXX:SPOTIFY_TRACK_ID" in tags:
            out["spotify_track_id"] = [str(t) for t in tags["TXXX:SPOTIFY_TRACK_ID"].text]
        out["_version"] = [f"2.{tags.version[1]}"]
        return out
    audio = FLAC(path)
    return {k.lower(): list(v) for k, v in (audio.tags or {}).items()}


def _atomic_copy(src: Path, dest: Path) -> None:
    """Copy src to dest via a temp file in dest's directory, then rename, so
    Navidrome never sees a half-written file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.partial")
    try:
        with open(src, "rb") as fsrc, open(tmp, "wb") as fdst:
            shutil.copyfileobj(fsrc, fdst, 1024 * 1024)
            fdst.flush()
            os.fsync(fdst.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()


def install(
    staged: Path,
    track: Track,
    library_root: Path,
    taken: set[str] | None = None,
    may_overwrite: Callable[[PurePosixPath], bool] | None = None,
    cover: bytes | None = None,
    layout: str = "artist_album",
    playlist: str | None = None,
    mb_ids: bool = True,
) -> PurePosixPath:
    """Tag a validated staging file and move it into the library.

    ``taken`` holds library-relative paths owned by *other* tracks; if the
    computed path collides with one, a disambiguated name is used so one
    track can never overwrite another's file. If ``may_overwrite`` is given,
    an existing file at the target is replaced only when it returns True
    (e.g. it is this track's own earlier download); otherwise the
    disambiguated name is used, so a file the user owns is never overwritten.
    Returns the relative path.
    """
    if is_wav(staged):
        staged = wav_to_flac(staged)  # lossless; raises (keeping the WAV) on any problem
    fmt = write_tags(staged, track, cover, mb_ids=mb_ids)
    rel = library_relpath(track, fmt, layout, playlist)
    if taken and str(rel) in taken:
        rel = disambiguate(rel, track.spotify_id)
    dest = library_root.joinpath(*rel.parts)
    if may_overwrite is not None and dest.exists() and not may_overwrite(rel):
        rel = disambiguate(rel, track.spotify_id)
        dest = library_root.joinpath(*rel.parts)
    _atomic_copy(staged, dest)
    staged.unlink(missing_ok=True)
    log.info("installed %s", rel)
    return rel


def retag_in_place(path: Path, track: Track, cover: bytes | None = None, *, mb_ids: bool = True,
                   keep_lyrics: bool = False) -> None:
    """Re-apply tags to a file already in the library (idempotent). Writes to
    a sibling temp copy and swaps it in, so Navidrome never reads a file
    mid-rewrite (adding a cover rewrites the whole file)."""
    tmp = path.with_name(f".{path.name}.retag")
    try:
        shutil.copy2(path, tmp)
        write_tags(tmp, track, cover, mb_ids=mb_ids, keep_lyrics=keep_lyrics)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
