"""Navidrome's own API: which file a playlist comes from, where a song's file is (vision 10)."""

from __future__ import annotations

from dataclasses import replace

import httpx
import pytest

from plsync.config import NavidromeConfig
from plsync.library import navidrome_files
from plsync.library.navidrome_files import NavidromeFiles

CFG = NavidromeConfig(base_url="http://navidrome:4533", username="me", password="pw")


class Server:
    """Answers like Navidrome 0.61."""

    def __init__(self) -> None:
        self.token, self.logins, self.calls = "t1", 0, []
        self.down = False
        self.songs = {f"s{i}": {"id": f"s{i}", "path": f"A/{i}.mp3", "libraryPath": "/music"} for i in range(250)}
        self.playlists = [
            {"id": "p1", "name": "Road", "path": "/music/Road.m3u", "sync": True, "ownerName": "me"},
            {"id": "p2", "name": "Mine", "path": "", "sync": False, "ownerName": "me"}, {"name": "no id"}]

    def __call__(self, r: httpx.Request) -> httpx.Response:
        self.calls.append(r)
        if self.down:
            raise httpx.ConnectError("refused", request=r)
        if r.url.path == "/auth/login":
            self.logins += 1
            ok = b'"pw"' in r.content
            return httpx.Response(200, json={"token": self.token, "isAdmin": True}) if ok else httpx.Response(401)
        if r.headers.get("X-ND-Authorization") != f"Bearer {self.token}":
            return httpx.Response(401, json={"error": "Not authenticated"})
        if r.url.path == "/api/song":
            return httpx.Response(200, json=[self.songs[i] for i in r.url.params.get_list("id") if i in self.songs])
        return httpx.Response(200, json=self.playlists)


@pytest.fixture
def server() -> Server:
    return Server()


def client(server: Server, cfg=lambda: CFG) -> NavidromeFiles:
    return NavidromeFiles(cfg, httpx.Client(transport=httpx.MockTransport(server)))


def test_playlists_and_one_login(server: Server) -> None:
    nd = client(server)
    assert nd.playlists() == [{"id": "p1", "name": "Road", "path": "/music/Road.m3u", "synced": True},
                              {"id": "p2", "name": "Mine", "path": "", "synced": False}]
    nd.playlists()
    assert server.logins == 1  # the token is remembered
    server.token = "t2"        # and renewed when Navidrome doesn't take it any more
    assert len(nd.playlists()) == 2 and server.logins == 2


def test_song_paths_in_batches(server: Server) -> None:
    nd = client(server)
    paths = nd.song_paths([*server.songs, "s1", "gone"])
    assert len(paths) == 250 and paths["s7"] == "/music/A/7.mp3"
    asked = [r for r in server.calls if r.url.path == "/api/song"]
    assert len([r for r in asked if r.headers["X-ND-Authorization"] == "Bearer t1"]) == 3  # 100 + 100 + 51
    # anything that isn't an id never leaves the house
    n = len(server.calls)
    assert nd.song_paths(["", "../x", "a&b=c", "a b", "x" * 65]) == {} and len(server.calls) == n


def test_after_a_failure_it_waits(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    nd, now = client(server), [1000.0]
    monkeypatch.setattr(navidrome_files.time, "monotonic", lambda: now[0])
    server.down = True
    assert nd.playlists() == [] and nd.song_paths(["s1"]) == {} and len(server.calls) == 1
    server.down = False
    assert nd.playlists() == []  # still waiting
    now[0] += navidrome_files.PAUSE_S + 1
    assert len(nd.playlists()) == 2


def test_without_a_login_nothing_is_asked(server: Server) -> None:
    assert client(server, lambda: replace(CFG, password="")).playlists() == [] and not server.calls
    wrong = client(server, lambda: replace(CFG, password="nope"))
    assert wrong.playlists() == [] and wrong.playlists() == [] and server.logins == 1
    server.playlists = {"error": "something else"}  # type: ignore[assignment]
    assert client(server).playlists() == []
