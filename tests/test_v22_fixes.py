"""Fixes after the v2.1 rollout on the Pi (2026-11-19):

* slskd booted without a login stayed disconnected; every search got 409 and
  each run crashed before the playlist files were written;
* accepting review items did not update the .m3u8;
* installed files had their cover stripped, so Navidrome showed an unrelated
  album's cover for them;
* slskd's per-album folders piled up empty in staging/complete.
"""

from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from mutagen.flac import FLAC
from mutagen.id3 import ID3

from conftest import make_flac, make_mp3
from plsync.config import Settings
from plsync.ingest.spotify import parse_embed_next_data, parse_track_page
from plsync.models import Track
from plsync.resolve.slskd_client import AudioInfo, Candidate, ResolvedFile
from plsync.sync.db import SCHEMA_VERSION, StateDB
from plsync.sync.manager import SyncManager
from plsync.tagging.artwork import CoverCache, flac_picture, read_pictures
from plsync.tagging.normalize import retag_in_place, write_tags
from test_library_index import tagged_flac
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200 + b"\xff\xd9"
OTHER_JPEG = b"\xff\xd8\xff\xe1" + b"\x01" * 120 + b"\xff\xd9"
COVER = "https://i.scdn.co/image/abc"


class FakeCovers:
    def __init__(self) -> None:
        self.asked: list[str | None] = []

    def get(self, url: str | None) -> bytes | None:
        self.asked.append(url)
        return JPEG if url == COVER else None


class AlbumDirResolver(FakeResolver):
    """Stages like slskd: one folder per remote album."""

    def resolve(self, track: Track, on_status=None, **_opts) -> ResolvedFile:
        self.calls.append(track.spotify_id)
        folder = self.staging / f"Remote Album {track.spotify_id[:4]}"
        folder.mkdir(parents=True, exist_ok=True)
        path = make_flac(folder / "01.flac", 10)
        cand = Candidate("u", "f", 1, "flac", None, False, 10, True, 0, 0, 100, 100)
        return ResolvedFile(path, cand, AudioInfo("flac", 10.0, None, False))


@pytest.fixture
def env(settings: Settings, tmp_path: Path):
    db = StateDB(settings.sync.db_path)
    scraper = FakeScraper()
    resolver = AlbumDirResolver(settings.slskd.staging_dir)
    ready = {"ok": True}
    covers = FakeCovers()
    mgr = SyncManager(settings, db, scraper, resolver,
                      slskd_ready=lambda: (ready["ok"], "slskd is not logged in to Soulseek"),
                      cover_cache=covers)  # type: ignore[arg-type]
    mgr.add_playlist(PID)
    yield mgr, db, scraper, resolver, settings, ready, covers
    db.close()


def m3u(settings: Settings) -> str:
    return (settings.sync.music_dir / "My Mix.m3u8").read_text(encoding="utf-8")


# ---------------------------------------------------------------- slskd not logged in

def test_disconnected_slskd_defers_downloads_without_spending_attempts(env) -> None:
    mgr, db, scraper, resolver, settings, ready, _ = env
    tagged_flac(settings.sync.music_dir / "XENITEMENA" / "Song 1.flac", "Song 1", "Artist 1", 10)
    ready["ok"] = False
    scraper.set([tr(0), tr(1)])
    report = mgr.sync()  # no crash
    assert resolver.calls == [] and report.slskd_error
    row = db.track_row(IDS[0])
    assert row["status"] == "pending" and row["attempts"] == 0
    events = {e["spotify_id"]: e for e in db.run_events(report.run_id)}
    assert events[IDS[0]]["outcome"] == "deferred" and "not logged in" in events[IDS[0]]["reason"]
    # the owned track is still playable through the playlist file
    assert "XENITEMENA/Song 1.flac" in m3u(settings)
    ready["ok"] = True
    assert mgr.sync().downloaded == 1


def test_crash_during_downloads_still_writes_the_playlist(env) -> None:
    mgr, db, scraper, resolver, settings, *_ = env
    tagged_flac(settings.sync.music_dir / "XENITEMENA" / "Song 1.flac", "Song 1", "Artist 1", 10)

    def boom(track, on_status=None, **_o):
        raise KeyError("unexpected")
    resolver.resolve = boom  # type: ignore[method-assign]
    scraper.set([tr(0), tr(1)])
    with pytest.raises(KeyError):
        mgr.sync()
    assert "XENITEMENA/Song 1.flac" in m3u(settings)


