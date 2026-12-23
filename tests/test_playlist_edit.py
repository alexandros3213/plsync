"""Adding and taking out songs in playlist files someone else made (vision 10)."""

from __future__ import annotations

import os
import unicodedata
from pathlib import Path

import pytest

from plsync.library.playlist_edit import (
    BACKUPS_KEPT, PlaylistFileError, PlaylistText, edit, edited_before, find_audio, path_key, why_not,
)

SONGS = ("Artist/Album/01 - One.flac", "Artist/Album/02 - Two.flac", "Other/Three.mp3", "Mine/Café.mp3")


@pytest.fixture
def music(tmp_path: Path) -> Path:
    root = tmp_path / "music"
    for rel in SONGS:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"x")
    return root


def text(music: Path, content: str | bytes, rel: str = "list.m3u8") -> PlaylistText:
    return PlaylistText(content if isinstance(content, bytes) else content.encode("utf-8"), rel, music)


def added(music: Path, content: str | bytes, song: str, rel: str = "list.m3u8", **kw: object) -> bytes:
    t = text(music, content, rel)
    assert t.add(song, **kw)  # type: ignore[arg-type]
    return t.data()


# ------------------------------------------------------------------ writing like the other lines

@pytest.mark.parametrize(("rel", "line", "new"), [
    ("list.m3u8", "Artist/Album/01 - One.flac", "Other/Three.mp3"),
    ("Lists/list.m3u8", "../Artist/Album/01 - One.flac", "../Other/Three.mp3"),
    ("Lists/list.m3u8", "Artist/Album/01 - One.flac", "Other/Three.mp3"),  # from the music folder
    ("Artist/Album/list.m3u", "01 - One.flac", "../../Other/Three.mp3"),   # next to its songs
    ("Lists/list.m3u", "/music/Artist/Album/01 - One.flac", "/music/Other/Three.mp3"),
    ("list.m3u", "/Artist/Album/01 - One.flac", "/Other/Three.mp3"),
    ("list.m3u", "./Artist/Album/01 - One.flac", "./Other/Three.mp3"),
    ("Lists/list.m3u", "..\\Artist\\Album\\01 - One.flac", "..\\Other\\Three.mp3"),
    ("list.m3u", "D:\\Music\\Artist\\Album\\01 - One.flac", "D:\\Music\\Other\\Three.mp3"),
    ("list.m3u", "D:/Music/Artist/Album/01 - One.flac", "D:/Music/Other/Three.mp3"),
    ("list.m3u", "\\\\nas\\music\\Artist\\Album\\01 - One.flac", "\\\\nas\\music\\Other\\Three.mp3"),
    ("list.m3u", "file:///music/Artist/Album/01%20-%20One.flac", "file:///music/Other/Three.mp3"),
    ("list.m3u", "file:///D:/Music/Artist/Album/01%20-%20One.flac", "file:///D:/Music/Other/Three.mp3"),
])
def test_a_new_line_copies_the_path_style(music: Path, rel: str, line: str, new: str) -> None:
    assert added(music, f"#EXTM3U\n{line}\n", "Other/Three.mp3", rel).decode() == f"#EXTM3U\n{line}\n{new}\n"
    # and that new line is understood again: the song is in the playlist now
    assert not text(music, f"{line}\n{new}\n", rel).add("Other/Three.mp3")


def test_most_lines_decide_and_missing_files_have_no_say(music: Path) -> None:
    content = ("/old/disk/Gone.flac\n/old/disk/Also gone.flac\n/music/Artist/Album/01 - One.flac\n"
               "Artist/Album/01 - One.flac\nArtist/Album/02 - Two.flac\n")
    assert added(music, content, "Other/Three.mp3").decode() == content + "Other/Three.mp3\n"


def test_an_empty_file_gets_paths_from_its_own_folder(music: Path) -> None:
    assert added(music, "", "Other/Three.mp3", "Lists/New.m3u8") == b"../Other/Three.mp3\n"
    assert added(music, "#EXTM3U\n", "Other/Three.mp3", "New.m3u8") == b"#EXTM3U\nOther/Three.mp3\n"


