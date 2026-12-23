"""Shared folder cover images (one folder.jpg shown for many albums)."""

from __future__ import annotations


from conftest import make_flac
from test_sync_manager import FakeResolver, FakeScraper, PID, tr  # noqa: F401
from test_sync_manager import env  # noqa: F401  (fixture)

from plsync.library.folder_art import FOLDER_ART_RE, find_shared_folder_art
from plsync.sync.manager import SyncReport


def lister(listing: dict[str, list[str]]):
    return lambda folder: listing.get(folder, [])


def test_names_navidrome_uses_as_album_art() -> None:
    for name in ("folder.jpg", "Folder.JPG", "cover.png", "front.jpeg", "cover.webp"):
        assert FOLDER_ART_RE.match(name), name
    for name in ("discart.jpg", "banner.jpg", "fanart.jpg", "folder.jpg.bak", "album.nfo",
                 "my cover.jpg"):
        assert not FOLDER_ART_RE.match(name), name


def test_mixed_folder_with_folder_jpg_is_reported() -> None:
    files = [("XENITEMENA/a.flac", "Album A"), ("XENITEMENA/b.flac", "Album B"),
             ("XENITEMENA/c.flac", "Album C")]
    issues = find_shared_folder_art(files, lister({"XENITEMENA": ["folder.jpg", "discart.jpg",
                                                                  "a.flac"]}))
    assert len(issues) == 1
    assert issues[0].folder == "XENITEMENA" and issues[0].images == ["folder.jpg"]
    assert issues[0].albums == 3 and "3 different albums" in issues[0].message()


def test_single_album_folder_is_fine() -> None:
    files = [("Artist/Album/01.flac", "Album"), ("Artist/Album/02.flac", "album  "),
             ("Artist/Album/03.flac", None)]
    assert find_shared_folder_art(files, lister({"Artist/Album": ["folder.jpg"]})) == []


def test_mixed_folder_without_art_is_fine() -> None:
    files = [("Flat/a.flac", "A"), ("Flat/b.flac", "B")]
    assert find_shared_folder_art(files, lister({"Flat": ["a.flac", "b.flac", "discart.jpg"]})) == []


def test_root_folder_and_backslashes() -> None:
    files = [("a.flac", "A"), ("b.flac", "B"), ("Sub\\c.flac", "C"), ("Sub\\d.flac", "D")]
    issues = find_shared_folder_art(files, lister({"": ["cover.jpg"], "Sub": ["front.png"]}))
    assert [(i.folder, i.images) for i in issues] == [("", ["cover.jpg"]), ("Sub", ["front.png"])]


def test_sync_reports_shared_folder_art_and_keeps_the_file(env) -> None:  # noqa: F811
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0), tr(1)])
    report = mgr.sync()
    assert report.downloaded == 2 and report.folder_art == []

    # Simulate a flat folder holding both albums, plus a tool-written folder.jpg.
    root = settings.sync.music_dir
    flat = root / "Flat"
    flat.mkdir()
    for i in range(2):
        make_flac(flat / f"{i}.flac", 10)
        db.update_track(tr(i).spotify_id, file_path=f"Flat/{i}.flac")
    (flat / "folder.jpg").write_bytes(b"\xff\xd8\xff fake jpeg")

    report = SyncReport()
    mgr._check_folder_art(report)
    assert report.folder_art == [{"folder": "Flat", "images": ["folder.jpg"], "albums": 2}]
    assert (flat / "folder.jpg").is_file()  # reported, never deleted
