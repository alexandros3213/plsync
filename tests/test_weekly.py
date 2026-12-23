"""Phase D (vision3 items 6, 6b): Discover Weekly and other rotating playlists
(keep weekly copies / replace last week), their folder layout, the
per-playlist "use for Discover" switch and its migration."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from plsync.config import Settings
from plsync.sync.db import SCHEMA_VERSION, StateDB
from plsync.sync.manager import SyncManager
from plsync.sync.weekly import copy_base, copy_id, copy_label, copy_name, is_new_week, is_starred, song_key, week_monday
from plsync.tagging.normalize import library_relpath
from plsync.web.app import create_app
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}
DW = "Discover Weekly"


# ------------------------------------------------------------------ pure helpers

def test_week_names() -> None:
    assert week_monday(date(2026, 11, 20)) == date(2026, 11, 16)
    assert week_monday(date(2026, 11, 23)) == date(2026, 11, 23)
    assert copy_name(DW, date(2026, 11, 2)) == "Discover Weekly (week of Nov 2, 2026)"
    assert copy_name(DW, date(2026, 11, 30)) == "Discover Weekly (week of Nov 30, 2026)"
    assert copy_name(DW, date(2026, 12, 7)) == "Discover Weekly (week of Dec 7, 2026)"
    assert copy_base("Discover Weekly (week of Nov 16, 2026)") == DW and copy_base("Mix") == "Mix"
    # copies made before v4.1 keep working
    assert copy_base("Discover Weekly November A 2026") == DW
    assert copy_base("My Mix 2026") == "My Mix 2026"
    assert copy_label("Discover Weekly (week of Nov 16, 2026)") == "week of Nov 16, 2026"
    assert copy_label("Discover Weekly November C 2026") == "November C 2026"
    assert copy_id(PID, date(2026, 11, 16)) == f"{PID}-2026-11-16"


def test_new_week_detection() -> None:
    assert not is_new_week([], ["a"])
    assert not is_new_week(list("abcd"), list("abce"))  # one song swapped mid-week
    assert is_new_week(list("abcd"), list("abxy"))
    assert is_new_week(list("abcd"), list("wxyz"))


def test_star_matching_ignores_case_and_accents() -> None:
    stars = {song_key("Beyoncé", "Halo")}
    assert is_starred(("Jay-Z", "Beyonce"), "HALO", stars)
    assert not is_starred(("Beyoncé",), "Crazy in Love", stars)


def test_weekly_layout() -> None:
    rel = library_relpath(tr(0), "flac", "weekly", f"{DW}/2026")
    assert str(rel) == "Discover Weekly/2026/Artist 0 - Song 0.flac"
    assert str(library_relpath(tr(0), "flac", "weekly", "AC/DC Mix/2026")) == "AC_DC Mix/2026/Artist 0 - Song 0.flac"


# ------------------------------------------------------------------ syncing a rotating playlist

class Clock:
    def __init__(self, day: date) -> None:
        self.day = day

    def __call__(self) -> date:
        return self.day


def weekly_env(settings: Settings, tmp_path: Path, rotation: str, starred=None):
    db = StateDB(settings.sync.db_path)
    scraper, clock = FakeScraper(), Clock(date(2026, 11, 18))
    mgr = SyncManager(settings, db, scraper, FakeResolver(tmp_path / "staging"), starred=starred, today=clock)
    mgr.add_playlist(PID, rotation=rotation)
    scraper.set([tr(i) for i in range(4)], name=DW)
    mgr.sync()
    return mgr, db, scraper, clock


def files(settings: Settings) -> set[str]:
    root = settings.sync.music_dir
    return {p.relative_to(root).as_posix() for p in root.rglob("*.flac")}


def test_keep_mode_makes_a_weekly_copy(settings: Settings, tmp_path: Path) -> None:
    mgr, db, scraper, clock = weekly_env(settings, tmp_path, "keep")
    assert files(settings) == {f"Discover Weekly/2026/Artist {i} - Song {i}.flac" for i in range(4)}
    assert db.playlist(PID)["week_of"] == "2026-11-16"

    clock.day = date(2026, 11, 24)  # Monday: a completely new list
    scraper.set([tr(i) for i in range(4, 8)], name=DW)
    report = mgr.sync()
    assert report.playlists[PID] == "ok"  # no removal stop for a weekly playlist
    copy = db.playlist(f"{PID}-2026-11-16")
    assert copy["name"] == "Discover Weekly (week of Nov 16, 2026)" and copy["kind"] == "weekly"
    assert copy["parent_id"] == PID and db.membership(copy["id"]) == IDS[:4]
    assert db.playlist(PID)["week_of"] == "2026-11-23" and db.membership(PID) == IDS[4:8]
    assert len(files(settings)) == 8  # last week's files stay
    m3u = (settings.sync.music_dir / "Discover Weekly (week of Nov 16, 2026).m3u8").read_text(encoding="utf-8")
    assert "Discover Weekly/2026/Artist 0 - Song 0.flac" in m3u
    reasons = {e["spotify_id"]: e["reason"] for e in db.run_events(report.run_id, PID, "removed")}
    assert "kept in “Discover Weekly (week of Nov 16, 2026)”" in reasons[IDS[0]]

    mgr.sync()  # a quiet re-sync changes nothing
    assert [p["id"] for p in db.weekly_copies(PID)] == [copy["id"]]


def test_replace_mode_deletes_last_week_except_starred_and_shared(settings: Settings, tmp_path: Path) -> None:
    mgr, db, scraper, clock = weekly_env(settings, tmp_path, "replace", starred=lambda: {song_key("Artist 2", "Song 2")})
    db.add_local_playlist("mine", "Mine", "discovery")
    db.set_membership("mine", [tr(1)])  # also in another playlist
    clock.day = date(2026, 11, 24)
    scraper.set([tr(i) for i in range(4, 8)], name=DW)
    report = mgr.sync()
    left = files(settings)
    assert "Discover Weekly/2026/Artist 0 - Song 0.flac" not in left
    assert "Discover Weekly/2026/Artist 3 - Song 3.flac" not in left
    assert "Discovery/Mine/Artist 1 - Song 1.flac" in left  # still in "Mine": kept, moved to its folder
    assert "Discover Weekly/2026/Artist 2 - Song 2.flac" in left  # starred
    assert db.weekly_copies(PID) == []
    reasons = {e["spotify_id"]: e["reason"] for e in db.run_events(report.run_id, PID, "removed")}
    assert reasons[IDS[0]] == "last week's song; file deleted"
    assert "starred" in reasons[IDS[2]] and "another playlist" in reasons[IDS[1]]
    assert db.track_row(IDS[0])["status"] == "removed" and db.track_row(IDS[0])["file_path"] is None


def test_replace_mode_deletes_nothing_when_stars_cannot_be_read(settings: Settings, tmp_path: Path) -> None:
    def broken() -> set[str]:
        raise RuntimeError("Navidrome is down")
    mgr, db, scraper, clock = weekly_env(settings, tmp_path, "replace", starred=broken)
    clock.day = date(2026, 11, 24)
    scraper.set([tr(i) for i in range(4, 8)], name=DW)
    report = mgr.sync()
    assert len(files(settings)) == 8
    reasons = {e["reason"] for e in db.run_events(report.run_id, PID, "removed")}
    assert reasons == {"last week's song; file kept: Navidrome's stars could not be read"}


def test_rotating_playlist_still_refuses_an_incomplete_list(settings: Settings, tmp_path: Path) -> None:
    mgr, db, scraper, clock = weekly_env(settings, tmp_path, "replace", starred=lambda: set())
    clock.day = date(2026, 11, 24)
    scraper.set([tr(i) for i in range(4, 6)], name=DW, complete=False)
    assert mgr.sync().playlists[PID] == "incomplete"
    assert db.membership(PID) == IDS[:4] and len(files(settings)) == 4


def test_normal_playlist_keeps_the_removal_stop(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    scraper = FakeScraper()
    mgr = SyncManager(settings, db, scraper, FakeResolver(tmp_path / "staging"))
    mgr.add_playlist(PID)
    scraper.set([tr(i) for i in range(4)])
    mgr.sync()
    scraper.set([tr(i) for i in range(4, 8)])
    assert mgr.sync().playlists[PID] == "aborted_threshold"


# ------------------------------------------------------------------ Discover switch, migration, API

def test_discover_switch_migration(settings: Settings) -> None:
    db = StateDB(settings.sync.db_path)
    db.add_playlist("old1", "u")
    db.close()
    with sqlite3.connect(settings.sync.db_path) as raw:  # back to a schema 5 database
        raw.execute("ALTER TABLE playlists DROP COLUMN discover_use")
        raw.execute("PRAGMA user_version = 5")
    db = StateDB(settings.sync.db_path)
    assert db.schema_version == SCHEMA_VERSION and db.playlist("old1")["discover_use"] == 1  # existing: on
    db.add_playlist("new1", "u")
    assert db.playlist("new1")["discover_use"] == 0  # new: off
    db.close()


def test_discover_seeds_only_from_switched_on_playlists(settings: Settings) -> None:
    from plsync.discovery.engine import Discovery

    db = StateDB(settings.sync.db_path)
    for pid, i in (("on", 0), ("off", 1)):
        db.add_playlist(pid, "u")
        db.apply_scrape(pid, [tr(i)], keep_missing=False)
    db.set_discover_use("on", True)
    d = Discovery(db, lambda: settings)
    assert [s.name for s in d._playlist_seeds()] == ["Artist 0"]
    assert d.status()["playlists_used"] == 1 and d.status()["playlists_total"] == 2
    db.close()


def test_rotation_and_discover_routes(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    with TestClient(create_app(mgr, TOKEN)) as c:
        r = c.post("/api/playlists", headers=H, json={"url": PID, "sync": False, "rotation": "keep",
                                                      "discover_use": False})
        assert r.status_code == 201
        row = next(p for p in c.get("/api/playlists", headers=H).json() if p["id"] == PID)
        assert row["rotation"] == "keep" and row["discover_use"] == 0
        assert c.post(f"/api/playlists/{PID}/rotation", headers=H, json={"rotation": "replace"}).json()["rotation"] == "replace"
        assert c.post(f"/api/playlists/{PID}/rotation", headers=H, json={"rotation": "weekly"}).status_code == 422
        assert c.post(f"/api/playlists/{PID}/rotation", headers=H, json={"rotation": None}).status_code == 200
        assert c.post(f"/api/playlists/{PID}/discover", headers=H, json={"use": True}).json()["discover_use"] is True
        assert db.playlist(PID)["discover_use"] == 1 and db.playlist(PID)["rotation"] is None
        assert c.post("/api/playlists/nope/discover", headers=H, json={"use": True}).status_code == 404
        assert c.post("/api/playlists", headers=H, json={"url": PID, "sync": False,
                                                         "rotation": "bad"}).status_code == 422
    db.close()
