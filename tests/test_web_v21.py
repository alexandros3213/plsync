from __future__ import annotations

import time

from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from plsync.config import Settings
from plsync.resolve.slskd_config import PushResult
from plsync.settings_store import SettingsStore
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.vault import Vault
from plsync.web.app import create_app
from test_library_index import tagged_flac
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

TOKEN = "t" * 20
H = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def ctx(settings: Settings, tmp_path: Path):
    db = StateDB(settings.sync.db_path)
    vault = Vault(db, Fernet.generate_key(), "docker-secret")
    store = SettingsStore(db, settings, vault)
    scraper = FakeScraper()
    mgr = SyncManager(settings, db, scraper, FakeResolver(tmp_path / "staging"))
    pushed: list[tuple[str, str]] = []
    changed: list[int] = []

    def push(u: str, p: str) -> PushResult:
        pushed.append((u, p))
        return PushResult(True, "Connected, LoggedIn", "logged in")

    app = create_app(mgr, TOKEN, store=store, vault=vault, slskd_push=push,
                     on_settings_changed=lambda: changed.append(1))
    with TestClient(app) as c:
        yield c, mgr, db, scraper, pushed, changed, settings
    for _ in range(200):  # let a background sync finish before closing the DB
        if not mgr.busy:
            break
        time.sleep(0.02)
    db.close()


def test_ui_and_static_require_auth(ctx) -> None:
    c, *_ = ctx
    assert c.get("/").status_code == 401
    assert c.get("/static/js/app.js").status_code == 401
    page = c.get("/", headers=H)
    assert page.status_code == 200 and "localStorage" in page.text  # pre-paint theme script
    js = c.get("/static/js/app.js", headers=H)
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert c.get("/static/fonts/silkscreen-latin-400-normal.woff2", headers=H).status_code == 200


@pytest.mark.parametrize("path", ["/static/../app.py", "/static/..%2f..%2fconfig.py", "/static/nope.js"])
def test_static_path_traversal_blocked(ctx, path: str) -> None:
    c, *_ = ctx
    assert c.get(path, headers=H).status_code == 404


def test_settings_get_put_validation(ctx) -> None:
    c, mgr, db, scraper, pushed, changed, _ = ctx
    groups = {g["id"] for g in c.get("/api/settings", headers=H).json()["groups"]}
    assert "library" in groups and "recommendations" in groups
    r = c.put("/api/settings", headers=H, json={"values": {"match.min_bit_depth": 24}})
    assert r.status_code == 200 and r.json()["saved"] == {"match.min_bit_depth": 24} and changed == [1]
    bad = c.put("/api/settings", headers=H, json={"values": {"match.min_bit_depth": 23}})
    assert bad.status_code == 422 and "one of" in bad.json()["detail"]


def test_credentials_are_write_only(ctx) -> None:
    c, mgr, db, scraper, pushed, *_ = ctx
    r = c.put("/api/credentials/soulseek", headers=H, json={"username": "me", "password": "s3cret-pw"})
    assert r.status_code == 200 and r.json()["slskd"]["ok"] is True and pushed == [("me", "s3cret-pw")]
    status = c.get("/api/credentials", headers=H)
    assert status.json()["items"]["soulseek.password"]["set"] is True
    for path in ("/api/credentials", "/api/settings", "/api/status", "/api/stats", "/api/version"):
        assert "s3cret-pw" not in c.get(path, headers=H).text
    assert c.delete("/api/credentials/soulseek", headers=H).json()["removed"] == ["soulseek.username", "soulseek.password"]
    assert c.put("/api/credentials/evil", headers=H, json={"username": "a", "password": "b"}).status_code == 404
    assert c.put("/api/credentials/navidrome", headers=H, json={"username": "", "password": "b"}).status_code == 422


def test_review_logs_library_stats_progress(ctx) -> None:
    c, mgr, db, scraper, pushed, changed, settings = ctx
    tagged_flac(settings.sync.music_dir / "mine" / "Song 1.flac", "Song 1", "Artist 1", 10)
    mgr.add_playlist(PID)
    scraper.set([tr(0), tr(1)])
    report = mgr.sync()

    review = c.get("/api/review", headers=H).json()
    assert [r["spotify_id"] for r in review] == [IDS[1]] and review[0]["lib_fmt"] == "flac"
    assert c.post(f"/api/tracks/{IDS[1]}/owned", headers=H, json={"action": "nope"}).status_code == 422
    assert c.post(f"/api/tracks/{IDS[0]}/owned", headers=H, json={"action": "accept"}).status_code == 404
    assert c.post("/api/review/accept-all", headers=H).json() == {"accepted": 1}

    runs = c.get(f"/api/playlists/{PID}/runs", headers=H).json()
    assert runs[0]["id"] == report.run_id and runs[0]["outcomes"] == {"downloaded": 1, "owned": 1}
    ev = c.get(f"/api/runs/{report.run_id}/events?outcome=owned", headers=H).json()
    assert [e["spotify_id"] for e in ev["events"]] == [IDS[1]]
    assert c.get(f"/api/runs/{report.run_id}/events?outcome=bogus", headers=H).status_code == 422
    assert c.get("/api/runs/99999/events", headers=H).status_code == 404

    lib = c.get("/api/library", headers=H).json()
    # The index is scanned before downloads, so this run's download is
    # indexed on the next scan; only the user's file is in it now.
    assert lib["files"] == 1 and lib["owned_tracks"] == 1
    stats = c.get("/api/stats", headers=H).json()
    assert stats["counts"] == {"done": 1, "owned": 1}
    assert {r["outcome"] for r in stats["per_day"]} == {"downloaded", "owned"}
    assert c.get("/api/sync/progress", headers=H).json()["running"] is False
    pl = c.get("/api/playlists", headers=H).json()[0]
    assert pl["counts"] == {"done": 1, "owned": 1}


def test_version(ctx) -> None:
    c, *_ = ctx
    v = c.get("/api/version", headers=H).json()
    assert v["version"] == __import__("plsync").__version__ and v["schema"] >= 1


def test_sources_unconfigured_return_503(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "s"))
    with TestClient(create_app(mgr, TOKEN)) as c:
        assert c.get("/api/settings", headers=H).status_code == 503
        assert c.get("/api/credentials", headers=H).status_code == 503
    db.close()