def test_http_error_from_slskd_fails_one_track_not_the_run(env) -> None:
    mgr, db, scraper, resolver, settings, *_ = env
    real = resolver.resolve

    def flaky(track, on_status=None, **_o):
        if track.spotify_id == IDS[0]:
            raise httpx.HTTPStatusError("409", request=httpx.Request("POST", "http://x"),
                                        response=httpx.Response(409))
        return real(track, on_status)
    resolver.resolve = flaky  # type: ignore[method-assign]
    scraper.set([tr(0), tr(2)])
    report = mgr.sync()
    assert report.failed == 1 and report.downloaded == 1


# ---------------------------------------------------------------- review -> m3u8

def test_review_decisions_rewrite_the_playlist(env) -> None:
    mgr, db, scraper, resolver, settings, ready, _ = env
    tagged_flac(settings.sync.music_dir / "XENITEMENA" / "Song 1.flac", "Song 1", "Artist 1", 10)
    scraper.set([tr(1)])
    mgr.sync()
    (settings.sync.music_dir / "My Mix.m3u8").unlink()
    assert mgr.owned_decision(IDS[1], "accept")
    assert "XENITEMENA/Song 1.flac" in m3u(settings)
    db.update_track(IDS[1], owned_review=1)
    (settings.sync.music_dir / "My Mix.m3u8").unlink()
    assert mgr.accept_all_owned() == 1
    assert "XENITEMENA/Song 1.flac" in m3u(settings)
    assert mgr.owned_decision(IDS[1], "download")
    assert "XENITEMENA/Song 1.flac" not in m3u(settings)  # until the download lands


# ---------------------------------------------------------------- cover art

def test_download_gets_the_spotify_cover(env) -> None:
    mgr, db, scraper, resolver, settings, _, covers = env
    scraper.set([tr(0, cover_url=COVER)])
    mgr.sync()
    row = db.track_row(IDS[0])
    pics = FLAC(settings.sync.music_dir / row["file_path"]).pictures
    assert [p.data for p in pics] == [JPEG] and pics[0].type == 3
    assert row["art_embedded"] == 1


def test_without_a_spotify_cover_the_source_cover_is_kept(tmp_path: Path) -> None:
    t = tr(0)
    f = make_flac(tmp_path / "a.flac", 3)
    audio = FLAC(f)
    audio.add_picture(flac_picture(OTHER_JPEG))
    audio.save()
    write_tags(f, t)
    assert [p.data for p in FLAC(f).pictures] == [OTHER_JPEG]
    write_tags(f, t, JPEG)  # a Spotify cover replaces it
    assert [p.data for p in FLAC(f).pictures] == [JPEG]

    m = make_mp3(tmp_path / "b.mp3", 3)
    write_tags(m, t, OTHER_JPEG)
    write_tags(m, replace(t, title="Renamed"))  # retag without a cover keeps it
    assert [f.data for f in ID3(m).getall("APIC")] == [OTHER_JPEG]
    assert read_pictures(m)[0][0] == OTHER_JPEG


def test_retag_in_place_is_atomic_and_adds_cover(tmp_path: Path) -> None:
    f = make_flac(tmp_path / "a.flac", 3)
    write_tags(f, tr(0))
    retag_in_place(f, tr(0), JPEG)
    assert FLAC(f).pictures[0].data == JPEG
    assert [p.name for p in tmp_path.iterdir()] == ["a.flac"]


def test_artwork_backfill_for_files_installed_before(env) -> None:
    mgr, db, scraper, resolver, settings, _, covers = env
    scraper.set([tr(0)])
    mgr.sync()  # no cover known yet
    row = db.track_row(IDS[0])
    path = settings.sync.music_dir / row["file_path"]
    assert FLAC(path).pictures == [] and row["art_embedded"] == 0
    db.update_track(IDS[0], cover_url=COVER)  # learned by enrichment
    report = mgr.sync()
    assert report.artwork == 1 and FLAC(path).pictures[0].data == JPEG
    assert db.track_row(IDS[0])["art_embedded"] == 1
    assert mgr.sync().artwork == 0


