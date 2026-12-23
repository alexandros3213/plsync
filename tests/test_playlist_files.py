"""Playlist files in the music folder, named the way Navidrome names them (vision 9)."""

from __future__ import annotations

from pathlib import Path

from plsync.library.playlist_files import PlaylistFiles, navidrome_name, playlist_file_names


def write(path: Path, text: str, *, bom: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))
    return path


def test_names_follow_navidrome(tmp_path: Path) -> None:
    assert navidrome_name(write(tmp_path / "bolta 6.2.m3u8", "#EXTM3U\nA/b.flac\n")) == "bolta 6.2"
    assert navidrome_name(write(tmp_path / "x.m3u", "#EXTM3U\n#PLAYLIST: Road trip \nA/b.flac\n", bom=True)) == "Road trip"
    assert navidrome_name(write(tmp_path / "empty.m3u", "#PLAYLIST:\n")) == "empty"  # an empty name doesn't count
    assert navidrome_name(write(tmp_path / "smart.nsp", '{"name": "Most played", "all": []}')) == "Most played"
    assert navidrome_name(write(tmp_path / "broken.nsp", "{not json")) == "broken"
    assert navidrome_name(tmp_path / "gone.m3u8") == "gone"  # unreadable: the file name


def test_walk_finds_nested_files_and_skips_hidden_ones(tmp_path: Path) -> None:
    write(tmp_path / "bolta 6.2.m3u8", "#EXTM3U\n")
    write(tmp_path / "Uni_core" / "Uni-core" / "Uni-core.M3U8", "#EXTM3U\n")
    write(tmp_path / "Uni_core" / "Uni-core" / "01 - Song.flac", "")
    write(tmp_path / ".trash" / "Old.m3u8", "#EXTM3U\n")
    write(tmp_path / ".hidden.m3u8", "#EXTM3U\n")
    write(tmp_path / "Again" / "bolta 6.2.m3u", "#EXTM3U\n")  # same name twice: listed once
    assert playlist_file_names(tmp_path) == ["bolta 6.2", "Uni-core"]


def test_names_are_remembered_for_a_while(tmp_path: Path) -> None:
    files = PlaylistFiles(lambda: tmp_path, ttl=3600)
    assert files.names() == []
    write(tmp_path / "New.m3u8", "#EXTM3U\n")
    assert files.names() == []  # still the remembered answer
    assert PlaylistFiles(lambda: tmp_path, ttl=0).names() == ["New"]
    assert PlaylistFiles(lambda: tmp_path / "missing").names() == []
