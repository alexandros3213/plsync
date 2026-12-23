"""v4.2 (vision6): the slskd connection form, the lyrics panel's playlists."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from conftest import with_sync
from plsync.config import SlskdConfig
from plsync.credentials import CredentialChecker
from plsync.resolve.slskd_client import SlskdApi
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.vault import Vault
from plsync.web.app import create_app, slskd_url, split_slskd_url
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

TOKEN = "t" * 20
H = {"Authorization": f"Bearer {TOKEN}"}


def test_slskd_url_from_the_form() -> None:
    assert slskd_url("slskd", 5030, False) == "http://slskd:5030"
    assert slskd_url(" http://192.168.1.5:5030/ ", 5031, True) == "https://192.168.1.5:5031"
    assert slskd_url("slskd:5030", 5030, False) == "http://slskd:5030"
    with pytest.raises(ValueError):
        slskd_url("bad host!", 5030, False)
    assert split_slskd_url("http://slskd:5030") == {"host": "slskd", "port": 5030, "https": False}
    assert split_slskd_url("https://music.lan") == {"host": "music.lan", "port": 443, "https": True}


def test_reconfigure_takes_the_web_login() -> None:
    api = SlskdApi(SlskdConfig(base_url="http://slskd:5030", api_key="k"))
    assert api.reconfigure("http://slskd:5030", "k", "admin", "pw")  # only the web login changed
    assert (api.config.web_user, api.config.web_password) == ("admin", "pw")
    assert not api.reconfigure("http://slskd:5030", "k", "admin", "pw")
    assert not api.reconfigure("http://slskd:5030", "k")  # None: web login left as it is
    assert api.config.web_user == "admin"
    api.close()


def slskd_handler(r: httpx.Request) -> httpx.Response:
    if r.url.host == "down":
        raise httpx.ConnectError("refused", request=r)
    if r.url.path.endswith("/session"):
        ok = r.content and b'"pw"' in r.content
        return httpx.Response(200 if ok else 401, json={"token": "x"})
    if r.headers.get("X-API-Key") != "good":
        return httpx.Response(401)
    return httpx.Response(200, json={"version": {"full": "0.25.1"}})


def test_slskd_check_step_by_step(settings, tmp_path: Path) -> None:
    db = StateDB(tmp_path / "c.db")
    store = {"url": "http://slskd:5030", "key": "good", "web": ("admin", "pw")}
    folder = tmp_path / "dl"
    folder.mkdir()
    checker = CredentialChecker(
        db, lambda: settings, lambda s: (store["url"], store["key"]) if s == "slskd" else (None, None),
        client=httpx.Client(transport=httpx.MockTransport(slskd_handler)), staging_dir=lambda: folder,
        slskd_web=lambda: store["web"], slskd_state=lambda: {"isLoggedIn": True})
    r = checker.check("slskd")
    assert r["ok"] and all(w in r["message"] for w in ("API key accepted", "web login works", "downloads folder ok",
                                                       "logged in to Soulseek"))
    store["web"] = ("admin", "wrong")
    assert "web login was refused" in checker.check("slskd")["message"]
    store["web"] = ("", "")
    assert checker.check("slskd")["ok"]  # the web login is optional
    store["key"] = "bad"
    assert "API key is not valid" in checker.check("slskd")["message"]
    store["url"] = "http://down:5030"
    msg = checker.check("slskd")["message"]
    assert "nothing answers" in msg and "5030" in msg and "50300" in msg
    db.close()


def test_slskd_connection_routes(settings, tmp_path: Path) -> None:
    s = with_sync(settings)
    db = StateDB(s.sync.db_path)
    vault = Vault(db, Fernet.generate_key(), "docker-secret")
    applied = []
    try:
        m = SyncManager(s, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
        with TestClient(create_app(m, TOKEN, vault=vault, on_settings_changed=lambda: applied.append(1))) as c:
            got = c.get("/api/slskd/connection", headers=H).json()
            assert got["source"] == "env" and "api_key" not in got
            r = c.put("/api/slskd/connection", headers=H, json={"host": "slskd", "port": 5030, "api_key": "k" * 20,
                                                               "web_user": "admin", "web_password": "pw"})
            assert r.status_code == 200 and r.json()["url"] == "http://slskd:5030" and applied
            assert vault.get("slskd.username") == "http://slskd:5030" and vault.get("slskd.password") == "k" * 20
            assert vault.get("slskd_web.username") == "admin" and vault.get("slskd_web.password") == "pw"
            # empty secrets keep the stored ones; a new port is saved
            c.put("/api/slskd/connection", headers=H, json={"host": "10.0.0.2", "port": 5031, "web_user": "admin"})
            assert vault.get("slskd.username") == "http://10.0.0.2:5031" and vault.get("slskd.password") == "k" * 20
            assert vault.get("slskd_web.password") == "pw"
            assert c.put("/api/slskd/connection", headers=H, json={"host": "x y"}).status_code == 422
            body = c.get("/api/slskd/connection", headers=H).json()
            assert body["source"] == "credentials" and "pw" not in str(body) and "k" * 20 not in str(body)
            assert set(c.delete("/api/slskd/connection", headers=H).json()["removed"]) == {
                "slskd.username", "slskd.password", "slskd_web.username", "slskd_web.password"}
    finally:
        db.close()


# ------------------------------------------------------------------ plugin API: playlists

def test_plugin_api_playlists(settings, tmp_path: Path) -> None:
    import shutil
    from plsync.plugins import PluginHost
    root = Path(__file__).resolve().parents[1]
    s = with_sync(settings)
    db = StateDB(s.sync.db_path)
    try:
        m = SyncManager(s, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
        m.add_playlist(PID)
        m.scraper.set([tr(0), tr(1)])
        m.sync()
        plugins_dir = tmp_path / "plugins"
        shutil.copytree(root / "plugins" / "lyrics", plugins_dir / "lyrics")
        host = PluginHost(db, plugins_dir, tmp_path / "pd", music_dir=lambda: s.sync.music_dir)
        host.start()
        host.set_enabled("lyrics", True)
        api = host.loaded["lyrics"].api
        pls = api.playlists()
        assert [p["id"] for p in pls] == [PID] and set(pls[0]["song_ids"]) == {IDS[0], IDS[1]}
        r = host.call_route("lyrics", "GET", "songs", {}, None)
        assert r["playlists"][0]["id"] == PID
        assert all(PID in song["playlists"] for song in r["songs"])
        host.stop()
    finally:
        db.close()


# ------------------------------------------------------------------ a stuck slskd (Pi, 2026-11-22)

class StuckSlskd:
    """slskd's /server: ``stuck`` stays "Disconnecting" until DELETE; then
    PUT logs in (unless ``never``)."""

    def __init__(self, state: str = "Disconnecting", never: bool = False) -> None:
        self.state, self.never, self.calls = state, never, []

    def __call__(self, r: httpx.Request) -> httpx.Response:
        self.calls.append(f"{r.method} {r.url.path.removeprefix('/api/v0')}")
        if r.url.path.endswith("/session"):
            return httpx.Response(200, json={"token": "t"})
        if r.method == "DELETE":
            self.state = "Disconnected"
        elif r.method == "PUT":
            self.state = "Disconnected" if self.never else "Connected, LoggedIn"
        moving = self.state in ("Disconnecting", "Connecting")
        return httpx.Response(200, json={"state": self.state, "isLoggedIn": self.state.endswith("LoggedIn"),
                                         "isTransitioning": moving})


def client_for(fake: StuckSlskd):
    from plsync.resolve.slskd_config import SlskdConfigClient
    cfg = SlskdConfig(base_url="http://slskd:5030", api_key="k", web_user="u", web_password="p")
    http = httpx.Client(base_url="http://slskd:5030/api/v0", transport=httpx.MockTransport(fake))
    return SlskdConfigClient(cfg, http, sleep=lambda _s: None)


def test_recover_a_slskd_stuck_disconnecting() -> None:
    fake = StuckSlskd("Disconnecting")
    r = client_for(fake).recover(settle_s=3, wait_s=3)
    assert r.ok and r.detail == "recovered"
    assert "DELETE /server" in fake.calls and fake.calls.index("DELETE /server") < fake.calls.index("PUT /server")


def test_recover_a_plain_disconnect_without_delete() -> None:
    fake = StuckSlskd("Disconnected")
    r = client_for(fake).recover(settle_s=3, wait_s=3)
    assert r.ok and r.detail == "reconnected" and "DELETE /server" not in fake.calls


def test_recover_reports_when_slskd_stays_out() -> None:
    fake = StuckSlskd("Disconnected", never=True)
    r = client_for(fake).recover(settle_s=2, wait_s=2)
    assert not r.ok and "Disconnected" in r.detail


def test_slskd_ready_recovers_or_says_to_restart(settings, monkeypatch) -> None:
    from dataclasses import replace
    from plsync import main
    from plsync.resolve.slskd_config import PushResult
    outcome = {"r": PushResult(True, "Connected, LoggedIn", "recovered")}

    class Fake:
        def __init__(self, cfg) -> None: ...
        def server_state(self): return {"isLoggedIn": False, "state": "Disconnecting"}
        def recover(self): return outcome["r"]
        def close(self): ...
    monkeypatch.setattr(main, "SlskdConfigClient", Fake)
    with_web = replace(settings, slskd=replace(settings.slskd, api_key="k" * 20, web_user="u", web_password="p"))
    assert main._slskd_ready(with_web) == (True, "")
    outcome["r"] = PushResult(False, "Disconnecting", "no")
    ok, why = main._slskd_ready(with_web)
    assert not ok and "docker compose restart slskd" in why
