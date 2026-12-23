"""Live progress for the UI: steps, plain-English messages, activity log."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from plsync.config import Settings
from plsync.models import ScrapeResult
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.web.app import create_app
from test_sync_manager import PID, FakeResolver, FakeScraper, tr

TOKEN = "t" * 32
BEARER = {"Authorization": f"Bearer {TOKEN}"}


class TalkingScraper(FakeScraper):
    """Accepts on_progress like the real scraper."""

    def scrape(self, playlist: str, on_progress=None) -> ScrapeResult:
        if on_progress:
            on_progress("Reading the track list")
            on_progress("Got 2 track(s) from the embed")
        return super().scrape(playlist)


def test_progress_has_steps_messages_and_summary(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    scraper = TalkingScraper()
    mgr = SyncManager(settings, db, scraper, FakeResolver(tmp_path / "staging"))
    mgr.add_playlist(PID)
    scraper.set([tr(0), tr(1)])
    seen: list[str] = []
    real = mgr._say

    def spy(msg: str, *, step: bool = True) -> None:
        seen.append(msg)
        real(msg, step=step)
    mgr._say = spy  # type: ignore[method-assign]
    mgr.sync()
    p = mgr.progress
    assert p["running"] is False and p["finished_at"]
    states = {s["id"]: s["state"] for s in p["steps"]}
    assert states["scraping"] == "done" and states["downloading"] == "done"
    assert states["connecting"] == "skipped"  # no slskd check configured here
    assert {s["id"]: s["done"] for s in p["steps"]}["downloading"] == 2
    joined = "\n".join(seen)
    assert "Reading playlist" in joined and "Got 2 track(s) from the embed" in joined
    assert "“My Mix”: 2 tracks (new playlist)" in joined
    assert "✓ Artist 0 – Song 0" in joined
    assert p["summary"].startswith("2 downloaded") and p["activity"][-1]["msg"].startswith("Finished")
    db.close()


def test_plain_scraper_without_progress_callback_still_works(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    scraper = FakeScraper()
    mgr = SyncManager(settings, db, scraper, FakeResolver(tmp_path / "staging"))
    mgr.add_playlist(PID)
    scraper.set([tr(0)])
    assert mgr.sync().downloaded == 1
    db.close()


def test_adding_a_playlist_reads_it_right_away(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    scraper = TalkingScraper()
    scraper.set([tr(0)])
    mgr = SyncManager(settings, db, scraper, FakeResolver(tmp_path / "staging"))
    with TestClient(create_app(mgr, TOKEN)) as c:
        r = c.post("/api/playlists", json={"url": f"https://open.spotify.com/playlist/{PID}"},
                   headers=BEARER)
        assert r.status_code == 201 and r.json()["sync"] == "started"
        for _ in range(100):
            p = c.get("/api/sync/progress", headers=BEARER).json()
            if p.get("finished_at") and not p["running"]:
                break
            time.sleep(0.05)
        assert p["summary"].startswith("1 downloaded")
        assert any("My Mix" in a["msg"] for a in p["activity"])
    db.close()
