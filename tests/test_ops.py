"""v3.2 phase 2 (vision4 technical improvements): stopping a sync cleanly,
nightly backups, the disk floor, notifications."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from conftest import with_sync
from plsync import backup as backups
from plsync.config import MatchConfig, Settings, SlskdConfig
from plsync.credentials import CredentialChecker
from plsync.ingest.spotify import ScrapeError
from plsync.notify import Notifier, NotifyError
from plsync.resolve.scoring import Candidate
from plsync.resolve.slskd_client import CandidateFailed, Resolver
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.vault import Vault
from plsync.web.app import create_app
from test_live_status import Clock, SlowApi
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


# ------------------------------------------------------------------ stopping

class SlowResolver(FakeResolver):
    def __init__(self, staging: Path) -> None:
        super().__init__(staging)
        self.started = threading.Event()

    def resolve(self, track, on_status=None, **opts):
        self.started.set()
        time.sleep(0.15)
        return super().resolve(track, on_status, **opts)


def test_stop_after_the_current_song(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    scraper, resolver = FakeScraper(), SlowResolver(tmp_path / "staging")
    mgr = SyncManager(settings, db, scraper, resolver)
    mgr.add_playlist(PID)
    scraper.set([tr(i) for i in range(6)])
    assert mgr.request_cancel() is False  # nothing running
    result: dict[str, Any] = {}
    t = threading.Thread(target=lambda: result.update(report=mgr.sync()))
    t.start()
    assert resolver.started.wait(5)
    assert mgr.request_cancel() and mgr.progress["stopping"]
    t.join(10)
    report = result["report"]
    assert report.cancelled and 1 <= report.downloaded < 6 and report.failed == 0
    run = db.run(report.run_id)
    assert run["status"] == "cancelled"
    deferred = db.run_events(report.run_id, PID, "deferred")
    assert deferred and all("stopped" in e["reason"] for e in deferred)
    assert all(db.track_row(e["spotify_id"])["attempts"] == 0 for e in deferred)  # no attempt spent
    assert (settings.sync.music_dir / "My Mix.m3u8").is_file()  # playlist file still written
    assert mgr.drain(timeout=1) is True  # idle: nothing to drain
    db.close()


def test_resolver_stops_between_queries_and_on_shutdown() -> None:
    clock = Clock()
    r = Resolver(SlowApi(), SlskdConfig(transfer_poll_interval_s=1), MatchConfig(),  # type: ignore[arg-type]
                 sleep=clock.sleep, clock=clock)
    r.stop_level = lambda: 2
    cand = Candidate("peer", "a\\b.flac", 1000, "flac", None, False, 10, True, 0, 0, 100, 100)
    with pytest.raises(CandidateFailed, match="shutting down"):
        r.wait_for_transfer(cand)


def test_drain_waits_for_the_running_sync(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    scraper, resolver = FakeScraper(), SlowResolver(tmp_path / "staging")
    mgr = SyncManager(settings, db, scraper, resolver)
    mgr.add_playlist(PID)
    scraper.set([tr(i) for i in range(8)])
    t = threading.Thread(target=mgr.sync)
    t.start()
    assert resolver.started.wait(5)
    assert mgr.drain(timeout=10) is True and not mgr.busy
    t.join(5)
    db.close()


# ------------------------------------------------------------------ disk floor

def test_downloads_pause_below_the_disk_floor(settings: Settings, tmp_path: Path, monkeypatch) -> None:
    db = StateDB(settings.sync.db_path)
    scraper, resolver = FakeScraper(), FakeResolver(tmp_path / "staging")
    alerts: list[tuple[str, str, str]] = []
    mgr = SyncManager(with_sync(settings, min_free_gb=5.0), db, scraper, resolver,
                      notify=lambda *a: alerts.append(a))
    mgr.add_playlist(PID)
    scraper.set([tr(0), tr(1)])
    monkeypatch.setattr(SyncManager, "_free_gb", staticmethod(lambda path: (1.2, 100.0)))
    report = mgr.sync()
    assert report.downloaded == 0 and resolver.calls == [] and "1.2 GB" in report.disk_low
    assert db.track_row(IDS[0])["status"] == "pending" and [a[0] for a in alerts] == ["disk_low"]
    assert mgr.disk_status()["low"] == ["music", "staging"]
    monkeypatch.setattr(SyncManager, "_free_gb", staticmethod(lambda path: (50.0, 100.0)))
    assert mgr.sync().downloaded == 2
    db.close()


def test_a_playlist_failing_twice_sends_one_alert(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    scraper = FakeScraper()
    alerts: list[tuple[str, str, str]] = []
    mgr = SyncManager(settings, db, scraper, FakeResolver(tmp_path / "staging"), notify=lambda *a: alerts.append(a))
    mgr.add_playlist(PID)
    scraper.result = ScrapeError("page changed")
    mgr.sync()
    assert alerts == []  # once can be a hiccup
    mgr.sync()
    assert [a[0] for a in alerts] == ["scrape_broken"]
    db.close()


# ------------------------------------------------------------------ notifications

class Capture:
    def __init__(self, status: int = 200, body: Any = None) -> None:
        self.requests: list[httpx.Request] = []
        self.status, self.body = status, body

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if "telegram" in str(request.url):
            return httpx.Response(self.status, json=self.body or {"ok": self.status == 200})
        return httpx.Response(self.status if self.status != 200 else 204)


@pytest.fixture
def note(settings: Settings):
    db = StateDB(settings.sync.db_path)
    vault = Vault(db, Fernet.generate_key(), "docker-secret")
    cap = Capture()
    clock = {"now": datetime(2026, 11, 21, 12, tzinfo=UTC)}
    switches = {"disk_low": True, "weekly_review": False}
    n = Notifier(vault, db, enabled=lambda e: switches.get(e, True),
                 client=httpx.Client(transport=httpx.MockTransport(cap)), clock=lambda: clock["now"])
    yield n, cap, clock, switches, db
    db.close()


def test_channel_validation(note) -> None:
    n, *_ = note
    for ch, values in (("ntfy", {"url": "ftp://x/t"}), ("ntfy", {"url": "https://ntfy.sh/"}),
                       ("discord", {"url": "https://evil.example/api/webhooks/1"}),
                       ("telegram", {"token": "nope", "chat": "1234"}), ("telegram", {"token": "123456:" + "a" * 30, "chat": "x"}),
                       ("sms", {})):
        with pytest.raises(NotifyError):
            n.save(ch, values)
    assert n.configured() == []


def test_each_channel_is_sent_and_secrets_stay_hidden(note) -> None:
    n, cap, *_ = note
    n.save("ntfy", {"url": "https://ntfy.sh/plsync-test-topic", "token": "tk_secret"})
    n.save("discord", {"url": "https://discord.com/api/webhooks/1/abc"})
    n.save("telegram", {"token": "123456:" + "A" * 30, "chat": "-100123"})
    out = n.send("Hello", "Ελληνικά and ✓")
    assert {k: v["ok"] for k, v in out.items()} == {"ntfy": True, "discord": True, "telegram": True}
    ntfy = next(r for r in cap.requests if r.url.host == "ntfy.sh")
    assert str(ntfy.url) == "https://ntfy.sh/" and json.loads(ntfy.content)["topic"] == "plsync-test-topic"
    assert ntfy.headers["authorization"] == "Bearer tk_secret" and json.loads(ntfy.content)["message"] == "Ελληνικά and ✓"
    channels = n.channels()
    assert channels["ntfy"]["set"] and "tk_secret" not in json.dumps(channels)


def test_failure_never_echoes_the_token(settings: Settings) -> None:
    db = StateDB(settings.sync.db_path)
    vault = Vault(db, Fernet.generate_key(), "docker-secret")

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot connect to {request.url}")
    n = Notifier(vault, db, client=httpx.Client(transport=httpx.MockTransport(boom)))
    n.save("telegram", {"token": "123456:" + "S" * 30, "chat": "123456"})
    out = n.send("x", "y")
    assert out["telegram"] == {"ok": False, "detail": "could not reach telegram"}
    db.close()


def test_events_respect_switches_and_dedupe(note) -> None:
    n, cap, clock, switches, db = note
    assert n.event("disk_low", "t", "m") is False  # no channel yet
    n.save("discord", {"url": "https://discord.com/api/webhooks/1/abc"})
    assert n.event("disk_low", "t", "m") is True
    assert n.event("disk_low", "t", "m") is False  # within 12 h
    assert n.event("weekly_review", "t", "m", dedupe=False) is False  # switched off
    clock["now"] += timedelta(hours=13)
    assert n.event("disk_low", "t", "m") is True
    assert len(cap.requests) == 2


def test_a_broken_login_is_reported_once(settings: Settings) -> None:
    db = StateDB(settings.sync.db_path)
    seen: list[tuple[str, str]] = []
    chk = CredentialChecker(db, lambda: settings, lambda s: (None, None), on_broken=lambda *a: seen.append(a))
    chk.record("navidrome", False, "never worked")
    chk.record("navidrome", True, "ok")
    chk.record("navidrome", False, "wrong password")
    chk.record("navidrome", False, "still wrong")
    assert seen == [("navidrome", "wrong password")]
    db.close()


# ------------------------------------------------------------------ backups + routes

def test_backups_are_consistent_and_pruned(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    db.add_playlist(PID, "u")
    folder = tmp_path / "bk"
    for h in range(4):
        backups.make_backup(db, folder, 2, now=datetime(2026, 11, 20, h, tzinfo=UTC))
    items = backups.list_backups(folder)
    assert [i["name"] for i in items] == ["state-20261120-030000.db", "state-20261120-020000.db"]
    copy = sqlite3.connect(folder / items[0]["name"])
    assert copy.execute("SELECT id FROM playlists").fetchall() == [(PID,)]
    copy.close()
    assert not list(folder.glob("*.part"))
    db.close()


def test_ops_routes(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    vault = Vault(db, Fernet.generate_key(), "docker-secret")
    cap = Capture()
    n = Notifier(vault, db, client=httpx.Client(transport=httpx.MockTransport(cap)))
    with TestClient(create_app(mgr, TOKEN, notifier=n)) as c:
        assert c.post("/sync/cancel", headers=H).json()["stopping"] is False
        st = c.get("/api/status", headers=H).json()
        assert "disk" in st and st["key_backup_confirmed"] is False
        assert c.get("/api/backups", headers=H).json()["items"] == []
        made = c.post("/api/backups", headers=H).json()["name"]
        assert c.get(f"/api/backups/{made}", headers=H).content[:15] == b"SQLite format 3"
        assert c.get("/api/backups/..%2Fstate.db", headers=H).status_code == 404
        assert c.post("/api/backups/key-confirmed", headers=H).json()["confirmed"]
        assert c.get("/api/status", headers=H).json()["key_backup_confirmed"] is True
        assert c.post("/api/notify/test", headers=H).status_code == 422  # no channel
        bad = c.put("/api/notify/discord", headers=H, json={"url": "http://x"})
        assert bad.status_code == 422
        assert c.put("/api/notify/discord", headers=H, json={"url": "https://discord.com/api/webhooks/1/a"}).status_code == 200
        assert c.get("/api/notify", headers=H).json()["channels"]["discord"]["set"] is True
        assert c.post("/api/notify/test", headers=H).json()["results"]["discord"]["ok"] is True
        assert c.delete("/api/notify/discord", headers=H).status_code == 200
    db.close()