def test_line_endings_and_byte_order_mark_stay(music: Path) -> None:
    before = b"\xef\xbb\xbf#EXTM3U\r\n#PLAYLIST:My caf\xc3\xa9\r\n# a note\r\nArtist/Album/01 - One.flac\r\n"
    assert added(music, before, "Mine/Café.mp3") == before + "Mine/Café.mp3\r\n".encode()
    # no line break at the end: it stays that way, for adding and for taking out
    t = text(music, b"Other/Three.mp3\r\nArtist/Album/01 - One.flac")
    t.add("Artist/Album/02 - Two.flac")
    assert t.data() == b"Other/Three.mp3\r\nArtist/Album/01 - One.flac\r\nArtist/Album/02 - Two.flac"
    t.remove(t.entries[-1:])
    assert t.data() == b"Other/Three.mp3\r\nArtist/Album/01 - One.flac"
    # an old Mac's lone carriage returns
    assert added(music, b"#EXTM3U\rOther/Three.mp3\r", SONGS[0]) == b"#EXTM3U\rOther/Three.mp3\rArtist/Album/01 - One.flac\r"


def test_latin1_stays_latin1(music: Path) -> None:
    before = "#EXTM3U\n#EXTINF:3,Ána - Café\nMine/Café.mp3\n".encode("latin-1")
    t = text(music, before, "old.m3u")
    assert [e.file and path_key(e.file) for e in t.entries] == [path_key("Mine/Café.mp3")]
    t.add("Other/Three.mp3", "Bjørk – 東京", 61)
    assert t.data() == before + "#EXTINF:61,Bjørk ? ??\nOther/Three.mp3\n".encode("latin-1")
    with pytest.raises(PlaylistFileError, match="old text format"):
        t.add("Mine/東京.mp3")


def test_extinf_only_when_the_file_has_it(music: Path) -> None:
    before = "#EXTM3U\n#EXTINF:10,Artist - One\nArtist/Album/01 - One.flac\n"
    assert added(music, before, "Other/Three.mp3", label="Other -\nThree\x07", seconds=200).decode() == (
        before + "#EXTINF:200,Other - Three \nOther/Three.mp3\n")
    assert added(music, before, "Other/Three.mp3", label="Other - Three").decode().endswith(
        "#EXTINF:-1,Other - Three\nOther/Three.mp3\n")  # length not known
    assert b"EXTINF" not in added(music, "#EXTM3U\n" + SONGS[0] + "\n", "Other/Three.mp3", label="x", seconds=3)


def test_names_that_would_read_as_something_else(music: Path) -> None:
    assert added(music, "", "#1 Hits/a.mp3") == b"./#1 Hits/a.mp3\n"
    assert added(music, "", " space/a.mp3") == b"./ space/a.mp3\n"
    with pytest.raises(PlaylistFileError, match="line break"):
        text(music, "").add("Evil\n/etc/passwd.mp3")


# ------------------------------------------------------------------ the same song, taking out

def test_a_song_is_added_once(music: Path) -> None:
    before = "#EXTM3U\nARTIST/album/01 - one.FLAC\n"  # as Navidrome, upper and lower case don't matter
    t = text(music, before)
    assert not t.add("Artist/Album/01 - One.flac") and t.data().decode() == before
    assert t.add("Other/Three.mp3") and not t.add("Other/Three.mp3")


def test_only_lines_with_a_file_count_as_shown(music: Path) -> None:
    t = text(music, "#EXTM3U\nGone/x.flac\nartist/ALBUM/02 - two.flac\nhttp://radio/x.mp3\n../../etc/passwd.mp3\n"
                    "Other/Three.mp3\nArtist/Album\n")
    assert [path_key(e.file) for e in t.entries if e.file] == ["artist/album/02 - two.flac", "other/three.mp3"]
    assert t.entries[0].paths == ("Gone/x.flac",) and t.entries[0].file is None


def test_names_are_compared_as_navidrome_does(music: Path) -> None:
    """Upper and lower case, and the two ways to write an accent (a Mac's playlist)."""
    line = unicodedata.normalize("NFD", "MINE/Café.MP3")
    assert line != "MINE/Café.MP3"
    t = text(music, f"{line}\nMine/None.mp3\nNowhere/Café.mp3\n")
    assert [e.file and path_key(e.file) for e in t.entries] == [path_key("Mine/Café.mp3"), None, None]
    assert not t.add("Mine/Café.mp3")
    assert t.follow({"Mine/Café.mp3": "Mine/New.mp3"}) == 1 and t.lines[0] == "Mine/New.mp3\n"


