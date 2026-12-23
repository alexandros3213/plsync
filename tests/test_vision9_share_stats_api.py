"""Vision 9: the Soulseek share folder, Soulseek stats, C-90's verdict, the apps' API."""

from __future__ import annotations

import os
import time
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from plsync.mascot_state import LEECH_OPTIN_AFTER, MascotState
from plsync.models import Track
from plsync.sharing import hidden_files, refresh_share
from plsync.stats import flatten_uploads, share_rel, soulseek_stats, verdict
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.web.app import STATIC_DIR, create_app
from test_sync_manager import PID, FakeResolver, FakeScraper, tr

TOKEN = "t" * 20
H = {"Authorization": f"Bearer {TOKEN}"}


# ------------------------------------------------------------------ share folder

def row(path, kind="spotify", share=1, rotation=None):
    return {"file_path": path, "kind": kind, "share": share, "rotation": rotation}


def test_hidden_files_rules() -> None:
    rows = [row("a.flac"), row("b.flac", share=0), row("b.flac"),  # hidden wins
            row("c.flac", kind="discovery"),                         # only in Discover
            row("d.flac", kind="discovery"), row("d.flac", kind="kept"),  # kept: shared
            row("e.flac", rotation="replace")]                      # Discover Weekly
    assert hidden_files(rows, share_discover=True) == {"b.flac"}
    assert hidden_files(rows, share_discover=False) == {"b.flac", "c.flac", "e.flac"}


def test_refresh_share_mirrors_with_hard_links(tmp_path: Path) -> None:
    music = tmp_path / "music"
    share = music / ".plsync-share"
    for rel in ("A/x.flac", "A/y.mp3", "B/z.flac", "B/cover.jpg"):
        (music / rel).parent.mkdir(parents=True, exist_ok=True)
        (music / rel).write_bytes(b"audio " + rel.encode())
    res = refresh_share(music, share, hidden={"A/y.mp3"})
    assert not res.errors and res.shared == 2 and res.hidden == 1 and res.linked == 2
    assert (share / "A/x.flac").is_file() and not (share / "A/y.mp3").exists()
    assert not (share / "B/cover.jpg").exists()  # audio only
    assert os.stat(share / "A/x.flac").st_ino == os.stat(music / "A/x.flac").st_ino  # a link, not a copy
    assert (share / ".ndignore").is_file()
    # nothing changed: nothing to do
    again = refresh_share(music, share, hidden={"A/y.mp3"})
    assert again.linked == 0 and again.unlinked == 0
    # a file replaced (an upgrade) gets a fresh link; a hidden one goes; a deleted one goes
    (music / "A/x.flac").unlink()
    (music / "A/x.flac").write_bytes(b"better audio")
    (music / "B/z.flac").unlink()
    res = refresh_share(music, share, hidden={"A/x.flac"})
    assert not (share / "A/x.flac").exists() and (share / "A/y.mp3").is_file()
    assert not (share / "B").exists()  # empty folders are pruned
    res = refresh_share(music, share, hidden=set())
    assert (share / "A/x.flac").read_bytes() == b"better audio"


def test_refresh_share_refuses_the_music_folder(tmp_path: Path) -> None:
    res = refresh_share(tmp_path, tmp_path, hidden=set())
    assert res.errors



def test_refresh_share_never_touches_a_folder_it_did_not_make(tmp_path: Path) -> None:
    music = tmp_path / "music"
    (music / "A").mkdir(parents=True)
    (music / "A" / "x.flac").write_bytes(b"x")
    other = tmp_path / "other"
    other.mkdir()
    (other / "precious.flac").write_bytes(b"mine")
    res = refresh_share(music, other, hidden=set())
    assert res.errors and "only manages a new or empty folder" in res.errors[0]
    assert (other / "precious.flac").read_bytes() == b"mine"
    assert res.linked == 0
    # an empty folder is claimed, and from then on it is plsync's
    empty = tmp_path / "empty"
    empty.mkdir()
    assert refresh_share(music, empty, hidden=set()).linked == 1
    assert (empty / ".plsync-share-folder").exists()
    assert refresh_share(music, empty, hidden=set()).errors == []

