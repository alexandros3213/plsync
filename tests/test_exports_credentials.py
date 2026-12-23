"""Phase C (vision3 items 3, 9): run / playlist / worker-log exports and the
credential checks (on save, on use, and the Test button)."""

from __future__ import annotations

import csv
import io
import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from plsync.common import logging_setup
from plsync.config import Settings
from plsync.credentials import CredentialChecker
from plsync.resolve.slskd_config import PushResult
from plsync.settings_store import SettingsStore
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.vault import Vault
from plsync.web import exports
from plsync.web.app import create_app
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


# ------------------------------------------------------------------ exports

def synced(settings: Settings, tmp_path: Path) -> tuple[StateDB, SyncManager]:
    db = StateDB(settings.sync.db_path)
    scraper, resolver = FakeScraper(), FakeResolver(tmp_path / "staging")
    resolver.fail.add(IDS[1])
    mgr = SyncManager(settings, db, scraper, resolver)
    mgr.add_playlist(PID)
    scraper.set([tr(0), tr(1)])
    mgr.sync()
    return db, mgr


def test_run_export_in_every_format(settings: Settings, tmp_path: Path) -> None:
    db, mgr = synced(settings, tmp_path)
    run_id = db.recent_runs(1)[0]["id"]
    with TestClient(create_app(mgr, TOKEN)) as c:
        assert c.get(f"/api/runs/{run_id}/export").status_code == 401
        txt = c.get(f"/api/runs/{run_id}/export?format=txt", headers=H)
        assert txt.status_code == 200 and txt.headers["content-type"].startswith("text/plain")
        assert f'filename="plsync-run-{run_id}.txt"' in txt.headers["content-disposition"]
        assert "Song 0" in txt.text and "downloaded" in txt.text and "Song 1" in txt.text

        md = c.get(f"/api/runs/{run_id}/export?format=md", headers=H).text
        assert md.startswith(f"# plsync run #{run_id}") and "| # | Playlist | Song | Outcome | Reason |" in md

        rows = list(csv.DictReader(io.StringIO(c.get(f"/api/runs/{run_id}/export?format=csv", headers=H).text)))
        assert {r["title"]: r["outcome"] for r in rows}["Song 0"] == "downloaded"
        assert {r["title"] for r in rows} == {"Song 0", "Song 1"} and rows[0]["run"] == str(run_id)

        data = c.get(f"/api/runs/{run_id}/export?format=json", headers=H).json()
        assert data["runs"][0]["id"] == run_id and len(data["runs"][0]["events"]) == 2

        assert c.get(f"/api/runs/{run_id}/export?format=pdf", headers=H).status_code == 422
        assert c.get("/api/runs/9999/export", headers=H).status_code == 404
    db.close()


def test_playlist_history_export(settings: Settings, tmp_path: Path) -> None:
    db, mgr = synced(settings, tmp_path)
    mgr.sync()  # a second run: the failed song is tried again
    with TestClient(create_app(mgr, TOKEN)) as c:
        data = c.get(f"/api/playlists/{PID}/runs/export?format=json", headers=H).json()
        assert len(data["runs"]) == 2 and all(e["playlist_id"] == PID for r in data["runs"] for e in r["events"])
        txt = c.get(f"/api/playlists/{PID}/runs/export", headers=H)
        assert f'plsync-history-{PID}.txt' in txt.headers["content-disposition"]
        assert c.get("/api/playlists/nope/runs/export", headers=H).status_code == 404
    db.close()


def test_markdown_escapes_table_pipes() -> None:
    run = {"id": 1, "started_at": "s", "finished_at": "f", "trigger": "manual", "status": "ok",
           "events": [{"playlist_id": "p", "position": 0, "artist": "A|B", "title": "T", "outcome": "failed",
                       "reason": "x | y"}]}
    md = exports.render([run], {"p": "My | List"}, "md", "t")
    row = md.splitlines()[-1]
    assert row.count(" | ") == 4 and "A\\|B" in row


