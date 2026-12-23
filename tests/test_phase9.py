"""Phase 9: manual Soulseek picker, quick-drop Inbox, whole-album matching, library health."""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import make_flac, with_sync
from plsync.config import MatchConfig
from plsync.ingest import inbox as inbox_mod
from plsync.ingest.inbox import Inbox, bandcamp_tracks, iso_seconds, split_items
from plsync.library import health
from plsync.models import Track
from plsync.resolve.slskd_client import manual_results
from plsync.sync.db import StateDB
from plsync.sync.manager import ManualError, SyncManager
from plsync.web.app import create_app
from test_slskd_client import TRACK, make_resolver, response
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

TOKEN = "w" * 24
H = {"Authorization": f"Bearer {TOKEN}"}


# ------------------------------------------------------------------ manual picker

def test_manual_results_list_every_file_with_reasons() -> None:
    responses = [response("good", "Music\\Rick Astley - Never Gonna Give You Up.flac"),
                 response("lossy", "Music\\Rick Astley - Never Gonna Give You Up.ogg"),
                 response("other", "Music\\Someone - Another Song.flac")]
    rows = manual_results(TRACK, responses, MatchConfig())
    assert [r["username"] for r in rows][0] == "good" and rows[0]["ok"] and rows[0]["reason"] is None
    bad = {r["username"]: r for r in rows if not r["ok"]}
    assert "format ogg" in bad["lossy"]["reason"] and bad["other"]["reason"]
    assert rows[0]["folder"] == "Music" and rows[0]["name"].endswith(".flac")


class PickResolver(FakeResolver):
    def __init__(self, staging: Path) -> None:
        super().__init__(staging)
        self.searched: list[str] = []
        self.picked: list[tuple[str, MatchConfig, str | None]] = []
        self.prefer_seen: dict[str, list] = {}
        self.album_calls: list[list[str]] = []

    def search(self, text: str):
        self.searched.append(text)
        return [response("peer", "Music\\Artist 0 - Song 0.flac"), response("bad", "Music\\Artist 0 - Song 0.ogg")]

    def download_and_validate(self, track, cand, *, match=None, fake_mode=None, **_):
        self.picked.append((cand.filename, match, fake_mode))
        return self.resolve(track)

    def resolve(self, track, on_status=None, **opts):
        if "prefer" in opts:
            self.prefer_seen[track.spotify_id] = opts["prefer"]
        return super().resolve(track, on_status)

    def album_candidates(self, tracks, match=None):
        from plsync.resolve.scoring import file_candidate
        self.album_calls.append([t.spotify_id for t in tracks])
        return {t.spotify_id: file_candidate({"username": "albumpeer"}, {"filename": f"Album\\{t.title}.flac", "size": 1})
                for t in tracks[:2]}


@pytest.fixture
def env(settings, tmp_path: Path):
    settings = with_sync(settings, delete_removed=True)
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), PickResolver(tmp_path / "staging"))
    mgr.add_playlist(PID)
    yield mgr, db, settings
    db.close()


def test_manual_search_and_pick(env) -> None:
    mgr, db, settings = env
    mgr.resolver.fail = {IDS[0]}
    mgr.scraper.set([tr(0)])
    mgr.sync()
    assert db.track_row(IDS[0])["status"] == "failed"
    out = mgr.manual_search(IDS[0])
    assert out["query"] and out["files"] == 2 and [r["ok"] for r in out["results"]] == [True, False]
    with pytest.raises(ManualError, match="Search again"):
        mgr.manual_pick(IDS[0], "nobody", "x.flac")
    mgr.resolver.fail = set()
    r = mgr.manual_pick(IDS[0], "bad", "Music\\Artist 0 - Song 0.ogg", force=True)
    assert r["done"] and r["state"] == "done"
    name, match, fake = mgr.resolver.picked[-1]
    assert name.endswith(".ogg") and match.duration_tolerance_s > 1000 and fake == "keep"
    row = db.track_row(IDS[0])
    assert row["status"] == "done" and row["src_user"] == "bad" and (settings.sync.music_dir / row["file_path"]).is_file()
    assert mgr.manual_search(IDS[0], "my own words")["query"] == "my own words"


