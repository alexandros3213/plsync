"""Vision 10: an app adds and takes out songs in every playlist that comes from a file."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mutagen.flac import FLAC

from conftest import make_flac, with_sync
from plsync.models import Track
from plsync.sync import playlist_edits
from plsync.sync.db import StateDB
from plsync.sync.keep import KEPT_ID, WRONG_PLAYLIST, SongIndex
from plsync.sync.manager import SyncManager
from plsync.web.app import create_app
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr
from test_vision9_share_stats_api import TOKEN, H

DISC, INBOX = "discovery-x", "inbox"
LIST, EDIT = "/api/client/v1/editable-playlists", "/api/client/v1/playlist-edit"


class FakeFiles:
    """What Navidrome's own API would say (``library/navidrome_files.py``)."""

    def __init__(self) -> None:
        self.lists: list[dict] = []
        self.songs: dict[str, str] = {}

    def playlists(self) -> list[dict]:
        return self.lists

    def song_paths(self, ids) -> dict[str, str]:
        return {i: self.songs[i] for i in ids if i in self.songs}


class App:
    """The phone app, plsync behind it, and a music folder."""

    def __init__(self, client: TestClient, mgr: SyncManager, scans: list[int]) -> None:
        self.c, self.mgr, self.db, self.scans = client, mgr, mgr.db, scans
        self.music = mgr.music_dir
        token = client.post("/api/apps/tokens", json={"name": "Phone"}, headers=H).json()["token"]
        self.h = {"Authorization": f"Bearer {token}"}

    def lists(self) -> dict[str, dict]:
        return {p["name"]: p for p in self.c.get(LIST, headers=self.h).json()["playlists"]}

    def post(self, playlist_id: str, action: str, *songs: dict):
        return self.c.post(EDIT, headers=self.h, json={"playlist": {"id": playlist_id}, "action": action,
                                                       "songs": list(songs)})

    def edit(self, playlist_id: str, action: str, *songs: dict) -> dict:
        r = self.post(playlist_id, action, *songs)
        assert r.status_code == 200, r.text
        return r.json()

    def song(self, sid: str) -> dict:
        """A song as the app sees it: Navidrome's id, and a path made up from the tags."""
        row = self.db.track_row(sid)
        self.mgr.navidrome_files.songs[f"nd-{sid}"] = f"/music/{row['file_path']}"
        return {"navidrome_id": f"nd-{sid}", "artist": "made", "title": "up", "path": "made/up.mp3"}

    def m3u(self, playlist_id: str) -> list[str]:
        """The songs in the file of one of plsync's playlists."""
        text = self.mgr._abs(self.db.playlist(playlist_id)["m3u_relpath"]).read_text(encoding="utf-8")
        return [line for line in text.splitlines() if not line.startswith("#")]

    def file(self, rel: str, text: str | bytes) -> Path:
        path = self.music / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        self.mgr.playlist_files.forget()
        return path

    def tagged(self, rel: str, artist: str, title: str) -> None:
        path = self.music / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        make_flac(path, 12)
        f = FLAC(path)
        f["artist"], f["title"] = artist, title
        f.save()


@pytest.fixture
def app(settings, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(playlist_edits, "SCAN_DELAY_S", 0)
    monkeypatch.setattr(playlist_edits, "EDIT_WAIT_S", 2)
    s = with_sync(settings, delete_removed=True)
    s = replace(s, navidrome=replace(s.navidrome, username="me", password="pw"))
    db = StateDB(s.sync.db_path)
    mgr = SyncManager(s, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0), tr(1), tr(2)])
    db.add_local_playlist(DISC, "Discovery A", "discovery")
    db.set_membership(DISC, [Track("dz:1", ("New Artist",), "New Song", "LP", 10_000, 0, track_number=3),
                             Track("dz:2", ("Other Artist",), "Other Song", "EP", 10_000, 1)])
    db.add_local_playlist(INBOX, "Inbox", "inbox")
    db.set_membership(INBOX, [Track("in:9", ("Own Pick",), "Picked", "Album", 10_000, 0)])
    mgr.sync()
    mgr.navidrome_files = FakeFiles()
    scans: list[int] = []
    mgr.trigger_scan = lambda: bool(scans.append(1)) or True
    with TestClient(create_app(mgr, TOKEN)) as c:
        yield App(c, mgr, scans)
    db.close()