def test_manager_share_switch_and_view(settings, tmp_path: Path) -> None:
    s = replace(settings, sharing=replace(settings.sharing, enabled=True))
    db = StateDB(s.sync.db_path)
    mgr = SyncManager(s, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    rescans = []
    mgr.share_rescan = lambda: rescans.append(1)
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0), tr(1)])
    mgr.sync()
    share = s.sync.music_dir / ".plsync-share"
    assert (share / "Artist 0/Album 0/01 - Song 0.flac").is_file() and rescans
    out = mgr.set_playlist_share(PID, False)
    assert "hidden" in out["message"] and not (share / "Artist 0").exists()
    view = mgr.sharing_view()
    assert view["enabled"] and view["playlists"][0]["share"] is False
    db.close()


# ------------------------------------------------------------------ stats

UPLOADS = [{"username": "peer1", "directories": [{"directory": "[Music]\\Artist 0", "files": [
    {"id": "u1", "username": "peer1", "filename": "[Music]\\Artist 0\\Album 0\\01 - Song 0.flac",
     "size": 100, "bytesTransferred": 100, "state": "Completed, Succeeded"},
    {"id": "u2", "username": "peer1", "filename": "[Music]\\Artist 0\\Album 0\\01 - Song 0.flac",
     "size": 100, "bytesTransferred": 10, "state": "Completed, Errored"}]}]},
    {"username": "peer2", "directories": [{"files": [
        {"id": "u3", "filename": "[Music]\\Artist 0\\Album 0\\01 - Song 0.flac", "size": 100,
         "bytesTransferred": 100, "state": "Completed, Succeeded"}]}]}]


def test_flatten_and_share_rel() -> None:
    rows = flatten_uploads(UPLOADS)
    assert len(rows) == 3 and rows[2]["username"] == "peer2"
    assert rows[0]["music_rel"] == "Artist 0/Album 0/01 - Song 0.flac"
    assert share_rel("@@abc\\x\\y.flac") == "x/y.flac" and share_rel("lonely.flac") is None


def test_verdicts() -> None:
    assert verdict(100, 0, 0) == "leech"
    assert verdict(5, 0, 300) == "new"
    assert verdict(100, 150, 300) == "praise"
    assert verdict(100, 2, 30) == "leech"
    assert verdict(100, 20, 3000) == "nudge"
    assert verdict(100, 60, 3000) == "fair"


def test_soulseek_stats(settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0)])
    mgr.sync()
    db.update_track(tr(0).spotify_id, source="soulseek")
    db.record_uploads(flatten_uploads(UPLOADS))
    st = soulseek_stats(db, {"files": 10, "directories": 2})
    assert st["downloaded"] == 1 and st["uploaded"] == 2 and st["people_served"] == 2
    assert st["top_shared"][0]["name"] == "Artist 0 – Song 0" and st["top_shared"][0]["times"] == 2
    assert st["verdict"] == "new" and st["ratio"] == 2.0
    db.close()


def test_leech_protest_comes_back_then_can_be_silenced(tmp_path: Path) -> None:
    db = StateDB(":memory:")
    now = {"t": __import__("datetime").datetime(2026, 12, 1, tzinfo=__import__("datetime").UTC)}
    m = MascotState(db, STATIC_DIR / "js" / "mascot-lines.json", clock=lambda: now["t"])
    leech = {"verdict": "leech", "downloaded": 80, "uploaded": 0, "shared_files": 0}
    from datetime import timedelta
    for i in range(LEECH_OPTIN_AFTER):
        out = m.stats_line(leech)["leech"]
        assert out and out["can_silence"] == (i + 1 >= LEECH_OPTIN_AFTER)
        m.event("leech_seen")
        assert m.stats_line(leech)["leech"] is None  # not twice a day
        now["t"] += timedelta(hours=21)
    m.event("leech_off")
    assert m.stats_line(leech)["leech"] is None
    assert m.stats_line({**leech, "verdict": "praise"})["text"]