def test_album_songs_try_one_folder_first(env) -> None:
    mgr, db, settings = env
    mgr.scraper.set([tr(0, album="Same LP"), tr(1, album="Same LP", artists=("Artist 0",)),
                     tr(2, album="Same LP", artists=("Artist 0",)), tr(3)])
    mgr.sync()
    assert mgr.resolver.album_calls == [[IDS[0], IDS[1], IDS[2]]]
    assert set(mgr.resolver.prefer_seen) == {IDS[0], IDS[1]}  # the folder had two of the three
    assert mgr.resolver.prefer_seen[IDS[0]][0].username == "albumpeer"

    mgr.settings_provider = None
    mgr.settings = replace(mgr.settings, match=replace(mgr.settings.match, album_mode=False))
    db.update_track(IDS[2], status="pending", file_path=None)
    db.update_track(IDS[1], status="pending", file_path=None)
    mgr.resolver.album_calls.clear()
    mgr.sync()
    assert mgr.resolver.album_calls == []


def test_resolver_album_candidates_picks_the_fullest_folder(tmp_path: Path) -> None:
    a = Track("a" * 22, ("Rick Astley",), "Never Gonna Give You Up", "Whenever You Need Somebody", 10_000, 0, 1)
    b = Track("b" * 22, ("Rick Astley",), "Together Forever", "Whenever You Need Somebody", 10_000, 1, 2)
    resp_two = {"username": "full", "hasFreeUploadSlot": True, "queueLength": 0, "uploadSpeed": 10,
                "files": [{"filename": "M\\LP\\01 Rick Astley - Never Gonna Give You Up.flac", "size": 42, "length": 10},
                          {"filename": "M\\LP\\02 Rick Astley - Together Forever.flac", "size": 42, "length": 10}]}
    resp_one = response("single", "X\\Rick Astley - Never Gonna Give You Up.flac")
    resolver, _api, _staging = make_resolver(tmp_path, [resp_one, resp_two], {})
    asked = []
    resolver.search = lambda q: asked.append(q) or [resp_one, resp_two]
    picks = resolver.album_candidates([a, b])
    assert asked == ["Rick Astley Whenever You Need Somebody"]
    assert {c.username for c in picks.values()} == {"full"} and set(picks) == {a.spotify_id, b.spotify_id}
    assert resolver.album_candidates([a]) == {}


# ------------------------------------------------------------------ Inbox

BANDCAMP = '''<html><script type="application/ld+json">{"@type": "MusicAlbum", "name": "Tape Days",
 "byArtist": {"name": "The Reels"}, "track": {"itemListElement": [
  {"position": 1, "item": {"name": "Side A", "duration": "P00H03M30S"}},
  {"position": 2, "item": {"name": "Side B", "duration": "P00H04M05S"}}]}}</script></html>'''


class Dz:
    def api(self, path: str, **params):
        parts = path.split("/")
        if parts[0] == "track":
            return {"id": int(parts[1]), "title": "One Song", "duration": 200, "artist": {"name": "Deez Artist"},
                    "album": {"title": "Deez Album", "release_date": "2020-01-01"}}
        if parts[0] == "album" and len(parts) == 2:
            return {"id": int(parts[1]), "title": "Deez Album", "release_date": "2019-02-02"}
        if parts[0] == "album":
            return {"data": [{"id": 31, "title": "A1", "duration": 100, "track_position": 1, "artist": {"name": "Deez Artist"}},
                             {"id": 32, "title": "A2", "duration": 110, "track_position": 2, "artist": {"name": "Deez Artist"}}]}
        if parts[0] == "playlist" and len(parts) == 2:
            return {"id": int(parts[1]), "title": "PL", "nb_tracks": 1}
        if parts[0] == "playlist":
            return {"data": [{"id": 41, "title": "P1", "duration": 120, "artist": {"name": "X"}}]}
        if parts[0] == "search":
            q = params.get("q", "")
            if "Nobody" in q:
                return {"data": []}
            return {"data": [{"id": 51, "title": "Found Song", "duration": 180, "artist": {"name": "Found Artist"}}]}
        return {}

    def close(self):
        pass