# ------------------------------------------------------------------ the list

def test_only_for_apps_with_a_token(app) -> None:
    assert app.c.get(LIST).status_code == 401
    assert app.c.post(EDIT, json={"playlist": {"id": PID}, "action": "add", "songs": [{}]}).status_code == 401
    assert "playlist_edit" in app.c.get("/api/client/v1/info", headers=app.h).json()["features"]


def test_every_playlist_from_a_file_is_listed_with_what_can_be_done(app) -> None:
    app.file("Mine/Road trip 6.2.m3u", "")
    app.file("Mine/most.nsp", '{"name": "Most played", "all": []}')
    app.file("plsync · Upgraded to lossless.m3u8", "#EXTM3U\n")
    app.file(f"{WRONG_PLAYLIST}.m3u", "")
    out = app.lists()
    assert out["My Mix"] == {"navidrome_id": None, "name": "My Mix", "kind": "plsync", "id": PID,
                             "add": True, "remove": True, "note": ""}
    assert out["Road trip 6.2"] == {"navidrome_id": None, "name": "Road trip 6.2", "kind": "file",
                                    "id": "file:Mine/Road trip 6.2.m3u", "add": True, "remove": True, "note": ""}
    assert out["Most played"] == {"navidrome_id": None, "name": "Most played", "kind": "smart",
                                  "id": "file:Mine/most.nsp", "add": False, "remove": False,
                                  "note": "This playlist fills itself by rules."}
    disc = out["Discovery A"]
    assert (disc["add"], disc["remove"]) == (False, True) and "only take songs out" in disc["note"]
    assert out["plsync · Upgraded to lossless"]["kind"] == "smart"
    assert WRONG_PLAYLIST not in out


def test_navidrome_says_which_playlist_a_file_is(app) -> None:
    for name in ("Road", "loose", "Chill", "new"):
        app.file(f"Mine/{name}.m3u", "")

    def nd(pid: str, name: str, path: str, synced: bool = True) -> dict:
        return {"id": pid, "name": name, "path": path, "synced": synced}
    app.mgr.navidrome_files.lists = [
        nd("p1", "My Mix (car)", "/data/Music/My Mix.m3u8"),    # renamed in Navidrome
        nd("p2", "Road", "/data/Music/Mine/Road.m3u"),
        nd("p3", "loose", "/data/Music/Mine/loose.m3u", False),  # Auto-import is off: Navidrome ignores the file
        nd("p4", "chill", ""),                                   # made in Navidrome, by chance the same name
        nd("p5", "Other", "/data/Audiobooks/Mine/other.m3u")]
    out = app.lists()
    assert (out["My Mix (car)"]["navidrome_id"], out["My Mix (car)"]["id"]) == ("p1", PID)
    assert out["Road"]["navidrome_id"] == "p2" and out["new"]["navidrome_id"] is None
    assert not {"loose", "Chill", "chill", "Other"} & set(out)


# ------------------------------------------------------------------ plsync's own playlists

def test_add_a_song_plsync_has(app) -> None:
    out = app.edit(PID, "add", app.song("in:9"))
    assert out == {"done": True, "message": "Added to “My Mix”.", "changed": 1, "reload_after_s": 6}
    assert app.db.membership(PID) == [*IDS[:3], "in:9"] and app.db.is_extra(PID, "in:9")
    assert app.m3u(PID)[-1] == app.db.track_row("in:9")["file_path"]
    assert not app.db.is_kept("in:9") and app.db.playlist(KEPT_ID) is None  # adding isn't keeping
    app.mgr.sync()  # Spotify doesn't have it: it stays all the same
    assert app.db.membership(PID)[-1] == "in:9"
    again = app.edit(PID, "add", app.song("in:9"))
    assert again == {"done": True, "message": "Already in “My Mix”.", "changed": 0, "reload_after_s": 0}