def test_owned_files_never_get_a_cover(env) -> None:
    mgr, db, scraper, resolver, settings, *_ = env
    mine = tagged_flac(settings.sync.music_dir / "XENITEMENA" / "Song 1.flac", "Song 1", "Artist 1", 10)
    before = mine.read_bytes()
    scraper.set([tr(1, cover_url=COVER)])
    mgr.sync()
    db.update_track(IDS[1], cover_url=COVER)
    mgr.sync()
    assert mine.read_bytes() == before


def test_cover_cache_only_fetches_spotify_images_once(tmp_path: Path) -> None:
    hits: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        hits.append(str(req.url))
        return httpx.Response(200, content=JPEG)
    cache = CoverCache(tmp_path / "covers", httpx.Client(transport=httpx.MockTransport(handler)))
    assert cache.get(COVER) == JPEG and cache.get(COVER) == JPEG and len(hits) == 1
    assert cache.get("https://evil.example/x.jpg") is None and cache.get(None) is None
    assert len(hits) == 1

    bad = CoverCache(tmp_path / "c2", httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, content=b"<html>"))))
    assert bad.get(COVER) is None


def test_spotify_cover_and_preview_parsing() -> None:
    data = {"props": {"pageProps": {"state": {"data": {"entity": {
        "type": "playlist", "name": "Mix",
        "coverArt": {"sources": [{"url": "https://i.scdn.co/image/small", "width": 60},
                                 {"url": "https://i.scdn.co/image/big", "width": 640}]},
        "trackList": [
            {"uri": "spotify:track:" + "a" * 22, "title": "T", "subtitle": "A", "duration": 1000,
             "audioPreview": {"url": "https://p.scdn.co/mp3-preview/xyz"}},
            {"uri": "spotify:track:" + "b" * 22, "title": "U", "subtitle": "B", "duration": 1000,
             "audioPreview": {"url": "https://evil.example/x.mp3"}},
        ]}}}}}}
    parsed = parse_embed_next_data(data)
    assert parsed.image_url == "https://i.scdn.co/image/big"
    assert parsed.tracks[0].preview_url == "https://p.scdn.co/mp3-preview/xyz"
    assert parsed.tracks[1].preview_url is None
    html = ('<html><head><meta property="og:title" content="T"/>'
            '<meta property="og:image" content="https://i.scdn.co/image/cov"/></head></html>')
    assert parse_track_page(html).image_url == "https://i.scdn.co/image/cov"


# ---------------------------------------------------------------- staging cleanup

def test_empty_staging_folders_are_removed(env) -> None:
    mgr, db, scraper, resolver, settings, *_ = env
    staging = settings.slskd.staging_dir
    old = staging / "Old Album"
    old.mkdir(parents=True)
    os.utime(old, (time.time() - 3600, time.time() - 3600))
    fresh = staging / "Just Created"
    fresh.mkdir()
    busy = staging / "Has File"
    busy.mkdir()
    (busy / "x.flac").write_bytes(b"x")
    os.utime(busy, (time.time() - 3600, time.time() - 3600))
    scraper.set([tr(0)])
    mgr.sync()
    left = {p.name for p in staging.iterdir()}
    assert "Old Album" not in left and f"Remote Album {IDS[0][:4]}" not in left
    assert {"Just Created", "Has File"} <= left and staging.is_dir()


# ---------------------------------------------------------------- migration

def test_v21_database_upgrades_to_v22(tmp_path: Path) -> None:
    path = tmp_path / "state.db"
    db = StateDB(path)
    db.close()
    con = sqlite3.connect(path)  # make it look like a v2.1 database
    con.execute("PRAGMA user_version = 1")
    con.commit()
    con.close()
    db = StateDB(path)
    assert db.schema_version == SCHEMA_VERSION >= 2
    cols = {r[1] for r in db.query("PRAGMA table_info(tracks)")}
    assert {"cover_url", "preview_url", "art_embedded"} <= cols
    assert "image_url" in {r[1] for r in db.query("PRAGMA table_info(playlists)")}
    db.close()