def test_worker_log_file_rotates_tails_and_exports(settings: Settings, tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "worker.log"
    logging_setup.configure_logging("INFO", stream=io.StringIO(), log_file=log_file)
    try:
        lg = logging.getLogger("plsync.test")
        lg.info("first line")
        try:
            raise ValueError("boom")
        except ValueError:
            lg.exception("it broke")
        lg.warning("last line")
        for h in logging.getLogger().handlers:
            h.flush()
        lines = logging_setup.tail(log_file, 100)
        entries = logging_setup.parse(lines)
        assert [e["level"] for e in entries] == ["INFO", "ERROR", "WARNING"]
        assert "Traceback" in entries[1]["message"] and "ValueError: boom" in entries[1]["message"]
        assert logging_setup.tail(log_file, 1) == [lines[-1]]

        db = StateDB(settings.sync.db_path)
        mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
        with TestClient(create_app(mgr, TOKEN, log_file=log_file)) as c:
            txt = c.get("/api/logs/worker?lines=2", headers=H)
            assert txt.status_code == 200 and txt.text.strip().endswith("last line")
            rows = list(csv.DictReader(io.StringIO(c.get("/api/logs/worker?format=csv", headers=H).text)))
            assert rows[-1]["level"] == "WARNING" and rows[-1]["logger"] == "plsync.test"
            assert "```text" in c.get("/api/logs/worker?format=md", headers=H).text
            assert json.loads(c.get("/api/logs/worker?format=json", headers=H).text)["entries"][0]["message"] == "first line"
        with TestClient(create_app(mgr, TOKEN)) as c:
            assert c.get("/api/logs/worker", headers=H).status_code == 503
        db.close()
    finally:
        logging_setup.configure_logging("INFO")


def test_tail_reads_into_rotated_backups(tmp_path: Path) -> None:
    f = tmp_path / "worker.log"
    f.with_name("worker.log.1").write_text("old 1\nold 2\n", encoding="utf-8")
    f.write_text("new 1\n", encoding="utf-8")
    assert logging_setup.tail(f, 2) == ["old 2", "new 1"]
    assert logging_setup.tail(f, 10) == ["old 1", "old 2", "new 1"]


# ------------------------------------------------------------------ credential checks

def mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def services(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if "/rest/ping" in url:
        if request.url.params["u"] == "admin":
            return httpx.Response(200, json={"subsonic-response": {"status": "ok", "serverVersion": "0.53"}})
        return httpx.Response(200, json={"subsonic-response": {"status": "failed",
                                                               "error": {"code": 40, "message": "Wrong username"}}})
    if "validate-token" in url:
        ok = request.headers.get("authorization") == "Token good-token"
        return httpx.Response(200, json={"valid": ok, "user_name": "lbuser" if ok else None})
    if "audioscrobbler" in url:
        if request.url.params["api_key"] != "good-key":
            return httpx.Response(403, json={"error": 10, "message": "Invalid API key"})
        if request.url.params["user"] != "fmuser":
            return httpx.Response(404, json={"error": 6, "message": "User not found"})
        return httpx.Response(200, json={"user": {"name": "fmuser"}})
    return httpx.Response(500)


@pytest.fixture
def checker_ctx(settings: Settings):
    db = StateDB(settings.sync.db_path)
    logins: dict[str, tuple[str | None, str | None]] = {}
    slskd: dict[str, Any] = {"isLoggedIn": True, "state": "Connected, LoggedIn"}
    chk = CredentialChecker(db, lambda: settings, lambda s: logins.get(s, (None, None)),
                            slskd_state=lambda: slskd, client=mock_client(services))
    yield chk, logins, slskd, db
    db.close()


def test_each_service_check(checker_ctx) -> None:
    chk, logins, slskd, db = checker_ctx
    assert chk.check("listenbrainz") == {"service": "listenbrainz", "ok": False, "message": "not set"}
    logins.update(navidrome=("admin", "pw"), listenbrainz=("lbuser", "good-token"), lastfm=("fmuser", "good-key"))
    assert all(chk.check(s)["ok"] for s in ("soulseek", "navidrome", "listenbrainz", "lastfm"))
    logins.update(navidrome=("bob", "pw"), listenbrainz=("lbuser", "bad"), lastfm=("ghost", "good-key"))
    assert "wrong" in chk.check("navidrome")["message"]
    assert not chk.check("listenbrainz")["ok"]
    assert "no user called ghost" in chk.check("lastfm")["message"]
    logins["lastfm"] = ("fmuser", "bad-key")
    assert "API key is not valid" in chk.check("lastfm")["message"]
    slskd.update(isLoggedIn=False, state="Disconnected")
    assert "not logged in" in chk.check("soulseek")["message"]
    status = chk.status()
    assert status["soulseek"]["ok"] is False and status["soulseek"]["last_ok_at"]  # it worked once before
    with pytest.raises(ValueError):
        chk.check("spotify")


def test_unreachable_service_is_reported(settings: Settings) -> None:
    db = StateDB(settings.sync.db_path)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")
    chk = CredentialChecker(db, lambda: settings, lambda s: ("u", "p"), client=mock_client(down))
    r = chk.check("navidrome")
    assert r["ok"] is False and "could not reach" in r["message"]
    db.close()


def test_credentials_api_tests_on_save_and_on_demand(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    vault = Vault(db, Fernet.generate_key(), "docker-secret")
    store = SettingsStore(db, settings, vault)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))

    def stored(s: str) -> tuple[str | None, str | None]:
        return vault.get(f"{s}.username"), vault.get(f"{s}.password")
    chk = CredentialChecker(db, store.effective, stored, slskd_state=lambda: {"isLoggedIn": True},
                            client=mock_client(services))
    app = create_app(mgr, TOKEN, store=store, vault=vault, checker=chk,
                     slskd_push=lambda u, p: PushResult(False, "Disconnected", "login rejected"))
    with TestClient(app) as c:
        r = c.put("/api/credentials/lastfm", headers=H, json={"username": "fmuser", "password": "good-key"}).json()
        assert r["check"]["ok"] is True
        r = c.put("/api/credentials/soulseek", headers=H, json={"username": "me", "password": "pw"}).json()
        assert r["check"] == {"service": "soulseek", "ok": False, "message": "slskd could not log in: login rejected"}
        checks = c.get("/api/credentials", headers=H).json()["checks"]
        assert checks["lastfm"]["ok"] and not checks["soulseek"]["ok"]
        assert "good-key" not in json.dumps(checks)  # secrets never come back
        assert c.post("/api/credentials/soulseek/test", headers=H).json()["ok"] is True
        assert c.post("/api/credentials/nope/test", headers=H).status_code == 404
        c.delete("/api/credentials/lastfm", headers=H)
        assert "lastfm" not in c.get("/api/credentials", headers=H).json()["checks"]
    db.close()


def test_discover_records_each_use_of_a_login(settings: Settings) -> None:
    from dataclasses import replace

    from plsync.discovery.engine import Clients, Discovery
    from plsync.discovery.sources import SourceError

    class Lb:
        has_token = True

        def user_top_artists(self, user: str) -> list[Any]:
            raise SourceError("needs a login token")

    class Fm:
        def user_top_artists(self, user: str) -> list[Any]:
            return []

    seen: list[tuple[str, bool, str]] = []
    s = replace(settings, recommendations=replace(settings.recommendations, signals=["listenbrainz", "lastfm"]))
    db = StateDB(settings.sync.db_path)
    d = Discovery(db, lambda: s, accounts=lambda: {"listenbrainz": ("u", "t"), "lastfm": ("u", "k")},
                  on_credential=lambda *a: seen.append(a))
    d._listening(s, Clients(listenbrainz=Lb(), lastfm=Fm()), [])  # type: ignore[arg-type]
    assert [(svc, ok) for svc, ok, _ in seen] == [("listenbrainz", False), ("lastfm", True)]
    db.close()