def test_a_song_that_is_only_in_discover_is_kept_too(app) -> None:
    out = app.edit(PID, "add", {"artist": "new artist", "title": "NEW SONG"})  # found by its names
    assert out["message"] == "Added to “My Mix”. It came from Discover, so plsync keeps it."
    file = app.db.track_row("dz:1")["file_path"]
    assert file == "New Artist/LP/03 - New Song.flac" and app.m3u(PID)[-1] == file
    assert app.db.is_kept("dz:1") and app.m3u(KEPT_ID) == [file]
    app.db.set_membership(DISC, [])  # the batch goes
    app.mgr.sync()
    assert (app.music / file).is_file() and app.m3u(PID)[-1] == file


def test_a_song_you_take_out_stays_out_until_you_add_it_again(app) -> None:
    out = app.edit(PID, "remove", {**app.song(IDS[1]), "position": 1})
    assert out == {"done": True, "message": "Removed from “My Mix”.", "changed": 1, "reload_after_s": 6}
    song = app.song(IDS[1])
    assert len(app.m3u(PID)) == 2 and app.db.is_excluded(PID, IDS[1])
    gone = app.edit(PID, "remove", song)
    assert gone["message"] == "This song isn't in “My Mix”." and gone["changed"] == 0
    back = app.edit(PID, "add", song)  # the exclusion is lifted: no second copy, in its old place
    assert back["changed"] == 1 and app.db.membership(PID) == IDS[:3] and not app.db.is_extra(PID, IDS[1])
    assert "Song 1" in app.m3u(PID)[1]
    app.edit(PID, "remove", song)
    app.mgr.sync()  # Spotify still has it
    assert len(app.m3u(PID)) == 2


def test_your_own_song_is_removed_and_one_spotify_lists_later_is_left_out(app) -> None:
    app.edit(PID, "add", app.song("in:9"))
    app.edit(PID, "remove", app.song("in:9"))
    assert app.db.membership(PID) == IDS[:3] and not app.db.is_excluded(PID, "in:9")
    # you add a song here, and later on Spotify too: from then on it is an ordinary one
    app.db.set_membership(INBOX, [tr(5)])
    app.mgr.sync()
    app.edit(PID, "add", app.song(IDS[5]))
    app.mgr.scraper.set([tr(5), tr(0), tr(1), tr(2)])
    app.mgr.sync()
    assert app.db.membership(PID)[0] == IDS[5] and not app.db.is_extra(PID, IDS[5])
    app.edit(PID, "remove", app.song(IDS[5]))
    app.mgr.sync()
    assert not any("Song 5" in line for line in app.m3u(PID))


def test_a_file_you_copied_in_yourself_becomes_your_own_song(app) -> None:
    app.tagged("Rips/tape 1.flac", "Rare Band", "Rare Take")
    app.mgr.navidrome_files.songs["n1"] = "/music/Rips/tape 1.flac"
    before = (app.music / "Rips/tape 1.flac").read_bytes()
    assert app.edit(PID, "add", {"navidrome_id": "n1"})["changed"] == 1
    sid = app.db.membership(PID)[-1]
    row = app.db.track_row(sid)
    assert sid.startswith("up:") and (row["title"], row["status"], row["managed"]) == ("Rare Take", "owned", 0)
    assert app.m3u(PID)[-1] == "Rips/tape 1.flac"
    # the same song in another playlist, now by the path the app has
    app.edit(INBOX, "add", {"artist": "?", "title": "?", "path": "/music/Rips/tape 1.flac"})
    assert app.db.membership(INBOX)[-1] == sid
    app.mgr.sync()
    assert (app.music / "Rips/tape 1.flac").read_bytes() == before


