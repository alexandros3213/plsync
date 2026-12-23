"""Phase 7: sister mixes, Release Radar, full albums, playlist changelog, Never forget."""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import with_sync
from plsync.discovery.engine import Clients, Discovery, _letters
from plsync.discovery.sources import Recording, SimilarArtist
from plsync.sync.db import StateDB
from plsync.sync.manager import ManualError, SyncManager
from plsync.web.app import create_app
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

TOKEN = "q" * 24
H = {"Authorization": f"Bearer {TOKEN}"}
NOW = datetime(2026, 11, 20, 12, tzinfo=UTC)


class Dz:
    """A stand-in Deezer: artists, related artists, top songs (with years),
    albums and their track lists."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.years = {}  # track id -> year

    def find_artist(self, name: str):
        return (abs(hash(name)) % 10_000, name)

    def related(self, artist_id):
        return [SimilarArtist("New Band", "21", 1.0), SimilarArtist("Artist 1", "22", 0.8),
                SimilarArtist("Old Band", "23", 0.6)]

    def top_tracks(self, artist_id, limit: int = 10):
        name = {"21": "New Band", "22": "Artist 1", "23": "Old Band"}.get(str(artist_id), f"A{artist_id}")
        out = []
        for i in range(limit):
            tid = f"{artist_id}{i:02d}"
            self.years.setdefault(tid, 1985 + 10 * (i % 2) if str(artist_id) == "23" else 2001 + i % 3)
            out.append(Recording(f"dz:{tid}", f"{name} song {i}", name, str(artist_id), "LP", 200_000, 1 - i / limit))
        return out

    def track_metadata(self, artist, title, length_s, tolerance=3.0):
        return None

    def api(self, path: str, **params):
        self.calls.append(path)
        parts = path.split("/")
        if parts[0] == "track":
            if parts[1] == "500":
                return {"id": 500, "album": {"id": 77}}
            return {"id": parts[1], "release_date": f"{self.years.get(parts[1], 1970)}-05-01"}
        if parts[0] == "artist" and parts[-1] == "albums":
            return {"data": [
                {"id": 901, "title": "Brand New", "record_type": "album", "release_date": "2026-11-14",
                 "cover_xl": "https://e-cdns-images.dzcdn.net/images/cover/a/1000x1000.jpg", "link": "https://www.deezer.com/album/901"},
                {"id": 902, "title": "Old One", "record_type": "album", "release_date": "2019-01-01"},
                {"id": 903, "title": "Not Out Yet", "record_type": "single", "release_date": "2026-12-24"},
            ]}
        if parts[0] == "search" and parts[1] == "album":
            return {"data": [{"id": 76, "title": "Other Record", "artist": {"name": "Artist 0"}},
                             {"id": 77, "title": "Album 0 (Deluxe Edition)", "artist": {"name": "Artist 0"}}]}
        if parts[0] == "album" and len(parts) == 2:
            if parts[1] == "404":
                return {}
            return {"id": int(parts[1]), "title": "Album 0", "release_date": "2004-03-01",
                    "artist": {"name": "Artist 0"}, "cover_xl": "https://e-cdns-images.dzcdn.net/images/cover/b/1000x1000.jpg"}
        if parts[0] == "album" and parts[2] == "tracks":
            return {"data": [{"id": 7000 + i, "title": f"Track {i}", "duration": 180 + i, "track_position": i + 1,
                              "disk_number": 1, "artist": {"name": "Artist 0"}} for i in range(4)]}
        return {}

    def close(self) -> None:
        pass


@pytest.fixture
def env(settings, tmp_path: Path):
    settings = with_sync(settings, delete_removed=True)
    settings = replace(settings, recommendations=replace(settings.recommendations, batch_size=4, max_per_artist=2,
                                                         radar_artists=5))
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    dz = Dz()
    synced: list[str] = []
    disc = Discovery(db, lambda: settings, clients=lambda s: Clients(deezer=dz), on_new_playlist=synced.append,
                     clock=lambda: NOW)
    mgr.add_playlist(PID)
    yield mgr, db, disc, dz, synced, settings
    db.close()


# ------------------------------------------------------------------ changelog

def test_changes_are_recorded_at_each_read(env) -> None:
    mgr, db, *_ = env
    mgr.scraper.set([tr(i) for i in range(5)])
    mgr.sync()
    mgr.scraper.set([tr(i) for i in range(1, 6)])  # 0 out, 5 in
    mgr.sync()
    mgr.sync()  # nothing changed: nothing recorded
    changes = db.playlist_changes(PID)
    assert len(changes) == 2
    import json
    latest, first = changes
    assert json.loads(latest["added"]) == [IDS[5]] and json.loads(latest["removed"]) == [IDS[0]]
    assert first["first"] == 1 and len(json.loads(first["added"])) == 5
    assert set(db.ever_in(PID)) == {IDS[i] for i in range(6)}


# ------------------------------------------------------------------ Never forget

def test_never_forget_keeps_every_song_and_its_file(env) -> None:
    mgr, db, *_ = env
    mgr.scraper.set([tr(i) for i in range(5)])
    mgr.sync()
    mgr.scraper.set([tr(i) for i in range(1, 5)])
    mgr.sync()  # song 0 left before Never forget was on: the changelog remembers it
    r = mgr.set_never_forget(PID, True)
    assert r["on"] and r["name"] == "My Mix · never forget" and r["songs"] == 5
    shadow = db.never_forget_of(PID)
    assert shadow["kind"] == "never_forget" and shadow["parent_id"] == PID
    mgr.sync()
    path = mgr.settings.sync.music_dir / db.track_row(IDS[1])["file_path"]
    assert path.is_file()
    mgr.scraper.set([tr(i) for i in range(3, 7)])  # 1 and 2 leave, 5 and 6 come in
    mgr.sync(force=True)
    assert path.is_file() and db.track_row(IDS[1])["status"] == "done"  # kept: still in the shadow playlist
    assert {r["spotify_id"] for r in db.playlist_entries(shadow["id"])} == {IDS[i] for i in range(7)}
    m3u = [p for p in mgr.settings.sync.music_dir.rglob("*.m3u8") if "never forget" in p.name]
    assert len(m3u) == 1 and m3u[0].read_text(encoding="utf-8").count("#EXTINF") == 7
    off = mgr.set_never_forget(PID, False)
    assert not off["on"] and db.never_forget_of(PID) is None
    mgr.sync()
    assert not path.exists()  # now an orphan, deleted by the usual rules


def test_never_forget_only_for_read_playlists(env) -> None:
    mgr, db, *_ = env
    db.add_local_playlist("discovery-x", "Discovery X", "discovery")
    with pytest.raises(ManualError, match="change over time"):
        mgr.set_never_forget("discovery-x", True)
    with pytest.raises(ManualError, match="no such"):
        mgr.set_never_forget("nope", True)


# ------------------------------------------------------------------ sister mixes

def test_letters() -> None:
    assert [_letters(n) for n in (0, 1, 25, 26, 27, 51, 52)] == ["A", "B", "Z", "AA", "AB", "AZ", "BA"]


def seeded(env, years: bool = False):
    mgr, db, disc, dz, synced, settings = env
    mgr.scraper.set([tr(0), tr(1), tr(2, artists=("Artist 0",))])
    mgr.sync()
    if years:
        for i, y in enumerate((1999, 2002, 2004)):
            db.update_track(IDS[i], year=y)
    return mgr, db, disc, dz, synced


def test_sister_mix_makes_a_playlist(env) -> None:
    mgr, db, disc, dz, synced = seeded(env)
    r = disc.sister_mix(PID)
    assert r["created"] and r["name"] == "My Mix · sister mix A" and r["tracks"] == 4
    p = db.playlist(r["playlist_id"])
    assert p["kind"] == "sister" and p["parent_id"] == PID and synced == [r["playlist_id"]]
    songs = db.playlist_entries(r["playlist_id"])
    assert len(songs) == 4 and all(s["spotify_id"].startswith("dz:") for s in songs)
    assert disc.state["sister"]["of"] == PID and not disc.state["running"]
    again = disc.sister_mix(PID)
    assert again["name"] == "My Mix · sister mix B"


def test_sister_mix_recipes(env) -> None:
    mgr, db, disc, dz, synced = seeded(env, years=True)
    deep = disc.sister_mix(PID, ["deep"], size=6)
    titles = [s["title"] for s in db.playlist_entries(deep["playlist_id"])]
    assert titles and all(int(t.rsplit(" ", 1)[1]) >= 3 for t in titles)  # each artist's top 3 left out

    new = disc.sister_mix(PID, ["new_artists"], size=10)
    artists = {s["artists_json"] for s in db.playlist_entries(new["playlist_id"])}
    assert artists and all("Artist 1" not in a and "Artist 0" not in a for a in artists)

    era = disc.sister_mix(PID, ["era"], size=10)
    assert era["years"] == [1997, 2006]
    ids = [s["spotify_id"].removeprefix("dz:") for s in db.playlist_entries(era["playlist_id"])]
    assert ids and all(1997 <= dz.years[i] <= 2006 for i in ids)  # Old Band's 1985/1995 songs left out


def test_sister_mix_explains_what_it_cannot_do(env) -> None:
    mgr, db, disc, dz, synced = seeded(env)
    assert "release years" in disc.sister_mix(PID, ["era"])["message"]
    with pytest.raises(ValueError, match="unknown recipe"):
        disc.sister_mix(PID, ["loud"])
    db.add_local_playlist("empty", "Empty", "discovery")
    assert not disc.sister_mix("empty")["created"]


# ------------------------------------------------------------------ Release Radar

def test_release_radar_finds_recent_releases(env) -> None:
    mgr, db, disc, dz, synced = seeded(env)
    r = disc.release_radar()  # the playlist isn't switched on for Discover, nothing is played: no artists
    assert r["checked"] == 0 and "switch a playlist on" in r["message"]
    mgr.set_discover_use(PID, True)
    r = disc.release_radar()
    assert r["checked"] == 2 and r["found"] == 1  # the stand-in gives both artists the same album
    rel = db.releases()
    assert [(x["id"], x["title"], x["release_date"], x["state"]) for x in rel] == [
        ("dz:901", "Brand New", "2026-11-14", "new")]  # the 2019 one is too old, the December one not out yet
    db.set_release_state("dz:901", "dismissed")
    assert disc.release_radar()["found"] == 0 and db.releases() == []  # dismissed stays dismissed
    assert disc.status()["radar"]["last"]["artists"] == 2


# ------------------------------------------------------------------ full albums

def test_fetch_album_three_ways(env) -> None:
    mgr, db, disc, dz, synced = seeded(env)
    r = disc.fetch_album(album_id="dz:901")
    assert r["created"] and r["playlist_id"] == "album-dz-901" and r["name"] == "Artist 0 – Album 0 (2004)"
    songs = db.playlist_entries("album-dz-901")
    assert [s["track_number"] for s in songs] == [1, 2, 3, 4] and songs[0]["album"] == "Album 0"
    assert db.playlist("album-dz-901")["kind"] == "album" and synced[-1] == "album-dz-901"
    assert not disc.fetch_album(album_id="901")["created"]  # already there: synced again
    assert disc.fetch_album(song_id="dz:500")["playlist_id"] == "album-dz-77"
    assert disc.fetch_album(artist="Artist 0", album="Album 0")["playlist_id"] == "album-dz-77"  # the Deluxe Edition
    with pytest.raises(ValueError, match="doesn't have"):
        disc.fetch_album(album_id="404")
    with pytest.raises(ValueError, match="doesn't have"):
        disc.fetch_album(artist="Nobody", album="Nothing")


def test_album_playlists_sync(env) -> None:
    mgr, db, disc, dz, synced = seeded(env)
    disc.fetch_album(album_id="901")
    report = mgr.sync()
    assert report.playlists["album-dz-901"] == "local"
    assert all(s["status"] == "done" for s in db.playlist_entries("album-dz-901"))


# ------------------------------------------------------------------ web

def test_phase7_routes(env) -> None:
    mgr, db, disc, dz, synced = seeded(env)
    with TestClient(create_app(mgr, TOKEN, discovery=disc)) as c:
        ch = c.get(f"/api/playlists/{PID}/changes", headers=H).json()
        assert ch["changes"][0]["first"] and ch["changes"][0]["added"][0]["title"] == "Song 0"
        assert ch["never_forget"] is None
        r = c.post(f"/api/playlists/{PID}/never-forget", json={"on": True}, headers=H)
        assert r.status_code == 200 and r.json()["on"]
        assert c.get(f"/api/playlists/{PID}/changes", headers=H).json()["never_forget"]["id"] == f"nf-{PID}"

        r = c.post(f"/api/playlists/{PID}/sister-mix", json={"recipes": ["deep"], "size": 3}, headers=H)
        assert r.status_code == 202 and r.json()["started"]
        for _ in range(100):
            st = c.get("/api/discovery", headers=H).json()["status"]
            if not st["running"] and st["sister"]:
                break
            time.sleep(0.05)
        assert st["sister"]["created"] and st["recipes"]["deep"] == "Deep cuts"
        assert c.post(f"/api/playlists/{PID}/sister-mix", json={"recipes": ["x"]}, headers=H).status_code == 422

        mgr.set_discover_use(PID, True)
        assert c.post("/api/discovery/radar", headers=H).json()["started"]
        for _ in range(100):
            data = c.get("/api/discovery", headers=H).json()
            if not data["status"]["radar"]["running"] and data["releases"]:
                break
            time.sleep(0.05)
        assert data["releases"][0]["id"] == "dz:901"
        r = c.post("/api/discovery/releases/dz:901/fetch", headers=H)
        assert r.status_code == 200 and r.json()["playlist_id"] == "album-dz-901"
        assert db.release("dz:901")["state"] == "fetched"
        assert c.post("/api/discovery/releases/dz:nope/fetch", headers=H).status_code == 404

        r = c.post(f"/api/tracks/{IDS[0]}/album", headers=H)
        assert r.status_code == 200 and r.json()["playlist_id"] == "album-dz-77"  # by name: "Album 0"
        db.upsert_candidates([{"id": "dz:500", "artist": "Artist 0", "title": "Cand", "album": "Album 0",
                               "duration_ms": 200_000, "source": "deezer", "score": 1, "reason": "x"}])
        assert c.post("/api/discovery/candidates/dz:500/album", headers=H).json()["playlist_id"] == "album-dz-77"


def test_sister_mix_files_go_to_the_discovery_folder(env) -> None:
    mgr, db, disc, dz, synced = seeded(env)
    r = disc.sister_mix(PID, size=2)
    mgr.sync()
    rels = [s["file_path"] for s in db.playlist_entries(r["playlist_id"])]
    assert rels and all(x.startswith("Discovery/My Mix · sister mix A/") for x in rels)