class Spot:
    def track(self, track_id: str) -> Track:
        return Track(track_id, ("Spotify Artist",), "Spotify Song", "S Album", 190_000, 0)


def test_inbox_reads_every_kind() -> None:
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=BANDCAMP)))
    box = Inbox(Dz(), Spot(), http)
    text = ("https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC\n"
            "https://www.deezer.com/en/track/12 https://www.deezer.com/album/30\n"
            "https://www.deezer.com/playlist/40\n"
            "https://thereels.bandcamp.com/album/tape-days\n"
            "Found Artist - Found Song\n"
            "Nobody – Nothing\n"
            "https://open.spotify.com/album/4uLU6hMCjMI75M1A2tKUQC\n"
            "https://example.com/song\n"
            "just words")
    res = box.read(text)
    ids = [t.spotify_id for t in res.tracks]
    assert ids[:5] == ["4uLU6hMCjMI75M1A2tKUQC", "dz:12", "dz:31", "dz:32", "dz:41"]
    bc = [t for t in res.tracks if t.spotify_id.startswith("in:")]
    assert [(t.title, t.duration_ms, t.album, t.artists) for t in bc] == [
        ("Side A", 210_000, "Tape Days", ("The Reels",)), ("Side B", 245_000, "Tape Days", ("The Reels",))]
    assert ids[-1] == "dz:51"
    problems = " | ".join(res.problems)
    for bit in ("not found on Deezer", "Spotify album pages", "aren't supported", "Artist - Title"):
        assert bit in problems, bit
    assert not Track("in:x", ("a",), "t", None, 1, 0).has_spotify_page


def test_inbox_helpers() -> None:
    assert iso_seconds("P00H03M30S") == 210 and iso_seconds("PT4M5S") == 245 and iso_seconds("nope") is None
    assert split_items("a - b\n\n https://x.y/1 https://x.y/2 \n") == ["a - b", "https://x.y/1", "https://x.y/2"]
    assert bandcamp_tracks("<html>no data</html>", "u") == []


def test_inbox_playlist_and_route(env, monkeypatch) -> None:
    mgr, db, settings = env
    mgr.deezer_factory = Dz
    monkeypatch.setattr(inbox_mod.Inbox, "__init__", lambda self, dz, spotify=None, http=None: (
        setattr(self, "dz", dz), setattr(self, "spotify", Spot()), setattr(self, "http", httpx.Client()))[0])
    out = mgr.inbox_add("https://www.deezer.com/track/12\nNobody - Nothing")
    assert out["added"] == 1 and len(out["problems"]) == 1 and db.playlist("inbox")["kind"] == "inbox"
    assert mgr.inbox_add("https://www.deezer.com/track/12")["added"] == 0  # already there
    synced: list[str] = []
    with TestClient(create_app(mgr, TOKEN, sync_playlist=synced.append)) as c:
        r = c.post("/api/inbox", json={"text": "https://www.deezer.com/album/30"}, headers=H)
        assert r.status_code == 200 and r.json()["added"] == 2 and synced == ["inbox"]
    assert [r["spotify_id"] for r in db.playlist_entries("inbox")] == ["dz:12", "dz:31", "dz:32"]
    mgr.sync()
    assert all(r["status"] == "done" for r in db.playlist_entries("inbox"))


# ------------------------------------------------------------------ library health