def test_kept_is_a_list_you_can_change(app) -> None:
    app.mgr.keep_song("dz:1")
    out = app.edit(KEPT_ID, "add", app.song("dz:2"))
    assert out["message"] == "Added to “Kept”." and app.db.is_kept("dz:2") and len(app.m3u(KEPT_ID)) == 2
    app.edit(PID, "add", app.song("dz:1"))
    out = app.edit(KEPT_ID, "remove", app.song("dz:1"), app.song("dz:2"))
    assert out["message"] == "Removed 2 songs from “Kept”. They stay in your library."
    files = [app.db.track_row(s)["file_path"] for s in ("dz:1", "dz:2")]
    assert app.m3u(KEPT_ID) == [] and app.m3u(PID)[-1] == files[0]
    app.db.set_membership(DISC, [])  # not even the Discover batch has them any more
    app.mgr.sync()
    assert app.m3u(KEPT_ID) == [] and all((app.music / f).is_file() for f in files)
    assert "back in" in app.mgr.keep_song("dz:1")["message"] and app.m3u(KEPT_ID) == [files[0]]
    app.edit(KEPT_ID, "add", {"id": "dz:2"})
    assert app.m3u(KEPT_ID) == files


def test_discover_only_lets_songs_go(app) -> None:
    r = app.post(DISC, "add", app.song(IDS[0]))
    assert r.status_code == 422 and r.json()["detail"] == "This playlist fills itself. You can only take songs out."
    assert app.edit(DISC, "remove", {"id": "dz:2"})["changed"] == 1
    app.mgr.sync()
    assert len(app.m3u(DISC)) == 1


def test_last_weeks_copy_leaves_out_what_you_took_out(app) -> None:
    app.mgr.set_rotation(PID, "keep")
    assert app.lists()["My Mix"]["add"] is False
    app.edit(PID, "remove", app.song(IDS[0]))
    app.mgr.scraper.set([tr(5), tr(6), tr(7)])
    app.mgr.sync()
    copy, = (p["id"] for p in app.db.playlists() if p["kind"] == "weekly")
    assert app.db.membership(copy) == IDS[1:3]


def test_while_a_sync_runs_the_change_waits(app) -> None:
    list_file = app.file("Mine/a.m3u", "")
    app.mgr._lock.acquire()
    app.mgr.progress = {**app.mgr.progress, "running": True}
    try:
        out = app.edit(PID, "remove", app.song(IDS[0]))
        assert (out["done"], out["changed"], out["reload_after_s"]) == (False, 0, 60) and "sync" in out["message"]
        assert app.post(PID, "add", {"artist": "no", "title": "body"}).status_code == 404  # told at once
        assert len(app.m3u(PID)) == 3
        assert app.edit("file:Mine/a.m3u", "add", app.song(IDS[0]))["done"]  # no sync writes this file
        assert list_file.read_text() != ""
    finally:
        app.mgr.progress["running"] = False
        app.mgr._unlock()
    assert len(app.m3u(PID)) == 2


def test_quick_changes_wait_for_each_other_and_nothing_stays_behind(app) -> None:
    busy, ready = threading.Event(), threading.Event()
    slow = threading.Thread(target=lambda: app.mgr._run_or_queue("Slow", lambda: str(ready.set() or busy.wait(5))))
    slow.start()
    ready.wait(5)
    threading.Timer(0.1, busy.set).start()
    assert app.edit(PID, "remove", app.song(IDS[0]))["done"]  # no sync: worth a moment
    slow.join()
    busy.clear(), ready.clear()
    slow = threading.Thread(target=lambda: app.mgr._run_or_queue("Slow", lambda: str(ready.set() or busy.wait(5))))
    slow.start()
    ready.wait(5)
    assert not app.mgr._run_or_queue("Second", lambda: str(app.db.set_meta("second", "done")))["done"]
    busy.set()
    slow.join()
    assert app.db.meta("second") == "done"  # not only after the next sync


