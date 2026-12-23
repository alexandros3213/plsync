"""v3.2 phase 1 (vision4 items 7, 9, 10): the per-song menu (different version,
delete, never include), songs that aren't on Spotify, the user's own search
names and "search now"."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import make_flac, with_sync
from plsync.config import MatchConfig, Settings
from plsync.models import Track
from plsync.resolve.scoring import Candidate, alias_track, rank_candidates
from plsync.resolve.slskd_client import AudioInfo, ResolvedFile, ResolveError, flac_md5
from plsync.sync.db import StateDB, merge_extras
from plsync.sync.manager import ManualError, SyncManager
from plsync.web.app import create_app
from test_sync_manager import IDS, PID, FakeScraper, tr

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}
OTHER = "4" * 22


def flac_with_md5(path: Path, seconds: float, md5: bytes) -> Path:
    make_flac(path, seconds)
    data = bytearray(path.read_bytes())
    data[8 + 18:8 + 34] = md5  # STREAMINFO's last 16 bytes
    path.write_bytes(bytes(data))
    return path


class Recorder:
    """A resolver that remembers what it was asked and installs a FLAC."""

    def __init__(self, staging: Path, md5: bytes = b"\x11" * 16) -> None:
        self.staging, self.md5 = staging, md5
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail: set[str] = set()

    def resolve(self, track: Track, on_status=None, **opts: Any) -> ResolvedFile:
        self.calls.append((track.spotify_id, opts))
        if track.spotify_id in self.fail:
            raise ResolveError("nothing found")
        self.staging.mkdir(parents=True, exist_ok=True)
        path = flac_with_md5(self.staging / f"{track.spotify_id}.flac", 10, self.md5)
        cand = Candidate("peer1", "Music\\x.flac", 123, "flac", None, False, 10, True, 0, 0, 100, 100)
        return ResolvedFile(path, cand, AudioInfo("flac", 10.0, None, False))


@pytest.fixture
def env(settings: Settings, tmp_path: Path):
    s = with_sync(settings, delete_removed=True)
    db = StateDB(s.sync.db_path)
    scraper, resolver = FakeScraper(), Recorder(tmp_path / "staging")
    mgr = SyncManager(s, db, scraper, resolver)
    mgr.add_playlist(PID)
    scraper.set([tr(0), tr(1), tr(2)])
    mgr.sync()
    yield mgr, db, scraper, resolver, s
    for _ in range(300):
        if not mgr.busy:
            break
        time.sleep(0.01)
    db.close()


def m3u(s: Settings, name: str = "My Mix") -> str:
    return (s.sync.music_dir / f"{name}.m3u8").read_text(encoding="utf-8")


# ------------------------------------------------------------------ pure helpers

def test_merge_extras_keeps_anchor_or_appends() -> None:
    assert merge_extras(["a", "b", "c"], [("x", "a"), ("y", None), ("z", "gone")]) == ["a", "x", "b", "c", "y", "z"]
    assert merge_extras(["a", "x", "b"], [("x", "b")]) == ["a", "b", "x"]  # an extra moves, never doubles


def test_own_names_match_files_named_that_way() -> None:
    t = Track("x" * 22, ("Studio Name",), "Track 7 (Untitled)", None, 200_000, 0)
    resp = {"username": "u", "hasFreeUploadSlot": True,
            "files": [{"filename": "Music\\Garage Band\\Hidden Gem.flac", "size": 1, "length": 200}]}
    cfg = MatchConfig(allowed_formats=["flac"])
    assert not rank_candidates(t, [resp], cfg)[0]
    alias = alias_track(t, "Garage Band - Hidden Gem")
    assert alias.artists == ("Garage Band",) and alias.duration_ms == 200_000
    assert rank_candidates(t, [resp], cfg, [alias])[0]
    assert alias_track(t, "  ") is None and alias_track(t, "Just a title").artists == t.artists


def test_flac_md5_is_read_from_streaminfo(tmp_path: Path) -> None:
    assert flac_md5(flac_with_md5(tmp_path / "a.flac", 1, b"\xab" * 16)) == "ab" * 16
    assert flac_md5(make_flac(tmp_path / "b.flac", 1)) is None  # no checksum written
    assert flac_md5(tmp_path / "c.mp3") is None


# ------------------------------------------------------------------ never include (per playlist)

def test_never_include_is_per_playlist(env) -> None:
    mgr, db, scraper, resolver, s = env
    db.add_local_playlist("mine", "Mine", "discovery")
    db.set_membership("mine", [tr(0)])
    mgr.sync()
    mgr.set_excluded(PID, IDS[0], True)
    assert "Song 0" not in m3u(s) and "Song 0" in m3u(s, "Mine")
    mgr.sync()
    assert db.track_row(IDS[0])["status"] == "done"  # still in "Mine"
    events = db.run_events(db.recent_runs(1)[0]["id"], PID, "excluded")
    assert [e["spotify_id"] for e in events] == [IDS[0]]
    mgr.set_excluded("mine", IDS[0], True)
    mgr.sync()  # left out everywhere: counts as removed
    assert db.track_row(IDS[0])["status"] == "removed"
    mgr.set_excluded(PID, IDS[0], False)
    assert db.track_row(IDS[0])["status"] == "pending"
    mgr.sync()
    assert db.track_row(IDS[0])["status"] == "done" and "Song 0" in m3u(s)
    with pytest.raises(ManualError):
        mgr.set_excluded(PID, "nope", True)


def test_excluded_song_is_not_downloaded(env) -> None:
    mgr, db, scraper, resolver, s = env
    scraper.set([tr(0), tr(1), tr(2), tr(3)])
    db.add_playlist(PID, "u")
    mgr.set_excluded(PID, IDS[1], True)  # nothing to exclude yet for 3
    db.apply_scrape(PID, [tr(i) for i in range(4)], keep_missing=False)
    db.set_excluded(PID, IDS[3], True)
    resolver.calls.clear()
    mgr.sync()
    assert IDS[3] not in [c[0] for c in resolver.calls]


# ------------------------------------------------------------------ delete / different version

def test_delete_file_waits_for_the_user(env) -> None:
    mgr, db, scraper, resolver, s = env
    path = s.sync.music_dir / db.track_row(IDS[1])["file_path"]
    assert mgr.delete_file(IDS[1])["done"] and not path.exists()
    row = db.track_row(IDS[1])
    assert row["status"] == "failed" and row["attempts"] == s.sync.max_attempts and row["last_error"] == "deleted by you"
    assert "Song 1" not in m3u(s)
    resolver.calls.clear()
    mgr.sync()
    assert IDS[1] not in [c[0] for c in resolver.calls]  # not downloaded again by itself
    assert IDS[1] in {r["spotify_id"] for r in db.attention(s.sync.max_attempts)["failed"]}
    with pytest.raises(ManualError):
        mgr.delete_file(IDS[1])  # no file any more


def test_own_files_are_never_deleted(env) -> None:
    mgr, db, scraper, resolver, s = env
    (s.sync.music_dir / "Mine").mkdir(parents=True, exist_ok=True)
    own = make_flac(s.sync.music_dir / "Mine" / "song.flac", 10)
    mgr.use_library_file(IDS[2], "Mine/song.flac")
    with pytest.raises(ManualError, match="never deletes"):
        mgr.delete_file(IDS[2])
    mgr.redownload(IDS[2])
    assert own.exists() and db.track_row(IDS[2])["skip_owned"] == 1


def test_different_version_skips_the_old_file(env) -> None:
    mgr, db, scraper, resolver, s = env
    row = db.track_row(IDS[0])
    assert (row["src_user"], row["src_file"], row["src_size"]) == ("peer1", "Music\\x.flac", 123)
    path = s.sync.music_dir / row["file_path"]
    resolver.calls.clear()
    out = mgr.redownload(IDS[0])
    assert out["done"] and not path.exists()
    for _ in range(300):  # "search now" runs in the background
        if not mgr.busy and resolver.calls:
            break
        time.sleep(0.01)
    rejected = db.rejected_files(IDS[0])
    assert ("peer1", "Music\\x.flac") in rejected and ("*", "md5:" + "11" * 16) in rejected
    assert [c[0] for c in resolver.calls] == [IDS[0]]  # only this song was searched
    assert ("*", "md5:" + "11" * 16) in resolver.calls[0][1]["exclude"]


# ------------------------------------------------------------------ own names + search now

def test_own_names_reach_the_resolver(env) -> None:
    mgr, db, scraper, resolver, s = env
    scraper.set([tr(0), tr(1), tr(2), tr(3)])
    resolver.fail.add(IDS[3])
    mgr.sync()
    out = mgr.set_custom_queries(IDS[3], ["Other Artist - Other Title", " ", "Other Artist - Other Title"])
    assert out["names"] == ["Other Artist - Other Title"] and db.track_row(IDS[3])["status"] == "pending"
    resolver.calls.clear()
    mgr.sync()
    opts = dict(resolver.calls)[IDS[3]]
    assert [a.title for a in opts["aliases"]] == ["Other Title"]
    mgr.set_custom_queries(IDS[3], [])
    assert db.track_row(IDS[3])["custom_queries"] is None


def test_search_now_searches_only_that_song(env) -> None:
    mgr, db, scraper, resolver, s = env
    scraper.set([tr(0), tr(1), tr(2), tr(3), tr(4)])
    resolver.fail.update({IDS[3], IDS[4]})
    mgr.sync()
    resolver.fail.clear()
    resolver.calls.clear()
    assert mgr.search_now(IDS[4])["done"]
    for _ in range(300):
        if not mgr.busy and resolver.calls:
            break
        time.sleep(0.01)
    assert [c[0] for c in resolver.calls] == [IDS[4]]
    assert db.track_row(IDS[4])["status"] == "done" and db.track_row(IDS[3])["status"] == "failed"
    assert not mgr.search_now(IDS[4])["done"]  # it has a file now


# ------------------------------------------------------------------ songs that aren't on Spotify

def test_local_song_is_kept_through_spotify_reads(env, tmp_path: Path) -> None:
    mgr, db, scraper, resolver, s = env
    up = make_flac(tmp_path / "upload.flac", 42)
    out = mgr.add_local_song(PID, up, artist="Garage Band", title="Demo Tape", after_id=IDS[0])
    sid = out["id"]
    assert sid.startswith("up:") and db.membership(PID) == [IDS[0], sid, IDS[1], IDS[2]]
    row = db.track_row(sid)
    assert row["status"] == "done" and row["source"] == "upload" and row["duration_ms"] == 42_000
    lines = m3u(s).splitlines()
    assert lines.index(next(x for x in lines if "Demo Tape" in x)) < lines.index(next(x for x in lines if "Song 1" in x))
    scraper.set([tr(1), tr(2), tr(3)])  # the anchor left Spotify
    report = mgr.sync(force=True)
    assert report.playlists[PID] == "ok" and sid in db.membership(PID)
    removed = {e["spotify_id"] for e in db.run_events(report.run_id, PID, "removed")}
    assert removed == {IDS[0]}  # the extra isn't counted as removed by Spotify
    assert db.membership(PID, include_extras=False) == [IDS[1], IDS[2], IDS[3]]
    assert mgr.remove_local_song(PID, sid)["done"] and sid not in db.membership(PID)
    with pytest.raises(ManualError):
        mgr.remove_local_song(PID, IDS[1])  # a Spotify song can't be removed this way
    with pytest.raises(ManualError, match="artist and a title"):
        mgr.add_local_song(PID, up, artist="", title="x")


# ------------------------------------------------------------------ API

def test_song_menu_routes(env, tmp_path: Path) -> None:
    mgr, db, scraper, resolver, s = env
    with TestClient(create_app(mgr, TOKEN)) as c:
        assert c.post(f"/api/playlists/{PID}/tracks/{IDS[2]}/exclude", headers=H, json={"excluded": True}).json()["done"]
        rows = {t["spotify_id"]: t for t in c.get(f"/api/tracks?playlist_id={PID}", headers=H).json()}
        assert rows[IDS[2]]["excluded"] == 1 and rows[IDS[0]]["excluded"] == 0
        pl = next(p for p in c.get("/api/playlists", headers=H).json() if p["id"] == PID)
        assert pl["counts"]["excluded"] == 1
        r = c.put(f"/api/tracks/{IDS[1]}/names", headers=H, json={"names": ["A - B"]})
        assert r.status_code == 200 and r.json()["names"] == ["A - B"]
        assert c.post(f"/api/tracks/{IDS[1]}/delete-file", headers=H).json()["done"]
        assert c.post(f"/api/tracks/{IDS[1]}/delete-file", headers=H).status_code == 422
        body = make_flac(tmp_path / "song.flac", 30).read_bytes()
        r = c.put(f"/api/playlists/{PID}/songs?filename=Band%20-%20Song.flac&artist=Band&title=Live%20take",
                  headers=H, content=body)
        assert r.status_code == 200 and r.json()["id"].startswith("up:")
        new = r.json()["id"]
        rows = {t["spotify_id"]: t for t in c.get(f"/api/tracks?playlist_id={PID}", headers=H).json()}
        assert rows[new]["extra"] == 1 and rows[new]["title"] == "Live take"
        no_title = c.put(f"/api/playlists/{PID}/songs?filename=x.flac", headers=H, content=body)
        assert no_title.status_code == 422  # no tags and no title given
        assert c.delete(f"/api/playlists/{PID}/songs/{new}", headers=H).json()["done"]
        assert c.post(f"/api/tracks/{IDS[0]}/redownload", headers=H).json()["done"]