# ------------------------------------------------------------------ the apps' API

@pytest.fixture
def web(settings, tmp_path: Path):
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    db.add_local_playlist("discovery-x", "Discovery A", "discovery")
    db.set_membership("discovery-x", [Track("dz:1", ("New Artist",), "New Song", "LP", 10_000, 0)])
    mgr.sync()
    app = create_app(mgr, TOKEN, slskd_shares=lambda: {"files": 0, "directories": 0},
                     slskd_uploads=lambda: [])
    with TestClient(app) as c:
        yield c, mgr, db
    for _ in range(200):
        if not mgr.busy:
            break
        time.sleep(0.02)
    db.close()


def test_app_tokens_and_client_api(web) -> None:
    c, mgr, db = web
    assert c.get("/api/client/v1/info").status_code == 401
    made = c.post("/api/apps/tokens", json={"name": "Phone"}, headers=H).json()
    app_h = {"Authorization": f"Bearer {made['token']}"}
    info = c.get("/api/client/v1/info", headers=app_h).json()
    assert info["api"] == 1 and "keep" in info["features"]
    # an app token can't reach the rest of the web API
    assert c.get("/api/settings", headers=app_h).status_code == 401
    assert c.get("/api/apps/tokens", headers=app_h).status_code == 401
    pls = c.get("/api/client/v1/playlists", headers=app_h).json()
    assert pls[0]["discover"] is True
    # playlists Navidrome imports from files: the apps don't offer them for saving
    assert "file_playlists" in info["features"]
    music = mgr.settings.sync.music_dir
    (music / "Mine").mkdir(parents=True, exist_ok=True)
    (music / "Mine" / "bolta 6.2.m3u8").write_text("#EXTM3U\n", encoding="utf-8")
    assert "bolta 6.2" in c.get("/api/client/v1/file-playlists", headers=app_h).json()["names"]
    look = c.post("/api/client/v1/lookup", headers=app_h, json={"songs": [
        {"artist": "New Artist", "title": "New Song"}, {"artist": "x", "title": "y"}]}).json()
    assert look[0]["id"] == "dz:1" and look[0]["discover"] and look[1] is None
    kept = c.post("/api/client/v1/keep", headers=app_h,
                  json={"song": {"artist": "new artist", "title": "New Song"}}).json()
    assert kept["done"] and kept["song"]["kept"] is True
    assert c.post("/api/client/v1/keep", headers=app_h, json={"song": {"artist": "x", "title": "y"}}).status_code == 404
    st = c.get("/api/client/v1/stats", headers=app_h).json()
    assert st["verdict"] == "leech" and st["mascot"]["leech"]
    ev = c.post("/api/client/v1/mascot/event", headers=app_h, json={"kind": "leech_seen"}).json()
    assert ev["leech_shown"] == 1
    assert c.post("/api/client/v1/mascot/event", headers=app_h, json={"kind": "pet"}).status_code == 422
    # revoked: locked out
    assert c.delete(f"/api/apps/tokens/{made['id']}", headers=H).status_code == 200
    assert c.get("/api/client/v1/info", headers=app_h).status_code == 401


def test_web_routes_for_suspects_and_sharing(web) -> None:
    c, mgr, db = web
    att = c.get("/api/attention", headers=H).json()
    assert [t["spotify_id"] for t in att["suspect"]] == ["dz:1"]  # FakeResolver's file name "f"
    assert c.post("/api/tracks/dz:1/suspect/clear", headers=H).status_code == 200
    assert c.get("/api/review/suspects", headers=H).json() == []
    sh = c.get("/api/sharing", headers=H).json()
    assert sh["enabled"] is False and sh["slskd"] == {"files": 0, "directories": 0}
    assert c.post("/api/playlists/discovery-x/share", headers=H, json={"share": False}).status_code == 200
    assert c.post("/api/playlists/nope/share", headers=H, json={"share": False}).status_code == 422
    w = c.post("/api/tracks/dz:1/wrong", headers=H, json={"action": "bogus"})
    assert w.status_code == 422
