"""Vision 9: kept Discover songs, the "wrong songs" Navidrome playlist, suspects."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from conftest import with_sync
from plsync.models import Track
from plsync.sync.db import StateDB
from plsync.sync.keep import KEPT_ID, WRONG_PLAYLIST, SongIndex, plsync_written_names
from plsync.sync.manager import ManualError, SyncManager
from plsync.sync.wrong import suspect_reason
from test_sync_manager import PID, FakeResolver, FakeScraper, tr

DISC = "discovery-x"
DISC_NAME = "2026-06-03 · Discovery A"


class FakeNavidrome:
    def __init__(self, lists: dict[str, list[dict]], names: dict[str, str] | None = None) -> None:
        self.lists = lists  # id -> songs
        self.names = names or {k: k for k in lists}
        self.created: list[str] = []
        self.removed: list[tuple[str, list[int]]] = []
        self.closed = False
        self.changed: dict[str, str] = {}
        self.reads: list[str] = []

    def playlists_full(self):
        return [{"id": k, "name": self.names[k], "owner": "me", "songs": len(v), "changed": self.changed.get(k, "")}
                for k, v in self.lists.items()]

    def playlist_songs(self, pid):
        self.reads.append(pid)
        return list(self.lists[pid])

    def create_playlist(self, name):
        self.created.append(name)
        self.lists[name] = []
        self.names[name] = name
        return name

    def remove_from_playlist(self, pid, idx):
        self.removed.append((pid, idx))
        self.lists[pid] = [s for i, s in enumerate(self.lists[pid]) if i not in idx]

    def close(self):
        self.closed = True


@pytest.fixture
def env(settings, tmp_path: Path):
    s = with_sync(settings, delete_removed=True)
    s = replace(s, navidrome=replace(s.navidrome, username="me", password="pw"))
    db = StateDB(s.sync.db_path)
    mgr = SyncManager(s, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    db.add_local_playlist(DISC, DISC_NAME, "discovery")
    db.set_membership(DISC, [Track("dz:1", ("New Artist",), "New Song", "LP", 10_000, 0, track_number=3),
                             Track("dz:2", ("Other Artist",), "Other Song", "EP", 10_000, 1)])
    mgr.navidrome_factory = lambda: FakeNavidrome({})
    yield mgr, db, s
    db.close()


def test_keep_song_moves_it_into_the_library_and_protects_it(env) -> None:
    mgr, db, s = env
    mgr.sync()
    before = db.track_row("dz:1")["file_path"]
    assert before.startswith("Discovery/")
    out = mgr.keep_song("dz:1", via="phone app")
    assert out["done"] and "kept" in out["message"]
    row = db.track_row("dz:1")
    assert row["kept_at"] and row["kept_via"] == "phone app"
    assert row["file_path"] == "New Artist/LP/03 - New Song.flac"
    assert (s.sync.music_dir / row["file_path"]).is_file()
    assert not (s.sync.music_dir / before).exists()
    assert "dz:1" in db.membership(KEPT_ID)
    # the Discover batch goes away: the kept song stays (it is in "Kept"), the other is deleted
    db.set_membership(DISC, [])
    mgr.sync()
    assert (s.sync.music_dir / "New Artist/LP/03 - New Song.flac").is_file()
    assert db.track_row("dz:2")["status"] == "removed"
    # a second keep is harmless
    assert "already kept" in mgr.keep_song("dz:1")["message"]


def test_keep_song_into_a_plsync_playlist(env) -> None:
    mgr, db, s = env
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0)])
    mgr.sync()
    out = mgr.keep_song("dz:2", playlist_id=PID)
    assert "added to" in out["message"]
    assert db.membership(PID)[-1] == "dz:2" and db.is_extra(PID, "dz:2")
    mgr.scraper.set([tr(0)])
    mgr.sync()  # a Spotify read keeps your own addition
    assert "dz:2" in db.membership(PID)
    with pytest.raises(ManualError):
        mgr.keep_song("dz:2", playlist_id="nope")


def test_navidrome_playlist_keeps_discover_songs(env) -> None:
    mgr, db, s = env
    mgr.sync()
    nd = FakeNavidrome({
        "road": [{"id": "n1", "artist": "new artist", "title": "New Song", "path": "x/y.flac", "mbid": ""}],
        "smart": [{"id": "n2", "artist": "Other Artist", "title": "Other Song", "path": "", "mbid": ""}],
        "mirror": [{"id": "n3", "artist": "Other Artist", "title": "Other Song", "path": "", "mbid": ""}],
    }, names={"road": "Road trip", "smart": "plsync · Unplayed discoveries", "mirror": DISC_NAME})
    mgr.navidrome_factory = lambda: nd
    mgr.sync()
    assert db.is_kept("dz:1") and not db.is_kept("dz:2")  # plsync's own playlists don't count
    assert db.track_row("dz:1")["kept_via"] == "Navidrome playlist “Road trip”"
    assert nd.created == [WRONG_PLAYLIST] and nd.closed



def test_unchanged_navidrome_playlists_are_not_read_again(env) -> None:
    mgr, db, s = env
    mgr.sync()
    nd = FakeNavidrome({"mine": [{"id": "n9", "artist": "Nobody", "title": "Else", "path": "", "mbid": ""}]},
                       names={"mine": "Mine"})
    nd.changed = {"mine": "2026-12-01T10:00:00Z"}
    mgr.navidrome_factory = lambda: nd
    mgr.sync()
    mgr.sync()
    assert nd.reads == ["mine"]  # the second sync skipped it: same "changed" time
    nd.changed["mine"] = "2026-12-02T10:00:00Z"
    mgr.sync()
    assert nd.reads == ["mine", "mine"]

def test_wrong_songs_playlist_searches_again(env) -> None:
    mgr, db, s = env
    mgr.sync()
    path = s.sync.music_dir / db.track_row("dz:2")["file_path"]
    nd = FakeNavidrome({WRONG_PLAYLIST: [
        {"id": "n1", "artist": "Other Artist", "title": "Other Song", "path": "", "mbid": ""},
        {"id": "n9", "artist": "Nobody", "title": "Unknown", "path": "", "mbid": ""},
    ]})
    mgr.navidrome_factory = lambda: nd
    mgr.resolver.fail.add("dz:2")  # the new search finds nothing this time
    mgr.sync()
    row = db.track_row("dz:2")
    assert row["status"] == "failed" and not path.exists()
    assert db.query("SELECT COUNT(*) AS n FROM rejected_files WHERE spotify_id='dz:2'")[0]["n"] == 1
    assert nd.removed == [(WRONG_PLAYLIST, [0])]
    assert [x["title"] for x in nd.lists[WRONG_PLAYLIST]] == ["Unknown"]  # not ours: left there


def test_navidrome_down_changes_nothing(env) -> None:
    mgr, db, s = env

    def down():
        raise OSError("down")
    mgr.navidrome_factory = down
    mgr.sync()
    assert db.track_row("dz:1")["status"] == "done"


def test_wrong_song_replaced_by_another(env, monkeypatch) -> None:
    mgr, db, s = env
    mgr.sync()
    monkeypatch.setattr(mgr, "search_now", lambda sid: {"message": "searching"})  # no background run
    monkeypatch.setattr(mgr, "_read_one_song",
                        lambda text: Track("dz:99", ("Right Artist",), "Right Song", None, 10_000, 0))
    out = mgr.wrong_song("dz:1", "another_song", replacement="Right Artist - Right Song")
    assert out["done"] and out["id"] == "dz:99"
    assert db.is_excluded(DISC, "dz:1")
    order = db.membership(DISC)
    assert order.index("dz:99") == order.index("dz:1") + 1
    with pytest.raises(ManualError):
        mgr.wrong_song("dz:1", "another_song", replacement="")
    with pytest.raises(ManualError):
        mgr.wrong_song("dz:1", "bogus")


def test_suspect_reason() -> None:
    assert suspect_reason(200, 201, "Music/Artist/Album/03 - Title.flac", "Artist", "Title") is None
    assert "longer" in suspect_reason(200, 260, "Artist - Title.flac", "Artist", "Title")
    assert "shorter" in suspect_reason(200, 150, "Artist - Title.flac", "Artist", "Title")
    assert "file name" in suspect_reason(200, 200, "Totally Different - Thing.mp3", "Artist", "Title")
    # a short song: 6 s slack wins over 5 %
    assert suspect_reason(60, 65, "Artist - Title.flac", "Artist", "Title") is None



def test_suspect_name_check_is_lenient_where_names_say_little() -> None:
    # Greek song, Latin file name; "Remastered" tag on Spotify only; a bare track number.
    assert suspect_reason(200, 200, "Music/Πιστιόλης/Album/03 - Xenitemena.flac", "Πιστιόλης", "Ξενιτεμένα") is None
    assert suspect_reason(200, 200, "Queen/A Night/11 - Bohemian Rhapsody.flac", "Queen",
                          "Bohemian Rhapsody - Remastered 2011") is None
    assert suspect_reason(200, 200, "Music/Album/03.flac", "Artist", "Title") is None
    assert "file name" in suspect_reason(200, 200, "Queen/Greatest/01 - Another One Bites the Dust.flac",
                                         "Queen", "Bohemian Rhapsody")

def test_suspects_are_listed_and_cleared(env) -> None:
    mgr, db, s = env
    mgr.sync()
    # FakeResolver's file is called "f": every download looks suspect
    ids = {x["id"] for x in mgr.suspects_view()}
    assert ids == {"dz:1", "dz:2"}
    mgr.clear_suspect("dz:1")
    assert {x["id"] for x in mgr.suspects_view()} == {"dz:2"}


def test_song_index_prefers_mbid_then_path_then_names() -> None:
    rows = [
        {"spotify_id": "a", "mb_recording_id": "mb-a", "file_path": "Artist/Album/01 - Song.flac",
         "artists_json": '["Artist"]', "title": "Song"},
        {"spotify_id": "b", "mb_recording_id": None, "file_path": "Discovery/X/Artist - Song.flac",
         "artists_json": '["Artist"]', "title": "Song"},
    ]
    idx = SongIndex(rows)
    assert idx.find({"mbid": "mb-a"}) == ["a"]
    assert idx.find({"path": "/music/Discovery/X/Artist - Song.flac"}) == ["b"]
    assert sorted(idx.find({"artist": "ARTIST", "title": "song"})) == ["a", "b"]


def test_plsync_written_names() -> None:
    names = plsync_written_names([{"name": "My Mix", "m3u_relpath": "lists/My Mix (2).m3u8"}])
    assert names == {"my mix", "my mix (2)"}
