from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath

from mutagen.flac import FLAC
from mutagen.id3 import ID3, TIT2, TPE1, TXXX

from conftest import make_flac, make_mp3
from plsync.library.index import guess_from_path, load_items, scan
from plsync.sync.db import StateDB


def tagged_flac(path: Path, title: str, artist: str, seconds: float = 10, sid: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    make_flac(path, seconds)
    audio = FLAC(path)
    audio["TITLE"], audio["ARTIST"], audio["ALBUM"] = [title], [artist], ["Some Album"]
    if sid:
        audio["SPOTIFY_TRACK_ID"] = [sid]
    audio.save()
    return path


def test_scan_reads_tags_and_durations(tmp_path: Path) -> None:
    music = tmp_path / "music"
    tagged_flac(music / "A" / "x.flac", "Καλημέρα", "Άρτιστ", 12)
    (music / "B").mkdir(parents=True)
    mp3 = make_mp3(music / "B" / "y.mp3", 5)
    tags = ID3()
    tags.add(TIT2(encoding=3, text=["Song B"]))
    tags.add(TPE1(encoding=3, text=["Artist B", "Guest"]))
    tags.add(TXXX(encoding=3, desc="SPOTIFY_TRACK_ID", text=["0VjIjW4GlUZAMYd2vXMi3b"]))
    tags.save(mp3, v2_version=4)
    db = StateDB(tmp_path / "s.db")
    report = scan(db, music)
    assert report.files == 2 and report.read == 2
    items = {i.path: i for i in load_items(db)}
    assert items["A/x.flac"].title == "Καλημέρα" and items["A/x.flac"].artists == ("Άρτιστ",)
    assert abs(items["A/x.flac"].duration_ms - 12_000) < 50
    assert items["B/y.mp3"].artists == ("Artist B", "Guest")
    assert items["B/y.mp3"].spotify_id == "0VjIjW4GlUZAMYd2vXMi3b"


def test_scan_is_incremental_and_tracks_removals(tmp_path: Path) -> None:
    music = tmp_path / "music"
    f1 = tagged_flac(music / "a.flac", "One", "A")
    tagged_flac(music / "b.flac", "Two", "B")
    db = StateDB(tmp_path / "s.db")
    assert scan(db, music).read == 2
    assert scan(db, music).read == 0  # nothing changed
    audio = FLAC(f1)
    audio["TITLE"] = ["One (edited)"]
    audio.save()
    os.utime(f1, ns=(f1.stat().st_atime_ns, f1.stat().st_mtime_ns + 10_000_000))
    r = scan(db, music)
    assert r.read == 1 and {i.title for i in load_items(db)} == {"One (edited)", "Two"}
    (music / "b.flac").unlink()
    assert scan(db, music).removed == 1 and [i.path for i in load_items(db)] == ["a.flac"]


def test_untagged_and_broken_files_fall_back_to_path(tmp_path: Path) -> None:
    music = tmp_path / "music"
    (music / "Artist X" / "Album").mkdir(parents=True)
    make_flac(music / "Artist X" / "Album" / "03 - Untagged Song.flac", 5)
    (music / "Some Band - Broken File.mp3").write_bytes(b"not audio")
    db = StateDB(tmp_path / "s.db")
    r = scan(db, music)
    assert r.errors == 1
    rows = {row["path"]: row for row in db.library_files()}
    a = rows["Artist X/Album/03 - Untagged Song.flac"]
    assert a["title"] == "Untagged Song" and json.loads(a["artists_json"]) == ["Artist X"]
    assert a["tag_source"] == "filename"
    b = rows["Some Band - Broken File.mp3"]
    assert b["title"] == "Broken File" and json.loads(b["artists_json"]) == ["Some Band"]


def test_hidden_and_non_audio_files_ignored(tmp_path: Path) -> None:
    music = tmp_path / "music"
    music.mkdir()
    make_flac(music / ".x.flac.partial.flac", 1)
    (music / "cover.jpg").write_bytes(b"jpg")
    (music / "playlist.m3u8").write_text("#EXTM3U\n")
    assert scan(StateDB(tmp_path / "s.db"), music).files == 0


def test_missing_music_dir_leaves_index_alone(tmp_path: Path) -> None:
    db = StateDB(tmp_path / "s.db")
    music = tmp_path / "music"
    tagged_flac(music / "a.flac", "One", "A")
    scan(db, music)
    assert scan(db, tmp_path / "unmounted").files == 0
    assert len(load_items(db)) == 1  # a missing mount must not wipe the index


def test_guess_from_path() -> None:
    assert guess_from_path(PurePosixPath("Artist/Album/01 - Title.flac")) == (["Artist"], "Title")
    assert guess_from_path(PurePosixPath("01. Band - Song Name.mp3")) == (["Band"], "Song Name")
    assert guess_from_path(PurePosixPath("Loose.flac")) == ([], "Loose")
