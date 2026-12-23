from __future__ import annotations

from dataclasses import replace
from pathlib import Path, PurePosixPath

import pytest
from mutagen.id3 import ID3, COMM, TCON

from conftest import make_flac, make_mp3
from plsync.models import Track
from plsync.tagging.normalize import (
    install,
    library_relpath,
    read_tags,
    sanitize_component,
    write_tags,
)


@pytest.mark.parametrize("raw,expected", [
    ("AC/DC", "AC_DC"),
    ('What? "Why" <now>', "What_ _Why_ _now_"),
    ("  spaced   out  ", "spaced out"),
    ("trailing dots...", "trailing dots"),
    ("...", "Unknown"),
    ("CON", "_CON"),
    ("tab\there", "tab_here"),
    ("Beyoncé", "Beyoncé"),  # NFC
])
def test_sanitize_component(raw: str, expected: str) -> None:
    assert sanitize_component(raw) == expected


def test_sanitize_truncates_on_utf8_boundary() -> None:
    out = sanitize_component("é" * 200, max_bytes=51)
    assert len(out.encode()) <= 51
    out.encode("utf-8").decode("utf-8")  # still valid


def test_library_relpath(track: Track) -> None:
    assert library_relpath(track, "flac") == PurePosixPath(
        "Rick Astley/Whenever You Need Somebody/01 - Never Gonna Give You Up.flac")


def test_library_relpath_unknowns() -> None:
    t = Track("4uLU6hMCjMI75M1A2tKUQC", ("AC/DC", "X"), "T.N.T.", None, 1000, 7)
    assert library_relpath(t, ".MP3") == PurePosixPath("AC_DC/Unknown Album/00 - T.N.T.mp3")


def test_mp3_tags_written_as_id3v24_and_stale_tags_stripped(tmp_path: Path, track: Track) -> None:
    f = make_mp3(tmp_path / "a.mp3", 5)
    stale = ID3()
    stale.add(TCON(encoding=3, text=["Junk"]))
    stale.add(COMM(encoding=3, lang="eng", desc="", text=["ripped by x"]))
    stale.save(f, v2_version=3)

    t = replace(track, artists=("Rick Astley", "Guest"))
    assert write_tags(f, t) == "mp3"
    tags = read_tags(f)
    assert tags["_version"] == ["2.4"]
    assert tags["artist"] == ["Rick Astley", "Guest"]
    assert tags["albumartist"] == ["Rick Astley"]
    assert tags["title"] == ["Never Gonna Give You Up"]
    assert tags["album"] == ["Whenever You Need Somebody"]
    assert tags["tracknumber"] == ["1"]
    assert tags["spotify_track_id"] == [t.spotify_id]
    raw = ID3(f)
    assert "TCON" not in raw and not raw.getall("COMM")


def test_flac_tags_written_and_stale_stripped(tmp_path: Path, track: Track) -> None:
    from mutagen.flac import FLAC
    f = make_flac(tmp_path / "a.flac", 5)
    audio = FLAC(f)
    audio["COMMENT"] = ["junk"]
    audio["ARTIST"] = ["Wrong"]
    audio.save()

    assert write_tags(f, track) == "flac"
    tags = read_tags(f)
    assert tags["artist"] == ["Rick Astley"]
    assert tags["title"] == ["Never Gonna Give You Up"]
    assert tags["tracknumber"] == ["1"]
    assert "comment" not in tags


@pytest.mark.parametrize("maker,ext", [(make_mp3, "mp3"), (make_flac, "flac")])
def test_tagging_is_idempotent_byte_for_byte(tmp_path: Path, track: Track, maker, ext: str) -> None:
    f = maker(tmp_path / f"a.{ext}", 5)
    write_tags(f, track)
    first = f.read_bytes()
    write_tags(f, track)
    assert f.read_bytes() == first


def test_missing_track_number_omits_trck(tmp_path: Path, track: Track) -> None:
    f = make_mp3(tmp_path / "a.mp3", 5)
    write_tags(f, replace(track, track_number=None))
    assert "tracknumber" not in read_tags(f)


def test_install_moves_into_library(tmp_path: Path, track: Track) -> None:
    (tmp_path / "staging").mkdir()
    staged = make_flac(tmp_path / "staging" / "x.flac", 5)
    lib = tmp_path / "music"
    rel = install(staged, track, lib)
    assert rel == PurePosixPath("Rick Astley/Whenever You Need Somebody/01 - Never Gonna Give You Up.flac")
    assert (lib / rel).is_file() and not staged.exists()
    assert not list((lib / rel).parent.glob(".*partial"))


def test_install_twice_gives_identical_result(tmp_path: Path, track: Track) -> None:
    lib = tmp_path / "music"
    rel1 = install(make_mp3(tmp_path / "1.mp3", 5), track, lib)
    data1 = (lib / rel1).read_bytes()
    rel2 = install(make_mp3(tmp_path / "2.mp3", 5), track, lib)
    assert rel1 == rel2 and (lib / rel2).read_bytes() == data1


def test_install_does_not_overwrite_other_tracks_file(tmp_path: Path, track: Track) -> None:
    lib = tmp_path / "music"
    rel1 = install(make_mp3(tmp_path / "1.mp3", 5), track, lib)
    other = replace(track, spotify_id="0VjIjW4GlUZAMYd2vXMi3b")
    rel2 = install(make_mp3(tmp_path / "2.mp3", 5), other, lib, taken={str(rel1)})
    assert rel2 != rel1 and "[0VjIjW4G]" in rel2.name
    assert (lib / rel1).is_file() and (lib / rel2).is_file()


def test_unreadable_file_raises(tmp_path: Path, track: Track) -> None:
    from plsync.tagging.normalize import TaggingError
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"not audio at all")
    with pytest.raises(TaggingError):
        write_tags(bad, track)