def test_taking_out_a_song_takes_its_own_lines_only(music: Path) -> None:
    content = ("#EXTM3U\n#EXTENC:UTF-8\n#PLAYLIST:Mix\n#EXTINF:1,Artist - One\n#EXTVLCOPT:x\n# keep me\n"
               "Artist/Album/01 - One.flac\n\n#EXTINF:2,Artist - Two\nArtist/Album/02 - Two.flac\nOther/Three.mp3\n")
    t = text(music, content)
    t.remove([t.entries[0], t.entries[2]])
    assert t.data().decode() == ("#EXTM3U\n#EXTENC:UTF-8\n#PLAYLIST:Mix\n# keep me\n\n#EXTINF:2,Artist - Two\n"
                                 "Artist/Album/02 - Two.flac\n")
    assert [e.label for e in t.entries] == ["Artist - Two"]
    t.remove(t.entries)
    assert t.data().decode() == "#EXTM3U\n#EXTENC:UTF-8\n#PLAYLIST:Mix\n# keep me\n\n"


def test_moved_songs_are_followed(music: Path) -> None:
    content = ("#EXTINF:1,A - B\r\n..\\Old\\a.mp3\r\n/music/Old/a.mp3\r\nfile:///music/Old/b%20c.mp3\r\n"
               "../Other/Three.mp3\r\n")
    t = text(music, content, "Lists/x.m3u")
    assert t.follow({"Old/a.mp3": "New/a #1.flac", "Old/b c.mp3": "New/b c.flac"}) == 3
    assert t.data().decode() == ("#EXTINF:1,A - B\r\n..\\New\\a #1.flac\r\n/music/New/a #1.flac\r\n"
                                 "file:///music/New/b%20c.flac\r\n../Other/Three.mp3\r\n")
    assert t.follow({"Elsewhere/x.mp3": "y.mp3"}) == 0


# ------------------------------------------------------------------ the file on disk

def test_a_copy_is_kept_before_each_change(music: Path, tmp_path: Path) -> None:
    file, backups = music / "Lists" / "My: mix.m3u8", tmp_path / "backups"
    if os.name == "nt":
        file = music / "Lists" / "My mix.m3u8"
    file.parent.mkdir()
    file.write_bytes(b"#EXTM3U\n")
    rel = file.relative_to(music).as_posix()
    assert not edited_before(rel, backups)
    assert edit(music, rel, backups, lambda t: 0) == 0 and not backups.exists()  # nothing changed: nothing written

    assert edit(music, rel, backups, lambda t: int(t.add("Other/Three.mp3"))) == 1
    assert file.read_bytes() == b"#EXTM3U\n../Other/Three.mp3\n"
    folder, = backups.iterdir()
    assert [p.read_bytes() for p in folder.iterdir()] == [b"#EXTM3U\n"] and edited_before(rel, backups)

    def swap(t: PlaylistText) -> int:
        t.remove(t.entries)
        return int(t.add(SONGS[swap.n % 2]))  # type: ignore[attr-defined]
    for swap.n in range(BACKUPS_KEPT + 3):  # type: ignore[attr-defined]
        edit(music, rel, backups, swap)
    copies = sorted(folder.iterdir())
    assert len(copies) == BACKUPS_KEPT and all(b"Artist/Album" in p.read_bytes() for p in copies[1:])
    assert copies[0].read_bytes() == b"#EXTM3U\n"  # the file as it was before the first change
    assert [p.name for p in file.parent.iterdir()] == [file.name]  # no temp file left
    # another list with the same name has its own copies
    (music / file.name).write_bytes(b"")
    edit(music, file.name, backups, lambda t: int(t.add("Other/Three.mp3")))
    assert len(list(backups.iterdir())) == 2


def test_no_copy_no_change(music: Path, tmp_path: Path) -> None:
    (music / "x.m3u8").write_bytes(b"#EXTM3U\n")
    (tmp_path / "blocked").write_bytes(b"a file, not a folder")
    with pytest.raises(OSError):
        edit(music, "x.m3u8", tmp_path / "blocked", lambda t: int(t.add("Other/Three.mp3")))
    assert (music / "x.m3u8").read_bytes() == b"#EXTM3U\n"


