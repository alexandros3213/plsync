"""Phase 8: Navidrome smart playlists (.nsp) and what stars and ratings do."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from conftest import make_flac, make_mp3, with_sync
from plsync.discovery.engine import Discovery
from plsync.settings_store import DEFS_BY_KEY
from plsync.sync import smart
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.tagging.normalize import upgrade_note, write_tags
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr


def nd_settings(settings, **kw):
    settings = with_sync(settings, delete_removed=True)
    return replace(settings, navidrome=replace(settings.navidrome, **kw))


@pytest.fixture
def make(settings, tmp_path: Path):
    made = []

    def build(**kw):
        s = nd_settings(settings, **kw)
        db = StateDB(s.sync.db_path)
        mgr = SyncManager(s, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
        made.append(db)
        return mgr, db, s
    yield build
    for db in made:
        db.close()


# ------------------------------------------------------------------ smart playlists

def test_smart_playlist_rules() -> None:
    u = smart.rules("unplayed_discoveries", discovery_prefix="Discovery", heavy_plays=10)
    assert u["name"] == "plsync · Unplayed discoveries"
    assert u["all"] == [{"startsWith": {"filepath": "Discovery/"}}, {"is": {"playcount": 0}}]
    # v4.1: written by plsync as a plain .m3u8 (files carry no plsync note any more)
    assert smart.rules("upgraded", discovery_prefix="x", heavy_plays=1) is None
    assert smart.plain_filename("upgraded") == "plsync · Upgraded to lossless.m3u8"
    assert smart.rules("heavy_rotation", discovery_prefix="x", heavy_plays=7) is None  # needs Navidrome's playlists
    h = smart.rules("heavy_rotation", discovery_prefix="x", heavy_plays=7, playlist_ids=["a", "b"])
    assert h["all"] == [{"gt": {"playcount": 7}}, {"notInPlaylist": {"id": "a"}}, {"notInPlaylist": {"id": "b"}}]
    assert json.loads(smart.render(h)) == h


def test_sync_writes_the_chosen_smart_playlists(make) -> None:
    mgr, db, s = make(smart_playlists=("unplayed_discoveries", "heavy_rotation"))
    mgr.navidrome_playlists = lambda: [{"id": "p1", "name": "Road trip"}, {"id": "p2", "name": "plsync · Upgraded to lossless"}]
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0)])
    mgr.sync()
    folder = s.sync.music_dir
    unplayed = json.loads((folder / "plsync · Unplayed discoveries.nsp").read_text(encoding="utf-8"))
    assert unplayed["all"][0] == {"startsWith": {"filepath": "Discovery/"}}
    heavy = json.loads((folder / "plsync · Played a lot, in no playlist.nsp").read_text(encoding="utf-8"))
    assert heavy["all"][1:] == [{"notInPlaylist": {"id": "p1"}}]  # plsync's own smart playlists don't count
    assert not (folder / "plsync · Upgraded to lossless.nsp").exists()

    def down():
        raise OSError("Navidrome is down")
    mgr.navidrome_playlists = down
    mgr.settings_provider = None
    mgr.settings = replace(s, navidrome=replace(s.navidrome, smart_playlists=("heavy_rotation",)))
    mgr.sync()
    assert (folder / "plsync · Played a lot, in no playlist.nsp").exists()  # kept as it was
    assert not (folder / "plsync · Unplayed discoveries.nsp").exists()  # switched off: removed


def test_old_upgrade_note_is_read_then_removed(tmp_path: Path) -> None:
    """Until v4.0 the file carried "plsync:upgraded <day>"; v4.1 reads it once
    (Clean tags moves it into the database) and the next retag drops it."""
    from mutagen.flac import FLAC
    from mutagen.id3 import COMM, ID3
    flac, mp3 = make_flac(tmp_path / "a.flac", 2), make_mp3(tmp_path / "a.mp3", 2)
    write_tags(flac, tr(0))
    a = FLAC(flac)
    a["COMMENT"] = ["plsync:upgraded 2026-11-22"]
    a.save()
    write_tags(mp3, tr(0))
    t = ID3(mp3)
    t.add(COMM(encoding=3, lang="eng", desc="plsync", text=["plsync:upgraded 2026-11-22"]))
    t.save(mp3)
    for f in (flac, mp3):
        assert upgrade_note(f) == "2026-11-22"
        write_tags(f, tr(0))
        assert upgrade_note(f) is None
    assert "COMMENT" not in FLAC(flac)
    assert ID3(mp3).getall("COMM") == []


# ------------------------------------------------------------------ stars and ratings

def discovery_songs(mgr, db) -> None:
    db.add_local_playlist("discovery-a", "Discovery A", "discovery")
    db.set_membership("discovery-a", [tr(0), tr(1), tr(2, artists=("Blocked Artist",))])
    db.upsert_candidates([{"id": IDS[2], "artist": "Blocked Artist", "title": "Song 2", "album": None,
                           "duration_ms": 10_000, "source": "deezer", "score": 1, "reason": "x"}])
    mgr.sync()


def test_loved_songs_are_kept(make) -> None:
    mgr, db, s = make(keep_loved=True)
    discovery_songs(mgr, db)
    mgr.ratings = lambda: [{"artist": "Artist 0", "title": "Song 0", "rating": 5, "starred": False},
                           {"artist": "Artist 1", "title": "Song 1", "rating": 0, "starred": True},
                           {"artist": "Someone", "title": "Not in Discover", "rating": 5, "starred": True}]
    mgr.sync()
    kept = db.playlist("kept")
    assert kept["kind"] == "kept" and kept["name"] == "Kept"
    assert [r["spotify_id"] for r in db.playlist_entries("kept")] == [IDS[0], IDS[1]]
    mgr.sync()
    assert len(db.playlist_entries("kept")) == 2  # not added twice
    seeds = {x.name: x.weight for x in Discovery(db, lambda: s)._playlist_seeds()}
    assert seeds == {"Artist 0": 2.0, "Artist 1": 2.0}  # Kept songs count double for Discover


def test_one_star_drops_a_discover_song(make) -> None:
    mgr, db, s = make(keep_loved=False, one_star_drop=True, one_star_block=True)
    discovery_songs(mgr, db)
    path = s.sync.music_dir / db.track_row(IDS[2])["file_path"]
    assert path.is_file()
    mgr.ratings = lambda: [{"artist": "Blocked Artist", "title": "Song 2", "rating": 1, "starred": False}]
    mgr.sync()
    assert db.is_excluded("discovery-a", IDS[2])
    assert db.candidate(IDS[2])["state"] == "dismissed"
    assert "blocked artist" in {r["artist_key"] for r in db.blocked_artists()}
    assert not path.exists()  # in no other playlist: the usual removal rules delete it
    events = db.query("SELECT outcome, reason FROM run_events WHERE spotify_id=? ORDER BY rowid DESC LIMIT 1", (IDS[2],))
    assert events and "1★" in events[0]["reason"]


def test_ratings_untouched_when_rules_are_off(make) -> None:
    mgr, db, s = make(keep_loved=False, one_star_drop=False)
    mgr.ratings = lambda: pytest.fail("Navidrome was asked although no rule is on")
    discovery_songs(mgr, db)


def test_ratings_ignored_when_navidrome_is_down(make) -> None:
    mgr, db, s = make(keep_loved=True, one_star_drop=True)

    def down():
        raise OSError("connection refused")
    mgr.ratings = down
    discovery_songs(mgr, db)
    assert db.playlist("kept") is None


def test_navidrome_settings_exist() -> None:
    d = DEFS_BY_KEY["navidrome.smart_playlists"]
    assert d.type == "multi" and set(d.choices) == set(smart.SMART_PLAYLISTS)
    for key in ("navidrome.heavy_plays", "navidrome.keep_loved", "navidrome.one_star_drop", "navidrome.one_star_block"):
        assert key in DEFS_BY_KEY
