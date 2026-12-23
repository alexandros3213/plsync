"""v3.2 phase 0: search across playlists, keep only the last N weekly copies."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from plsync.config import Settings
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.web.app import create_app
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr
from test_weekly import DW, Clock, files

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


def test_search_every_playlist(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    db.add_playlist(PID, "u")
    db.apply_scrape(PID, [tr(0, title="Μπάρμπα Γιάννης", album="Λαϊκά"), tr(1)], keep_missing=False)
    db.add_local_playlist("mix", "Mix", "discovery")
    db.set_membership("mix", [tr(1)])
    with TestClient(create_app(mgr, TOKEN)) as c:
        assert c.get("/api/tracks/search?q=x").status_code == 401
        hit = c.get("/api/tracks/search?q=μπαρμπα", headers=H).json()  # accents ignored
        assert [t["spotify_id"] for t in hit] == [IDS[0]] and hit[0]["playlists"] == [{"id": PID, "name": PID}]
        both = c.get("/api/tracks/search?q=song 1 artist", headers=H).json()  # every word, any order
        assert [t["spotify_id"] for t in both] == [IDS[1]]
        assert {p["id"] for p in both[0]["playlists"]} == {PID, "mix"}
        assert c.get("/api/tracks/search?q=%20", headers=H).json() == []
    db.close()


def test_keep_only_the_last_n_weekly_copies(settings: Settings, tmp_path: Path) -> None:
    s = replace(settings, sync=replace(settings.sync, weekly_keep=1))
    db = StateDB(s.sync.db_path)
    scraper, clock = FakeScraper(), Clock(date(2026, 11, 18))
    mgr = SyncManager(s, db, scraper, FakeResolver(tmp_path / "staging"), starred=lambda: set(), today=clock)
    mgr.add_playlist(PID, rotation="keep")
    scraper.set([tr(i) for i in range(2)], name=DW)
    mgr.sync()
    clock.day = date(2026, 11, 24)
    scraper.set([tr(i) for i in range(2, 4)], name=DW)
    mgr.sync()  # week of 16 Nov becomes a copy
    assert len(db.weekly_copies(PID)) == 1 and len(files(s)) == 4
    clock.day = date(2026, 12, 1)
    scraper.set([tr(i) for i in range(4, 6)], name=DW)
    mgr.sync()  # week of 23 Nov becomes a copy; the 16 Nov copy goes
    copies = db.weekly_copies(PID)
    assert [c["week_of"] for c in copies] == ["2026-11-23"]
    left = files(s)
    assert "Discover Weekly/2026/Artist 0 - Song 0.flac" not in left  # oldest week deleted
    assert "Discover Weekly/2026/Artist 2 - Song 2.flac" in left and len(left) == 4
    db.close()
