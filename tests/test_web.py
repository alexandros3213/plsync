from __future__ import annotations

import base64
import time

import pytest
from fastapi.testclient import TestClient

from plsync.config import Settings
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.web.app import create_app
from test_sync_manager import PID, FakeResolver, FakeScraper

TOKEN = "t" * 20


@pytest.fixture
def client(settings: Settings, tmp_path):
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    with TestClient(create_app(mgr, TOKEN)) as c:
        yield c
    for _ in range(200):  # let a background sync finish before closing the DB
        if not mgr.busy:
            break
        time.sleep(0.02)
    db.close()


BEARER = {"Authorization": f"Bearer {TOKEN}"}


def test_health_is_public(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic !!!"}])
def test_auth_required(client: TestClient, headers: dict[str, str]) -> None:
    r = client.get("/api/playlists", headers=headers)
    assert r.status_code == 401 and "Basic" in r.headers["www-authenticate"]


def test_basic_auth_password_is_token(client: TestClient) -> None:
    creds = base64.b64encode(f"anyone:{TOKEN}".encode()).decode()
    assert client.get("/", headers={"Authorization": f"Basic {creds}"}).status_code == 200


def test_add_list_remove_playlist(client: TestClient) -> None:
    r = client.post("/api/playlists", json={"url": f"https://open.spotify.com/playlist/{PID}?si=1",
                                            "sync": False}, headers=BEARER)
    assert r.status_code == 201 and r.json() == {"id": PID, "sync": "none"}
    assert [p["id"] for p in client.get("/api/playlists", headers=BEARER).json()] == [PID]
    assert client.delete(f"/api/playlists/{PID}", headers=BEARER).status_code == 200
    assert client.delete(f"/api/playlists/{PID}", headers=BEARER).status_code == 404


def test_add_invalid_playlist(client: TestClient) -> None:
    r = client.post("/api/playlists", json={"url": "https://example.com"}, headers=BEARER)
    assert r.status_code == 422


def test_trigger_sync_and_status(client: TestClient) -> None:
    assert client.post("/sync", headers=BEARER).status_code == 202
    body = client.get("/api/status", headers=BEARER).json()
    assert "counts" in body and "sync_running" in body
    assert client.get("/api/tracks", headers=BEARER).status_code == 200