# ------------------------------------------------------------------ other playlist files

def test_a_playlist_file_keeps_its_ways(app) -> None:
    path = app.file("Mine/Old Car.m3u", b"\xef\xbb\xbf#EXTM3U\r\n# my own note\r\n#EXTINF:10,Artist 0 - Song 0\r\n"
                                        b"D:\\Music\\" + app.db.track_row(IDS[0])["file_path"].replace("/", "\\").encode()
                                        + b"\r\n")
    old = path.read_bytes()
    out = app.edit("file:Mine/Old Car.m3u", "add", app.song(IDS[1]))
    assert out == {"done": True, "message": "Added to “Old Car”.", "changed": 1, "reload_after_s": 6}
    new_line = "D:\\Music\\" + app.db.track_row(IDS[1])["file_path"].replace("/", "\\")
    assert path.read_bytes() == old + f"#EXTINF:10,Artist 1 - Song 1\r\n{new_line}\r\n".encode()
    copies = list((app.mgr.cfg.db_path.parent / "playlist-backups").rglob("*.m3u"))
    assert [c.read_bytes() for c in copies] == [old]
    assert app.edit("file:Mine/Old Car.m3u", "add", app.song(IDS[1]))["message"] == "Already in “Old Car”."
    out = app.edit("file:Mine/Old Car.m3u", "remove", app.song(IDS[1]))
    assert out["message"] == "Removed from “Old Car”." and path.read_bytes() == old
    for _ in range(100):
        if app.scans:
            break
        time.sleep(0.01)
    assert app.scans  # Navidrome was asked to read it


def test_position_says_which_copy_and_is_checked(app) -> None:
    a, b = (app.db.track_row(s)["file_path"] for s in IDS[:2])
    path = app.file("x.m3u", f"{a}\nnot there.flac\n{b}\n{a}\n{b}\n")  # Navidrome skips line 2
    app.edit("file:x.m3u", "remove", {**app.song(IDS[0]), "position": 2})
    assert path.read_text() == f"{a}\nnot there.flac\n{b}\n{b}\n"
    app.edit("file:x.m3u", "remove", {**app.song(IDS[1]), "position": 0})  # that is another song: the first copy goes
    assert path.read_text() == f"{a}\nnot there.flac\n{b}\n"


def test_without_navidromes_help_songs_are_found_by_name(app) -> None:
    app.mgr.navidrome_files = None
    app.tagged("Rips/tape.flac", "Rare Band", "Rare Take")
    from plsync.library import index
    index.scan(app.db, app.music)
    path = app.file("Mine/x.m3u", "")
    assert app.edit("file:Mine/x.m3u", "add", {"artist": "ARTIST 0", "title": "song 0"},
                    {"artist": "Rare Band", "title": "rare take"}, {"artist": "no", "title": "body"}) == {
        "done": True, "changed": 2, "reload_after_s": 6,
        "message": "Added 2 songs to “x”. plsync can't find 1 song in your music folder."}
    assert path.read_text() == f"../{app.db.track_row(IDS[0])['file_path']}\n../Rips/tape.flac\n"
    app.edit("file:Mine/x.m3u", "remove", {"artist": "rare band", "title": "Rare Take", "path": "made/up.flac"})
    assert path.read_text() == f"../{app.db.track_row(IDS[0])['file_path']}\n"