def test_health_report_and_cleanup(settings, tmp_path: Path) -> None:
    settings = with_sync(settings, library_subdir="plsync")
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), PickResolver(tmp_path / "staging"))
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0), tr(1), tr(2)])
    mgr.sync()
    music = settings.sync.music_dir
    db.update_track(IDS[0], verdict="lossy", cutoff_hz=16000, quality="flac 16-bit/44.1 kHz")
    db.update_track(IDS[1], quality="flac 24-bit/96 kHz", mb_recording_id="rec-1")
    (music / "Mine").mkdir(parents=True)
    own = make_flac(music / "Mine" / "Song 2.flac", 10)
    with db.tx() as c:
        c.execute("""INSERT INTO library_files (path, size, mtime_ns, fmt, artists_json, title, scanned_at)
                     VALUES ('Mine/Song 2.flac', 1, 1, 'flac', '["Artist 2"]', 'Song 2', 'x')""")
    (music / "plsync" / "Old").mkdir(parents=True)
    leftover = make_flac(music / "plsync" / "Old" / "gone.flac", 1)
    rep = mgr.library_health()
    assert rep["resolution"]["hires"] == 1 and rep["fakes_n"] == 1 and rep["fakes"][0]["cutoff_hz"] == 16000
    assert rep["no_mbid_n"] == 2
    assert [d["id"] for d in rep["duplicates"]] == [IDS[2]] and rep["duplicates"][0]["own_path"] == "Mine/Song 2.flac"
    assert [o["path"] for o in rep["orphans"]] == ["plsync/Old/gone.flac"]

    r = mgr.library_cleanup("orphans", ["plsync/Old/gone.flac", "Mine/Song 2.flac"])  # yours is never accepted
    assert r["done"] and "Moved 1" in r["message"]
    assert not leftover.exists() and own.exists()
    assert list((mgr.trash_dir).rglob("gone.flac"))
    dup_path = db.track_row(IDS[2])["file_path"]
    r = mgr.library_cleanup("duplicates", [dup_path])
    row = db.track_row(IDS[2])
    assert row["status"] == "owned" and row["file_path"] == "Mine/Song 2.flac" and row["managed"] == 0
    assert not (music / dup_path).exists()
    with pytest.raises(ManualError):
        mgr.library_cleanup("everything", [])
    with TestClient(create_app(mgr, TOKEN)) as c:
        assert c.get("/api/library/health", headers=H).json()["trash_days"] == 7
        assert c.post("/api/library/cleanup", json={"kind": "x"}, headers=H).status_code == 422
    db.close()


def test_health_without_a_library_subfolder(env) -> None:
    mgr, db, settings = env
    rep = mgr.library_health()
    assert rep["orphans"] == [] and "can't tell" in rep["orphans_note"]


def test_trash_is_emptied_after_a_week(tmp_path: Path) -> None:
    for d in ("2026-11-01", "2026-11-18", "not-a-date"):
        (tmp_path / d).mkdir()
    assert health.prune_trash(tmp_path, date(2026, 11, 21)) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2026-11-18", "not-a-date"]


def test_manual_routes(env) -> None:
    mgr, db, settings = env
    mgr.scraper.set([tr(0)])
    mgr.resolver.fail = {IDS[0]}
    mgr.sync()
    mgr.resolver.fail = set()
    with TestClient(create_app(mgr, TOKEN)) as c:
        assert c.post(f"/api/tracks/{IDS[0]}/manual-pick", json={"username": "peer", "filename": "x"}, headers=H).status_code == 422
        r = c.post(f"/api/tracks/{IDS[0]}/manual-search", json={}, headers=H).json()
        first = r["results"][0]
        assert c.post(f"/api/tracks/{IDS[0]}/manual-pick", json={"username": first["username"], "filename": first["filename"]},
                      headers=H).status_code == 202
        for _ in range(100):
            st = c.get(f"/api/tracks/{IDS[0]}/manual-pick", headers=H).json()
            if st["state"] in ("done", "failed"):
                break
            time.sleep(0.05)
        assert st["state"] == "done"
