"""Phase 3 + metadata: MusicBrainz matching and enrichment, MusicBrainz tags,
Discovery (seeds, similar artists, songs, batches), paused playlists, routes."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from mutagen.flac import FLAC
from mutagen.id3 import ID3

from conftest import make_flac, make_mp3
from plsync.config import Settings
from plsync.discovery.engine import PICKS_ID, Clients, Discovery, batch_name, blend_seeds, normalise
from plsync.discovery.sources import ArtistSignal, Recording, SimilarArtist
from plsync.metadata.musicbrainz import MBMatch, MusicBrainz, MusicBrainzError, build_queries, pick
from plsync.models import Track
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.tagging.normalize import library_relpath, write_tags
from plsync.web.app import create_app
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

FIX = Path(__file__).parent / "fixtures" / "apis"
TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


# ------------------------------------------------------------------ MusicBrainz: matching

def test_pick_prefers_the_album_spotify_names_over_a_compilation() -> None:
    recs = json.loads((FIX / "mb_recording_search.json").read_text(encoding="utf-8"))["recordings"]
    t = Track("x" * 22, ("Red Hot Chili Peppers",), "Scar Tissue", "Californication (Deluxe Edition)", 215906, 0)
    m = pick(t, recs, 3.0)
    assert m is not None and m.album == "Californication" and m.track_number == 3 and m.year == 1999
    assert m.cover_url and m.cover_url.startswith("https://coverartarchive.org/release/")
    # without an album hint the original album still beats "Greatest Hits"
    m2 = pick(replace(t, album=None), recs, 3.0)
    assert m2 is not None and "Greatest" not in (m2.album or "")


def test_pick_rejects_other_songs_and_live_versions() -> None:
    rec = {"id": "r", "title": "Scar Tissue", "length": 216000, "score": 100, "disambiguation": "live",
           "artist-credit": [{"name": "Red Hot Chili Peppers", "artist": {"id": "a"}}], "releases": []}
    t = Track("x" * 22, ("Red Hot Chili Peppers",), "Scar Tissue", None, 215906, 0)
    assert pick(t, [{**rec, "title": "Otherside"}], 3.0) is None
    assert pick(t, [{**rec, "length": 300000}], 3.0) is None
    studio = {**rec, "id": "s", "disambiguation": ""}
    assert pick(t, [rec, studio], 3.0).recording_id == "s"


def test_queries_name_the_album_first_and_filter_live() -> None:
    t = Track("x" * 22, ("Yes",), "Owner of a Lonely Heart", "90125 (Deluxe Version)", 268506, 0)
    q = build_queries(t, 3.0)
    assert 'release:"90125"' in q[0] and "dur:[" in q[0]
    assert "NOT secondarytype:live" in q[1] and "dur:" not in q[-1]


def test_client_backs_off_on_503_and_keeps_one_request_per_second() -> None:
    calls: list[float] = []
    clock = [0.0]
    answers = [503, 200]

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(clock[0])
        code = answers.pop(0) if answers else 200
        return httpx.Response(code, json={"recordings": []} if code == 200 else {})

    def sleep(s: float) -> None:
        clock[0] += s
    mb = MusicBrainz(client=httpx.Client(transport=httpx.MockTransport(handler)),
                     sleep=sleep, clock=lambda: clock[0])
    assert mb.search_recordings("x") == []
    mb.search_recordings("y")
    assert len(calls) == 3 and all(b - a >= 1.1 for a, b in zip(calls, calls[1:]))
    with pytest.raises(MusicBrainzError):
        MusicBrainz(client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
                    sleep=sleep, clock=lambda: clock[0]).search_recordings("z")


# ------------------------------------------------------------------ MusicBrainz: in the sync

class FakeMB:
    def __init__(self, matches: dict[str, MBMatch | None], fail: bool = False) -> None:
        self.matches, self.fail, self.asked = matches, fail, []

    def lookup(self, track: Track, tolerance_s: float = 3.0) -> MBMatch | None:
        self.asked.append(track.spotify_id)
        if self.fail:
            raise MusicBrainzError("down")
        return self.matches.get(track.spotify_id)

    def close(self) -> None:
        pass


MATCH = MBMatch("rec-1", "Song 0", ("art-1",), "rel-1", "rg-1", "Real Album", "Artist 0", 7, 2, 1999)


@pytest.fixture
def env(settings: Settings, tmp_path: Path):
    db = StateDB(settings.sync.db_path)
    scraper, resolver = FakeScraper(), FakeResolver(tmp_path / "staging")
    mb = FakeMB({IDS[0]: MATCH})
    mgr = SyncManager(settings, db, scraper, resolver, metadata_factory=lambda s: mb)
    mgr.add_playlist(PID)
    mgr.db.set_discover_use(PID, True)  # new playlists start switched off
    yield mgr, db, scraper, resolver, settings, mb
    db.close()


def test_musicbrainz_metadata_goes_into_tags_and_path(env) -> None:
    mgr, db, scraper, resolver, settings, mb = env
    scraper.set([tr(0), tr(1)])
    mgr.sync()
    row = db.track_row(IDS[0])
    assert row["album"] == "Real Album" and row["track_number"] == 7 and row["year"] == 1999
    assert row["meta_source"] == "musicbrainz" and row["mb_checked"]
    assert row["file_path"] == "Artist 0/Real Album/07 - Song 0.flac"
    tags = FLAC(settings.sync.music_dir / row["file_path"])
    assert tags["DATE"] == ["1999"] and tags["DISCNUMBER"] == ["2"]
    assert tags["MUSICBRAINZ_TRACKID"] == ["rec-1"] and tags["MUSICBRAINZ_ALBUMID"] == ["rel-1"]
    # unknown to MusicBrainz: Spotify's data stays, and it isn't asked twice
    row1 = db.track_row(IDS[1])
    assert row1["album"] == "Album 1" and row1["mb_checked"] and row1["meta_source"] == "spotify"
    mgr.sync()
    assert mb.asked.count(IDS[1]) == 1


def test_files_downloaded_before_get_musicbrainz_tags_and_move(env) -> None:
    mgr, db, scraper, resolver, settings, mb = env
    mgr.metadata_factory = None  # first sync without MusicBrainz
    scraper.set([tr(0)])
    mgr.sync()
    old = settings.sync.music_dir / db.track_row(IDS[0])["file_path"]
    assert old.exists() and "MUSICBRAINZ_TRACKID" not in FLAC(old)
    mgr.metadata_factory = lambda s: mb
    mgr.sync()
    row = db.track_row(IDS[0])
    new = settings.sync.music_dir / row["file_path"]
    assert not old.exists() and new.exists() and row["retag"] == 0
    assert FLAC(new)["MUSICBRAINZ_TRACKID"] == ["rec-1"]


def test_metadata_source_choices(env) -> None:
    mgr, db, scraper, resolver, settings, mb = env
    mgr.settings = replace(settings, sources=replace(settings.sources, metadata_source="spotify"))
    mgr.settings_provider = None
    scraper.set([tr(0)])
    mgr.sync()
    assert mb.asked == []
    mgr.settings = replace(settings, sources=replace(settings.sources, metadata_source="musicbrainz_only"))
    calls = scraper.enrich_calls
    db.reset_metadata()
    mgr.sync()
    assert mb.asked == [IDS[0]] and scraper.enrich_calls == calls  # Spotify pages not used


def test_musicbrainz_outage_leaves_tracks_for_the_next_sync(env) -> None:
    mgr, db, scraper, resolver, settings, mb = env
    mb.fail = True
    scraper.set([tr(0), tr(1), tr(2), tr(3)])
    mgr.sync()
    assert len(mb.asked) == 3  # stops after three failures in a row
    assert all(db.track_row(i)["mb_checked"] is None for i in IDS[:4])


def test_musicbrainz_tags_in_mp3_and_discovery_ids(tmp_path: Path) -> None:
    t = replace(tr(0), year=2001, album_artist="Various", mb_recording_id="r1", mb_release_id="rl",
                mb_artist_ids=("a1", "a2"), disc_number=1)
    m = make_mp3(tmp_path / "a.mp3", 3)
    write_tags(m, t)
    tags = ID3(m)
    assert tags.getall("UFID")[0].data == b"r1" and str(tags["TDRC"]) == "2001"
    assert tags["TXXX:MusicBrainz Artist Id"].text == ["a1", "a2"] and str(tags["TPE2"]) == "Various"
    f = make_flac(tmp_path / "d.flac", 3)
    write_tags(f, replace(tr(0), spotify_id="dz:123"))
    assert "SPOTIFY_TRACK_ID" not in FLAC(f)
    write_tags(f, t, mb_ids=False)
    assert "MUSICBRAINZ_TRACKID" not in FLAC(f)


# ------------------------------------------------------------------ Discovery

class FakeDeezer:
    def __init__(self) -> None:
        self.related_calls: list[str] = []

    def find_artist(self, name: str):
        return (hash(name) % 1000, name)

    def related(self, artist_id):
        self.related_calls.append(artist_id)
        return [SimilarArtist("Similar One", "11", 1.0), SimilarArtist("Similar Two", "12", 0.5),
                SimilarArtist("Blocked Band", "13", 0.9)]

    def top_tracks(self, artist_id):
        name = {"11": "Similar One", "12": "Similar Two", "13": "Blocked Band"}.get(str(artist_id), f"A{artist_id}")
        return [Recording(f"dz:{artist_id}{i}", title, name, str(artist_id), "LP", 200_000, 1 - i / 10,
                          cover_url="https://cdn-images.dzcdn.net/x.jpg", preview_ref=f"deezer:{artist_id}{i}")
                for i, title in enumerate(["Hit", "Hit (Live)", "Deep Cut", "Third"])]

    def close(self) -> None:
        pass


def discovery_env(settings: Settings, db: StateDB, clock=lambda: datetime(2026, 6, 3, tzinfo=UTC)):
    s = replace(settings, recommendations=replace(settings.recommendations, enabled=True, batch_size=3,
                                                  candidates_shown=10, max_per_artist=2))
    synced: list[str] = []
    d = Discovery(db, lambda: s, clients=lambda st: Clients(deezer=FakeDeezer()),
                  on_new_playlist=synced.append, clock=clock)
    return d, s, synced


def test_seed_blending_and_names() -> None:
    pl = normalise([ArtistSignal("A", None, 4, "x"), ArtistSignal("B", None, 1, "y")])
    li = normalise([ArtistSignal("B", None, 10, "played"), ArtistSignal("C", None, 5, "played")])
    assert [s.name for s in blend_seeds(pl, li, 0.0, 5)] == ["A", "B"]
    assert [s.name for s in blend_seeds(pl, li, 1.0, 5)] == ["B", "C"]
    assert [s.name for s in blend_seeds({}, li, 0.0, 5)] == ["B", "C"]  # empty side ignored
    day = datetime(2026, 6, 3, tzinfo=UTC)
    assert batch_name("YYYY-MM-DD · Discovery A", day, []) == "2026-06-03 · Discovery A"
    assert batch_name("YYYY-MM-DD · Discovery A", day, ["2026-06-03 · Discovery A"]) == "2026-06-03 · Discovery B"
    assert batch_name("YYYY Month A", day, ["2026 June A"]) == "2026 June B"


def test_discovery_suggests_new_songs_and_makes_a_playlist(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    db.add_playlist(PID, "u")
    db.set_discover_use(PID, True)  # new playlists start switched off
    db.apply_scrape(PID, [tr(0), tr(1, artists=("Artist 0",))], keep_missing=False)
    # the user already has "Similar One - Hit"
    db.apply_scrape(PID, [tr(0), tr(1, artists=("Artist 0",)),
                          tr(2, artists=("Similar One",), title="Hit")], keep_missing=False)
    d, s, synced = discovery_env(settings, db)
    db.block_artist("blocked band", "Blocked Band")
    r = d.generate()
    cands = db.candidates()
    titles = {(c["artist"], c["title"]) for c in cands}
    assert r["found"] == len(cands) > 0
    assert ("Similar One", "Hit") not in titles            # already in a playlist
    assert not any("Live" in t for _, t in titles)          # variants skipped
    assert not any(a == "Blocked Band" for a, _ in titles)  # blocked
    assert all(sum(1 for a, _ in titles if a == artist) <= 2 for artist, _ in titles)
    assert all(c["reason"] for c in cands)

    db.set_candidate_state(cands[-1]["id"], "picked")
    out = d.build_batch()
    entries = db.playlist_entries(out["playlist_id"])
    assert out["created"] and len(entries) == 3 and synced == [out["playlist_id"]]
    assert entries[0]["spotify_id"] == cands[-1]["id"]  # picked first
    assert db.playlist(out["playlist_id"])["kind"] == "discovery"
    assert db.candidate(cands[-1]["id"])["state"] == "delivered"
    d.generate()  # delivered songs are not suggested again
    assert cands[-1]["id"] not in {c["id"] for c in db.candidates()}
    db.close()


def test_discovery_schedule_and_get_now(settings: Settings) -> None:
    db = StateDB(settings.sync.db_path)
    db.add_playlist(PID, "u")
    db.set_discover_use(PID, True)  # new playlists start switched off
    db.apply_scrape(PID, [tr(0)], keep_missing=False)
    now = [datetime.now(UTC)]  # batch timestamps come from the database clock
    d, s, synced = discovery_env(settings, db, clock=lambda: now[0])
    assert d.due()
    made = d.maybe_run()
    assert made and synced == []  # the scheduled sync that follows downloads it
    assert not d.due()
    now[0] += timedelta(days=13)
    assert not d.due()
    now[0] += timedelta(days=2)
    assert d.due()
    cid = db.candidates()[0]["id"]
    assert d.download_now(cid)["done"] and synced == [PICKS_ID]
    assert [e["spotify_id"] for e in db.playlist_entries(PICKS_ID)] == [cid]
    db.close()


def test_discovery_without_seeds_explains_itself(settings: Settings) -> None:
    db = StateDB(settings.sync.db_path)
    d, s, _ = discovery_env(settings, db)
    r = d.generate()
    assert r["found"] == 0 and "add a playlist" in r["message"]
    db.close()


def test_discovery_playlists_sync_into_their_folder_and_are_not_scraped(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    scraper, resolver = FakeScraper(), FakeResolver(tmp_path / "staging")
    mgr = SyncManager(settings, db, scraper, resolver)
    db.add_local_playlist("discovery-x", "2026-06-03 · Discovery A", "discovery")
    db.set_membership("discovery-x", [Track("dz:1", ("New Artist",), "New Song", "LP", 10_000, 0)])
    scraper.result = RuntimeError("must not be scraped")
    report = mgr.sync()
    row = db.track_row("dz:1")
    assert report.playlists["discovery-x"] == "local"
    assert row["status"] == "done" and row["file_path"] == "Discovery/2026-06-03 · Discovery A/New Artist - New Song.flac"
    assert (settings.sync.music_dir / "2026-06-03 · Discovery A.m3u8").exists()
    db.close()


def test_paused_playlist_is_not_read_but_keeps_its_songs(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    scraper, resolver = FakeScraper(), FakeResolver(tmp_path / "staging")
    mgr = SyncManager(settings, db, scraper, resolver)
    mgr.add_playlist(PID)
    mgr.db.set_discover_use(PID, True)  # new playlists start switched off
    scraper.set([tr(0), tr(1)])
    mgr.sync()
    assert mgr.set_paused(PID, True)
    scraper.set([], complete=True)  # would remove everything
    report = mgr.sync()
    assert report.playlists[PID] == "paused" and len(db.membership(PID)) == 2
    scraper.set([tr(0), tr(1), tr(2)])
    assert mgr.sync(playlist_id=PID).playlists[PID] == "ok"  # a manual sync of it still reads it
    assert len(db.membership(PID)) == 3
    db.close()


def test_layout_for_discovery_paths() -> None:
    t = Track("dz:1", ("A/B",), "T?", None, 1, 0)
    assert str(library_relpath(t, "mp3", "discovery", "2026 June A")) == "Discovery/2026 June A/A_B - T_.mp3"


# ------------------------------------------------------------------ web

def test_discovery_and_playlist_routes(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    mgr.add_playlist(PID)
    mgr.db.set_discover_use(PID, True)  # new playlists start switched off
    db.apply_scrape(PID, [tr(0)], keep_missing=False)
    d, s, synced = discovery_env(settings, db)
    with TestClient(create_app(mgr, TOKEN, discovery=d)) as c:
        assert c.post("/api/discovery/generate", headers=H).status_code == 202
        for _ in range(100):
            if not d.state["running"] and d.state["last"]:
                break
            time.sleep(0.02)
        page = c.get("/api/discovery", headers=H).json()
        assert page["status"]["enabled"] and page["candidates"]
        cid = page["candidates"][0]["id"]
        assert c.post(f"/api/discovery/candidates/{cid}/pick", headers=H).json()["done"]
        assert c.post(f"/api/discovery/candidates/{cid}/explode", headers=H).status_code == 422
        assert c.post(f"/api/discovery/candidates/{cid}/block", headers=H).json()["done"]
        assert c.get("/api/discovery", headers=H).json()["blocked"]
        assert c.post("/api/discovery/batch", headers=H).json()["created"]
        assert c.post(f"/api/playlists/{PID}/pause", json={"paused": True}, headers=H).json()["paused"]
        assert c.post("/api/playlists/nope/pause", json={"paused": True}, headers=H).status_code == 404
        assert "looked up again" in c.post("/api/metadata/refresh", headers=H).json()["message"]
        att = c.get("/api/attention", headers=H).json()
        assert "policy" in att and "playlists" in att
    db.close()