def link_folder(target: Path, at: Path) -> None:
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(at))  # needs no special rights
    else:
        at.symlink_to(target, target_is_directory=True)


def test_a_linked_folder_outside_the_music_folder_is_refused(music: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.m3u8").write_bytes(b"#EXTM3U\n")
    (outside / "secret.mp3").write_bytes(b"x")
    link_folder(outside, music / "Linked")
    assert "outside your music folder" in why_not(music, "Linked/x.m3u8")
    with pytest.raises(PlaylistFileError, match="outside your music folder"):
        edit(music, "Linked/x.m3u8", tmp_path / "b", lambda t: int(t.add("Other/Three.mp3")))
    assert (outside / "x.m3u8").read_bytes() == b"#EXTM3U\n" and not (tmp_path / "b").exists()
    assert find_audio(music, "Linked/secret.mp3") is None


def test_links_to_playlist_files(music: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.m3u8"
    outside.write_bytes(b"#EXTM3U\n")
    (music / "Lists").mkdir()
    (music / "Lists" / "real.m3u8").write_bytes(b"#EXTM3U\n")
    try:
        (music / "out.m3u8").symlink_to(outside)
        (music / "in.m3u8").symlink_to(music / "Lists" / "real.m3u8")
    except OSError:
        pytest.skip("this computer doesn't allow links")
    assert "outside your music folder" in why_not(music, "out.m3u8")
    with pytest.raises(PlaylistFileError, match="outside your music folder"):
        edit(music, "out.m3u8", tmp_path / "b", lambda t: int(t.add("Other/Three.mp3")))
    assert outside.read_bytes() == b"#EXTM3U\n"
    # a link that stays inside: the real file changes, the link stays a link
    assert why_not(music, "in.m3u8") == ""
    edit(music, "in.m3u8", tmp_path / "b", lambda t: int(t.add("Other/Three.mp3")))
    assert (music / "in.m3u8").is_symlink()
    assert (music / "Lists" / "real.m3u8").read_bytes() == b"#EXTM3U\nOther/Three.mp3\n"


def test_files_plsync_leaves_alone(music: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (music / "wide.m3u8").write_bytes("#EXTM3U\n".encode("utf-16"))
    with pytest.raises(PlaylistFileError, match="unusual text format"):
        edit(music, "wide.m3u8", tmp_path / "b", lambda t: 1)
    (music / "big.m3u8").write_bytes(b"# x\n" * 10)
    monkeypatch.setattr("plsync.library.playlist_edit.MAX_BYTES", 20)
    with pytest.raises(PlaylistFileError, match="too big"):
        edit(music, "big.m3u8", tmp_path / "b", lambda t: 1)
    assert "can't read" in why_not(music, "gone.m3u8")
    monkeypatch.setattr("plsync.library.playlist_edit.os.access", lambda path, mode: False)
    assert "not allowed" in why_not(music, "big.m3u8")


def test_find_audio(music: Path, tmp_path: Path) -> None:
    (tmp_path / "secret.mp3").write_bytes(b"x")
    (music / "notes.txt").write_bytes(b"x")
    (music / "One.flac").write_bytes(b"x")
    assert find_audio(music, "/music/Artist/Album/01 - One.flac") == "Artist/Album/01 - One.flac"
    assert find_audio(music, "/data/lib/music/Other/Three.mp3") == "Other/Three.mp3"
    assert find_audio(music, "D:\\Music\\Other\\Three.mp3") == "Other/Three.mp3"
    assert find_audio(music, "Other/Three.mp3") == "Other/Three.mp3"
    assert find_audio(music, "Made up/One.flac") is None  # a path from tags must fit as it is
    for bad in ("", "/", "../secret.mp3", "/music/../secret.mp3", "Other/../../secret.mp3", "notes.txt", "Artist",
                "a\0b.mp3", "x" * 5000 + ".mp3", "/".join("a" * 500) + ".mp3", str(tmp_path / "secret.mp3")):
        assert find_audio(music, bad) is None, bad