def test_a_discover_song_in_a_playlist_file_is_kept_and_followed(app) -> None:
    path = app.file("Mine/x.m3u", "")
    out = app.edit("file:Mine/x.m3u", "add", app.song("dz:1"))
    assert "plsync keeps it" in out["message"] and app.db.is_kept("dz:1")
    assert path.read_text() == "../New Artist/LP/03 - New Song.flac\n"  # keeping it moved the file
    app.mgr.scraper.set([tr(0, title="Better Name"), tr(1), tr(2)])  # and so may a sync
    app.edit("file:Mine/x.m3u", "add", app.song(IDS[0]))
    app.mgr.sync()
    assert "Better Name" in app.db.track_row(IDS[0])["file_path"]
    assert path.read_text().splitlines()[1] == "../" + app.db.track_row(IDS[0])["file_path"]


def test_a_song_in_a_playlist_file_you_edited_is_not_deleted(app) -> None:
    files = [app.music / app.db.track_row(s)["file_path"] for s in IDS[:3]]
    app.file("untouched.m3u", app.db.track_row(IDS[1])["file_path"] + "\n")
    app.file("x.m3u", "")
    app.edit("file:x.m3u", "add", app.song(IDS[2]))
    app.mgr.scraper.set([tr(0)])  # both leave the Spotify playlist, and DELETE_REMOVED is on
    app.mgr.sync(force=True)
    assert [f.is_file() for f in files] == [True, False, True]


# ------------------------------------------------------------------ what is refused

def test_unknown_and_impossible_things(app) -> None:
    app.file("most.nsp", '{"name": "Most played", "all": []}')
    outside = app.music.parent / "secret.m3u"
    outside.write_text("x")
    song = app.song(IDS[0])
    for pid in ("nope", "file:../secret.m3u", f"file:{outside}", "file:nope.m3u", "secret.m3u"):
        r = app.post(pid, "add", song)
        assert (r.status_code, r.json()["detail"]) == (404, "plsync doesn't know this playlist.")
    assert outside.read_text() == "x"
    r = app.post("file:most.nsp", "remove", song)
    assert (r.status_code, r.json()["detail"]) == (422, "This playlist fills itself by rules.")
    app.file("x.m3u", "")
    for pid in (PID, "file:x.m3u"):
        for action in ("add", "remove"):
            for ref in ({}, {"artist": "no", "title": "body"}, {"path": "../../secret.m3u"}, {"id": "nope"},
                        {"navidrome_id": "../../x"}):
                r = app.post(pid, action, ref)
                assert (r.status_code, r.json()["detail"]) == (404, "plsync can't find this song in your music folder.")
    for bad in ({"songs": []}, {"songs": [song] * 501}, {"songs": [{**song, "position": -1}]}, {"action": "rename"},
                {"songs": [{"path": "x" * 5000}]}, {"playlist": {"id": ""}}, {"playlist": {"id": ["x"]}}):
        body = {"playlist": {"id": PID}, "action": "add", "songs": [song], **bad}
        assert app.c.post(EDIT, headers=app.h, json=body).status_code == 422
    assert len(app.m3u(PID)) == 3


def test_a_playlist_file_that_cannot_be_changed(app, monkeypatch) -> None:
    app.file("x.m3u", "")
    monkeypatch.setattr(playlist_edits.playlist_edit, "write_atomic", lambda *a: (_ for _ in ()).throw(OSError("full")))
    r = app.post("file:x.m3u", "add", app.song(IDS[0]))
    assert (r.status_code, r.json()["detail"]) == (422, "plsync couldn't change this playlist's file.")
    assert (app.music / "x.m3u").read_text() == ""


def test_songs_with_several_artists_are_found_by_navidromes_name() -> None:
    rows = [{"spotify_id": "a", "mb_recording_id": None, "file_path": "x.flac",
             "artists_json": '["Ann", "Bo & Co"]', "title": "Duet"}]
    for artist in ("Ann • Bo & Co", "Ann, Bo & Co", "ann", "Bo & Co"):
        assert SongIndex(rows).find({"artist": artist, "title": "duet"}) == ["a"], artist
    assert SongIndex(rows).find({"artist": "Cy", "title": "Duet"}) == []
