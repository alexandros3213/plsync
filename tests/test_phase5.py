"""Phase 5: Deezer playlists, live updates (SSE), the phone app and cookie login."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from plsync.discovery.sources import Deezer
from plsync.ingest.deezer import (deezer_playlist_url, is_deezer_link, normalize_deezer_playlist,
                                  read_playlist)
from plsync.ingest.spotify import ScrapeError
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from test_sync_manager import FakeResolver, FakeScraper

DZ_PID = "dz-908622995"


def dz_song(i: int, **kw) -> dict:
    return {"id": 1000 + i, "title": f"Deezer Song {i}", "duration": 10, "readable": True,
            "artist": {"name": f"Deezer Artist {i}"},
            "album": {"title": f"Deezer Album {i}", "cover_xl": f"https://e-cdns-images.dzcdn.net/images/cover/{i}/1000x1000.jpg"},
            **kw}


def deezer_playlists(lists: dict[str, list[dict]], *, totals: dict[str, int] | None = None,
                     asked: list[str] | None = None) -> Deezer:
    """A Deezer client whose API serves the given playlists (number -> songs)."""
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.deezer.com"
        parts = request.url.path.strip("/").split("/")
        if asked is not None:
            asked.append(str(request.url))
        if parts[0] != "playlist" or parts[1] not in lists:
            return httpx.Response(200, json={"error": {"type": "DataException", "message": "no data", "code": 800}})
        songs = lists[parts[1]]
        if len(parts) == 2:
            return httpx.Response(200, json={"id": int(parts[1]), "title": f"Deezer list {parts[1]}",
                                             "nb_tracks": (totals or {}).get(parts[1], len(songs)),
                                             "picture_xl": "https://e-cdns-images.dzcdn.net/images/playlist/x/1000x1000.jpg"})
        index, limit = int(request.url.params.get("index", 0)), int(request.url.params.get("limit", 25))
        return httpx.Response(200, json={"data": songs[index:index + limit], "total": len(songs)})
    return Deezer(httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)


# ------------------------------------------------------------------ links

@pytest.mark.parametrize("value", [
    "https://www.deezer.com/en/playlist/908622995",
    "https://deezer.com/playlist/908622995?utm_source=share",
    "https://www.deezer.com/pt-br/playlist/908622995/",
    "dz-908622995",
    "  https://www.deezer.com/playlist/908622995  ",
])
def test_deezer_links(value: str) -> None:
    assert is_deezer_link(value)
    assert normalize_deezer_playlist(value) == DZ_PID


@pytest.mark.parametrize("value", [
    "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
    "https://www.deezer.com/en/album/302127",
    "https://evil.example/deezer.com/playlist/1",
    "908622995",
])
def test_not_deezer_playlists(value: str) -> None:
    assert not is_deezer_link(value)
    with pytest.raises(ValueError):
        normalize_deezer_playlist(value)


def test_share_links_are_followed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "link.deezer.com":
            return httpx.Response(302, headers={"Location": "https://www.deezer.com/fr/playlist/908622995?deferredFl=1"})
        return httpx.Response(200, text="<html></html>")
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    assert normalize_deezer_playlist("https://link.deezer.com/s/30ABCxyz", client) == DZ_PID

    def to_album(request: httpx.Request) -> httpx.Response:
        if request.url.host == "deezer.page.link":
            return httpx.Response(302, headers={"Location": "https://www.deezer.com/album/1"})
        return httpx.Response(200)
    client = httpx.Client(transport=httpx.MockTransport(to_album), follow_redirects=True)
    with pytest.raises(ValueError, match="doesn't lead to a playlist"):
        normalize_deezer_playlist("https://deezer.page.link/abc", client)
    assert deezer_playlist_url(DZ_PID) == "https://www.deezer.com/playlist/908622995"


# ------------------------------------------------------------------ reading

def test_read_playlist_pages_through_every_song() -> None:
    songs = [dz_song(i) for i in range(230)]
    asked: list[str] = []
    res = read_playlist(deezer_playlists({"908622995": songs}, asked=asked), DZ_PID)
    assert res.complete and res.expected_total == 230 and len(res.tracks) == 230
    assert sum("/tracks" in u for u in asked) == 3  # 100 + 100 + 30
    first = res.tracks[0]
    assert first.spotify_id == "dz:1000" and first.artists == ("Deezer Artist 0",)
    assert first.album == "Deezer Album 0" and first.duration_ms == 10_000 and first.position == 0
    assert first.cover_url.startswith("https://e-cdns-images.dzcdn.net/")
    assert res.tracks[-1].position == 229 and res.source == "deezer" and res.name == "Deezer list 908622995"


def test_read_playlist_incomplete_and_duplicates() -> None:
    songs = [dz_song(0), dz_song(1), dz_song(0), dz_song(2, readable=False)]
    res = read_playlist(deezer_playlists({"1": songs}), "dz-1")
    assert res.complete and [t.spotify_id for t in res.tracks] == ["dz:1000", "dz:1001", "dz:1002"]
    assert any("not available on Deezer" in w for w in res.warnings)

    res = read_playlist(deezer_playlists({"1": songs[:2]}, totals={"1": 5}), "dz-1")
    assert not res.complete and "read 2 of 5 songs" in res.warnings


def test_read_playlist_errors() -> None:
    with pytest.raises(ScrapeError, match="private, deleted or a wrong link"):
        read_playlist(deezer_playlists({}), "dz-404")

    def broken(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {"type": "Exception", "message": "boom", "code": 100}})
    with pytest.raises(ScrapeError, match="Deezer: .*boom"):
        read_playlist(Deezer(httpx.Client(transport=httpx.MockTransport(broken)), sleep=lambda s: None), "dz-1")


# ------------------------------------------------------------------ syncing

@pytest.fixture
def dz_env(settings, tmp_path: Path):
    db = StateDB(settings.sync.db_path)
    lists = {"908622995": [dz_song(i) for i in range(3)]}
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"),
                      deezer_factory=lambda: deezer_playlists(lists))
    yield mgr, db, lists, settings
    db.close()


def test_add_deezer_playlist(dz_env) -> None:
    mgr, db, _lists, _settings = dz_env
    assert mgr.add_playlist("https://www.deezer.com/en/playlist/908622995") == DZ_PID
    row = db.playlist(DZ_PID)
    assert row["kind"] == "deezer" and row["url"] == "https://www.deezer.com/playlist/908622995"
    with pytest.raises(ValueError, match="only for Spotify"):
        mgr.add_playlist("https://www.deezer.com/playlist/5", rotation="weekly")
    with pytest.raises(ValueError, match="not a Spotify or Deezer playlist link"):
        mgr.add_playlist("https://example.com/playlist/1")


def test_sync_a_deezer_playlist(dz_env) -> None:
    mgr, db, lists, settings = dz_env
    mgr.add_playlist(DZ_PID)
    report = mgr.sync()
    assert report.playlists[DZ_PID] not in ("scrape_failed", "local", "paused")
    assert {r["spotify_id"] for r in db.playlist_entries(DZ_PID)} == {"dz:1000", "dz:1001", "dz:1002"}
    assert db.playlist(DZ_PID)["name"] == "Deezer list 908622995"
    assert all(db.track_row(f"dz:{1000 + i}")["status"] == "done" for i in range(3))
    m3u = list(settings.sync.music_dir.rglob("*.m3u8"))
    assert len(m3u) == 1 and m3u[0].read_text(encoding="utf-8").count("#EXTINF") == 3
    assert mgr.scraper.enrich_calls == 0  # no Spotify page for Deezer songs

    lists["908622995"] = lists["908622995"][:2]
    mgr.sync()  # 1 of 3 gone is over the 30 % safety limit: not applied
    assert len(db.playlist_entries(DZ_PID)) == 3
    mgr.sync(force=True)
    assert {r["spotify_id"] for r in db.playlist_entries(DZ_PID)} == {"dz:1000", "dz:1001"}


def test_deezer_playlist_paused_and_failing(dz_env) -> None:
    mgr, db, _lists, _settings = dz_env
    mgr.add_playlist(DZ_PID)
    db.set_playlist_paused(DZ_PID, True)
    report = mgr.sync()
    assert report.playlists[DZ_PID] == "paused"

    db.set_playlist_paused(DZ_PID, False)
    mgr.add_playlist("dz-404")
    report = mgr.sync()
    assert report.playlists["dz-404"] == "scrape_failed"
    assert "private, deleted or a wrong link" in db.playlist("dz-404")["last_error"]


# ------------------------------------------------------------------ web: live updates, login, phone app

import json  # noqa: E402
import time  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from plsync.web import app as webapp  # noqa: E402
from plsync.web.app import create_app, make_session, safe_next, session_valid  # noqa: E402

TOKEN = "s" * 24
H = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def web(settings, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(webapp, "STREAM_TICK_S", 0.01)
    monkeypatch.setattr(webapp, "LOGIN_FAIL_DELAY_S", 0)
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    with TestClient(create_app(mgr, TOKEN)) as c:
        yield c, mgr, db
    db.close()


def sse(text: str) -> list[tuple[str, dict]]:
    out = []
    for block in text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


def test_stream_sends_progress_and_review_counts(web) -> None:
    c, _mgr, _db = web
    r = c.get("/api/sync/stream?limit=2", headers=H)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["cache-control"] == "no-cache" and r.headers["x-accel-buffering"] == "no"
    assert r.text.startswith("retry: 3000")
    events = sse(r.text)
    assert [k for k, _ in events] == ["progress", "attention"]
    assert events[0][1]["running"] is False
    assert events[1][1] == {"counts": {"held": 0, "failed": 0, "fallback": 0, "skipped": 0, "owned": 0,
                                       "suspect": 0}, "review": 0}


def test_stream_only_sends_changes_and_heartbeats(web, monkeypatch) -> None:
    c, mgr, _db = web
    monkeypatch.setattr(webapp, "STREAM_HEARTBEAT_S", 0.05)
    monkeypatch.setattr(webapp, "STREAM_MAX_AGE_S", 0.3)
    r = c.get("/api/sync/stream", headers=H)  # ends at the max age
    assert [k for k, _ in sse(r.text)] == ["progress", "attention"]  # nothing changed after that
    assert ": still here" in r.text

    mgr.progress["phase"] = "downloading"
    r = c.get("/api/sync/stream?limit=1", headers=H)
    assert sse(r.text)[0][1]["phase"] == "downloading"


def test_stream_and_counts_need_login(web) -> None:
    c, *_ = web
    assert c.get("/api/sync/stream?limit=1").status_code == 401
    r = c.get("/api/attention/counts", headers=H)
    assert r.status_code == 200 and r.json()["review"] == 0


def test_attention_counts_match_the_review_lists(web) -> None:
    c, mgr, _db = web
    from test_sync_manager import PID, tr
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0), tr(1), tr(2)])
    mgr.resolver.fail = {tr(1).spotify_id}
    mgr.sync()
    full = c.get("/api/attention", headers=H).json()["counts"]
    light = c.get("/api/attention/counts", headers=H).json()
    assert light["counts"] == full and light["counts"]["failed"] == 1
    assert light["review"] == full["failed"] + full["held"] + full["owned"]


# -- cookie login

def test_session_cookie_rules() -> None:
    now = 1_800_000_000
    good = make_session(TOKEN, now)
    assert session_valid(good, TOKEN, now=now + 10)
    assert not session_valid(good, "other-token", now=now + 10)                  # token changed
    assert not session_valid(good, TOKEN, now=now + 91 * 86400)                  # too old
    assert not session_valid(good, TOKEN, revoked_before=now + 1, now=now + 10)  # signed out everywhere
    assert not session_valid(good.replace(".", ".0", 1), TOKEN, now=now)         # tampered
    assert not session_valid(f"{now + 9999}.{good.split('.')[1]}", TOKEN, now=now)
    for bad in (None, "", "abc", "x.y", "123"):
        assert not session_valid(bad, TOKEN, now=now)


@pytest.mark.parametrize("value, expected", [
    ("/#/queue", "/#/queue"), ("/", "/"), (None, "/"), ("", "/"), ("https://evil.example/", "/"),
    ("//evil.example/", "/"), ("/\\evil.example", "/"), ("javascript:alert(1)", "/"),
])
def test_safe_next(value, expected) -> None:
    assert safe_next(value) == expected


def test_login_flow(web) -> None:
    c, *_ = web
    # a browser without a session sees the login page; scripts still get the Basic challenge
    r = c.get("/", headers={"Accept": "text/html"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert c.get("/").status_code == 401
    page = c.get("/login")
    assert page.status_code == 200 and 'autocomplete="current-password"' in page.text
    assert page.headers["x-frame-options"] == "DENY"

    r = c.post("/login", json={"token": "wrong"})
    assert r.status_code == 401 and webapp.SESSION_COOKIE not in r.cookies
    r = c.post("/login", json={"token": TOKEN, "next": "//evil.example"})
    assert r.status_code == 200 and r.json() == {"ok": True, "next": "/"}
    cookie = r.headers["set-cookie"]
    assert "httponly" in cookie.lower() and "samesite=strict" in cookie.lower()
    assert "Max-Age=7776000" in cookie and "secure" not in cookie.lower()  # plain http here
    # the cookie now opens the UI, the API, the stream and the scripts
    assert c.get("/", headers={"Accept": "text/html"}).status_code == 200
    assert c.get("/api/playlists").status_code == 200
    assert c.get("/static/js/app.js").status_code == 200
    assert c.get("/api/sync/stream?limit=1").status_code == 200

    c.post("/logout")
    c.cookies.clear()
    assert c.get("/api/playlists").status_code == 401


def test_login_cookie_is_secure_behind_https(web) -> None:
    c, *_ = web
    r = c.post("/login", json={"token": TOKEN}, headers={"X-Forwarded-Proto": "https"})
    assert "secure" in r.headers["set-cookie"].lower()


def test_ui_requests_get_no_browser_sign_in_box(web) -> None:
    c, *_ = web
    r = c.get("/api/playlists", headers={"X-Requested-With": "plsync"})
    assert r.status_code == 401 and "www-authenticate" not in r.headers
    assert "Basic" in c.get("/api/playlists").headers["www-authenticate"]


def test_sign_out_everywhere(web) -> None:
    c, _mgr, db = web
    old = make_session(TOKEN, time.time() - 60)
    c.cookies.set(webapp.SESSION_COOKIE, old)
    assert c.get("/api/playlists").status_code == 200
    assert c.post("/api/sessions/revoke").status_code == 200
    c.cookies.set(webapp.SESSION_COOKIE, old)
    assert c.get("/api/playlists").status_code == 401
    assert int(db.meta("session.revoked_before")) >= int(time.time()) - 5
    c.cookies.clear()
    assert c.post("/login", json={"token": TOKEN}).status_code == 200  # a new sign-in works right away
    assert c.get("/api/playlists").status_code == 200


def test_too_many_wrong_tokens(web) -> None:
    c, *_ = web
    for _ in range(webapp.LOGIN_MAX_FAILS):
        assert c.post("/login", json={"token": "nope"}).status_code == 401
    assert c.post("/login", json={"token": TOKEN}).status_code == 429  # even the right one, for a while


# -- phone app files

def test_phone_app_files_need_no_login(web) -> None:
    c, *_ = web
    m = c.get("/manifest.webmanifest")
    assert m.status_code == 200 and m.headers["content-type"].startswith("application/manifest+json")
    manifest = m.json()
    assert manifest["display"] == "standalone" and manifest["start_url"] == "/"
    assert {i.get("purpose") for i in manifest["icons"]} == {"any", "maskable"}
    assert [s["url"] for s in manifest["shortcuts"]] == ["/?do=sync", "/#/queue", "/#/review"]
    for icon in manifest["icons"]:
        r = c.get(icon["src"])
        assert r.status_code == 200 and r.content[:8] == b"\x89PNG\r\n\x1a\n"
    sw = c.get("/sw.js")
    assert sw.status_code == 200 and "javascript" in sw.headers["content-type"]
    from plsync import __version__
    assert f'"plsync-{__version__}"' in sw.text and "__PLSYNC_VERSION__" not in sw.text
    for path in ("/static/pwa/offline.html", "/static/pwa/apple-touch-icon.png", "/static/css/theme.css",
                 "/static/fonts/geist-mono-latin-400-normal.woff2", "/static/sprites/favicon.png"):
        assert c.get(path).status_code == 200, path
    # the scripts and everything else still need a login
    assert c.get("/static/js/app.js").status_code == 401
    assert c.get("/static/index.html").status_code == 401
    assert c.get("/static/login.html").status_code == 401
    assert c.get("/static/pwa/..%2fjs%2fapp.js").status_code in (401, 404)


def test_index_links_the_phone_app(web) -> None:
    c, *_ = web
    page = c.get("/", headers=H).text
    assert '<link rel="manifest" href="/manifest.webmanifest">' in page
    assert 'rel="apple-touch-icon"' in page and 'name="apple-mobile-web-app-capable"' in page
