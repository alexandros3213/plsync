"""Pushing the Soulseek login into slskd (mocked slskd, behaviour as probed on 0.25.1)."""

from __future__ import annotations

import json

import httpx
import pytest
import yaml

from plsync.config import SlskdConfig
from plsync.resolve.slskd_config import SlskdConfigClient, SlskdConfigError, set_soulseek_login

CFG = SlskdConfig(base_url="http://slskd", api_key="k" * 20, web_user="admin", web_password="pw")
YAML = "remote_configuration: true\nweb:\n  authentication:\n    username: admin\nsoulseek:\n  listen_port: 50300\n"


def test_set_soulseek_login_keeps_other_keys() -> None:
    out = yaml.safe_load(set_soulseek_login(YAML, "me", "p@ss: 'quoted\""))
    assert out["soulseek"] == {"listen_port": 50300, "username": "me", "password": "p@ss: 'quoted\""}
    assert out["web"]["authentication"]["username"] == "admin"
    assert yaml.safe_load(set_soulseek_login("", "a", "b")) == {"soulseek": {"username": "a", "password": "b"}}
    with pytest.raises(SlskdConfigError):
        set_soulseek_login("- a list", "a", "b")


class FakeSlskd:
    def __init__(self, *, remote: bool = True, login_ok: bool = True, logs_in: bool = True,
                 was_connected: bool = False) -> None:
        # slskd 0.25.1 reconnects after a save only if it was connected before;
        # otherwise it waits for PUT /server.
        self.remote, self.login_ok, self.logs_in = remote, login_ok, logs_in
        self.was_connected = was_connected
        self.connect_requested = False
        self.yaml = YAML
        self.saved: list[str] = []
        self.calls: list[str] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path.removeprefix("/api/v0")
        self.calls.append(f"{req.method} {path}")
        jwt = req.headers.get("authorization") == "Bearer T"
        if path == "/session" and req.method == "POST":
            body = json.loads(req.content)
            ok = self.login_ok and body == {"username": "admin", "password": "pw"}
            return httpx.Response(200, json={"token": "T"}) if ok else httpx.Response(401)
        if path.startswith("/options/yaml"):
            if not self.remote:
                return httpx.Response(404)
            if not jwt:
                return httpx.Response(401)  # API keys are rejected here
            if path == "/options/yaml" and req.method == "GET":
                return httpx.Response(200, json=self.yaml)
            if path == "/options/yaml/validate":
                return httpx.Response(200, text="")
            if path == "/options/yaml" and req.method == "PUT":
                self.yaml = json.loads(req.content)
                self.saved.append(self.yaml)
                return httpx.Response(200, text="")
        if path == "/server" and req.method == "PUT":
            if not jwt:
                return httpx.Response(401)
            self.connect_requested = True
            return httpx.Response(200)
        if path == "/server":
            logged = bool(self.saved) and self.logs_in and (self.was_connected or self.connect_requested)
            return httpx.Response(200, json={"state": "Connected, LoggedIn" if logged else "Disconnected",
                                             "isLoggedIn": logged})
        return httpx.Response(404)


def client(fake: FakeSlskd, cfg: SlskdConfig = CFG) -> SlskdConfigClient:
    http = httpx.Client(base_url="http://slskd/api/v0", transport=httpx.MockTransport(fake))
    return SlskdConfigClient(cfg, http, sleep=lambda s: None)


def test_push_login_happy_path() -> None:
    fake = FakeSlskd()
    result = client(fake).push_login("me", "secret")
    assert result.ok and "LoggedIn" in result.state
    assert yaml.safe_load(fake.saved[0])["soulseek"] == {"listen_port": 50300, "username": "me", "password": "secret"}
    assert fake.calls[:4] == ["POST /session", "GET /options/yaml", "POST /options/yaml/validate", "PUT /options/yaml"]
    assert "PUT /server" in fake.calls  # never connected before: must be asked to connect


def test_push_does_not_force_a_reconnect_when_slskd_reconnects_itself() -> None:
    fake = FakeSlskd(was_connected=True)
    assert client(fake).push_login("me", "secret").ok
    assert "PUT /server" not in fake.calls


def test_connect_uses_the_existing_login() -> None:
    fake = FakeSlskd()
    fake.saved.append(YAML)
    assert client(fake).connect().ok and fake.connect_requested


def test_push_reports_when_slskd_does_not_log_in() -> None:
    result = client(FakeSlskd(logs_in=False)).push_login("me", "wrong")
    assert not result.ok and "internet connection" in result.detail and "Credentials" in result.detail


def test_push_needs_web_login() -> None:
    with pytest.raises(SlskdConfigError, match="SLSKD_WEB_USER"):
        client(FakeSlskd(), SlskdConfig(base_url="http://slskd")).push_login("me", "x")
    with pytest.raises(SlskdConfigError, match="web login failed"):
        client(FakeSlskd(login_ok=False)).push_login("me", "x")


def test_push_explains_missing_remote_configuration() -> None:
    with pytest.raises(SlskdConfigError, match="remote configuration"):
        client(FakeSlskd(remote=False)).push_login("me", "x")
