"""Diff / safety logic and an end-to-end sync with fake scraper + resolver."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from conftest import make_flac, with_sync
from plsync.config import Settings
from plsync.ingest.spotify import ScrapeError
from plsync.models import ScrapeResult, Track
from plsync.resolve.scoring import Candidate
from plsync.resolve.slskd_client import AudioInfo, ResolvedFile, ResolveError
from plsync.sync.db import StateDB
from plsync.sync.m3u import M3UEntry, render_m3u, write_atomic
from plsync.sync.manager import SyncBusy, SyncManager, check_removals, m3u_filename, retry_at

PID = "37i9dQZF1DXcBWIGoYBM5M"
IDS = [f"{c}" * 22 for c in "ABCDEFGHIJ"]


def tr(i: int, **kw: object) -> Track:
    base = dict(spotify_id=IDS[i], artists=(f"Artist {i}",), title=f"Song {i}", album=f"Album {i}",
                duration_ms=10_000, position=i, track_number=i + 1)
    base.update(kw)
    return Track(**base)  # type: ignore[arg-type]


# ------------------------------------------------------------ pure diff logic

def test_check_removals_basic() -> None:
    c = check_removals(["a", "b", "c", "d"], ["a", "b", "c", "e"], 0.30)
    assert c.removed == ["d"] and c.added == ["e"] and c.fraction == 0.25 and c.allowed


def test_check_removals_over_threshold() -> None:
    c = check_removals(["a", "b", "c"], ["a"], 0.30)
    assert not c.allowed and c.fraction == pytest.approx(2 / 3)


def test_check_removals_first_sync_and_empty() -> None:
    assert check_removals([], ["a"], 0.3).allowed
    assert not check_removals(["a"], [], 0.3).allowed


def test_check_removals_reorder_is_not_removal() -> None:
    c = check_removals(["a", "b", "c"], ["c", "a", "b"], 0.0)
    assert c.allowed and not c.removed and not c.added


def test_check_removals_duplicates() -> None:
    c = check_removals(["a", "a", "b"], ["a", "b"], 0.0)
    assert c.allowed


def test_retry_backoff_and_cap() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    assert retry_at(1, 30, now) == "2026-01-01T00:30:00+00:00"
    assert retry_at(3, 30, now) == "2026-01-01T02:00:00+00:00"
    assert retry_at(50, 30, now) == "2026-01-08T00:00:00+00:00"


def test_m3u_render_and_relative_paths() -> None:
    entries = [M3UEntry(214, "Rick Astley - Never", "Rick Astley/Album/01 - Never.flac")]
    assert render_m3u(entries) == (
        "#EXTM3U\n#EXTINF:214,Rick Astley - Never\nRick Astley/Album/01 - Never.flac\n")
    assert render_m3u(entries, "playlists").splitlines()[-1] == "../Rick Astley/Album/01 - Never.flac"


def test_m3u_filename_collision() -> None:
    assert m3u_filename("My: List", PID, set()) == "My_ List.m3u8"
    assert m3u_filename("Mix", PID, {"Mix.m3u8"}) == f"Mix [{PID[:8]}].m3u8"


def test_write_atomic_leaves_no_temp(tmp_path: Path) -> None:
    p = tmp_path / "x.m3u8"
    write_atomic(p, "#EXTM3U\n")
    write_atomic(p, "#EXTM3U\nnew\n")
    assert p.read_text() == "#EXTM3U\nnew\n"
    assert [f.name for f in tmp_path.iterdir()] == ["x.m3u8"]


# ------------------------------------------------------------ fakes

class FakeScraper:
    def __init__(self) -> None:
        self.result: ScrapeResult | Exception = ScrapeError("not set")
        self.enrich_calls = 0

    def set(self, tracks: list[Track], *, complete: bool = True, name: str = "My Mix") -> None:
        tracks = [replace(t, position=i) for i, t in enumerate(tracks)]
        self.result = ScrapeResult(PID, name, tracks, "embed", len(tracks) if complete else 999, complete)

    def scrape(self, playlist: str) -> ScrapeResult:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def enrich_track(self, track: Track) -> Track:
        self.enrich_calls += 1
        return track


class FakeResolver:
    def __init__(self, staging: Path) -> None:
        self.staging = staging
        self.fail: set[str] = set()
        self.calls: list[str] = []

    def resolve(self, track: Track, on_status=None, **_opts) -> ResolvedFile:
        self.calls.append(track.spotify_id)
        if on_status:
            on_status("searching", None)
        if track.spotify_id in self.fail:
            raise ResolveError("nothing found")
        self.staging.mkdir(parents=True, exist_ok=True)
        path = make_flac(self.staging / f"{track.spotify_id}.flac", 10)
        cand = Candidate("u", "f", 1, "flac", None, False, 10, True, 0, 0, 100, 100)
        return ResolvedFile(path, cand, AudioInfo("flac", 10.0, None, False))


@pytest.fixture
def env(settings: Settings, tmp_path: Path):
    db = StateDB(settings.sync.db_path)
    scraper = FakeScraper()
    resolver = FakeResolver(tmp_path / "staging")
    scans: list[bool] = []
    mgr = SyncManager(settings, db, scraper, resolver, trigger_scan=lambda: scans.append(True) or True)
    mgr.add_playlist(PID)
    yield mgr, db, scraper, resolver, settings
    db.close()


def music_files(settings: Settings) -> set[str]:
    root = settings.sync.music_dir
    return {p.relative_to(root).as_posix() for p in root.rglob("*.flac")}


# ------------------------------------------------------------ end-to-end

def test_first_sync_downloads_tags_and_writes_m3u(env) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0), tr(1), tr(2)])
    report = mgr.sync()
    assert report.downloaded == 3 and report.playlists[PID] == "ok" and report.scan_triggered
    assert music_files(settings) == {f"Artist {i}/Album {i}/0{i + 1} - Song {i}.flac" for i in range(3)}
    m3u = (settings.sync.music_dir / "My Mix.m3u8").read_text(encoding="utf-8").splitlines()
    assert m3u[0] == "#EXTM3U"
    assert m3u[1] == "#EXTINF:10,Artist 0 - Song 0"
    assert m3u[2] == "Artist 0/Album 0/01 - Song 0.flac"
    assert len(m3u) == 7
    assert db.status_counts() == {"done": 3}


def test_second_sync_is_noop(env) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0), tr(1)])
    mgr.sync()
    resolver.calls.clear()
    report = mgr.sync()
    assert resolver.calls == [] and report.downloaded == 0


def test_m3u_follows_playlist_order(env) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0), tr(1), tr(2)])
    mgr.sync()
    scraper.set([tr(2), tr(0), tr(1)])
    mgr.sync()
    lines = (settings.sync.music_dir / "My Mix.m3u8").read_text().splitlines()
    assert [l.split("/")[0] for l in lines[2::2]] == ["Artist 2", "Artist 0", "Artist 1"]


def test_incomplete_scrape_changes_nothing(env) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0), tr(1), tr(2)])
    mgr.sync()
    before = music_files(settings)
    mgr.settings = settings  # allow_partial is False by default
    scraper.set([tr(0)], complete=False)
    report = mgr.sync()
    assert report.playlists[PID] == "incomplete"
    assert db.membership(PID) == IDS[:3]
    assert music_files(settings) == before
    assert "incomplete" in db.playlist(PID)["last_error"]


def test_partial_allowed_only_adds(env, settings: Settings) -> None:
    mgr, db, scraper, resolver, _ = env
    scraper.set([tr(0), tr(1), tr(2)])
    mgr.sync()
    mgr.settings = replace(settings, spotify=replace(settings.spotify, allow_partial=True))
    mgr.cfg = replace(mgr.settings.sync, delete_removed=True)
    scraper.set([tr(0), tr(3)], complete=False)
    report = mgr.sync()
    assert report.playlists[PID] == "partial"
    assert db.membership(PID) == [IDS[0], IDS[3], IDS[1], IDS[2]]
    assert report.removed_files == 0 and len(music_files(settings)) == 4


def test_failed_scrape_changes_nothing(env) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0), tr(1)])
    mgr.sync()
    scraper.result = ScrapeError("spotify changed")
    report = mgr.sync()
    assert report.playlists[PID] == "scrape_failed"
    assert db.membership(PID) == IDS[:2] and len(music_files(settings)) == 2


def test_removal_threshold_aborts_then_force_applies(env, settings: Settings) -> None:
    mgr, db, scraper, resolver, _ = env
    mgr.cfg = with_sync(settings, delete_removed=True).sync
    scraper.set([tr(i) for i in range(5)])
    mgr.sync()
    scraper.set([tr(0), tr(1)])  # 60% removed
    report = mgr.sync()
    assert report.playlists[PID] == "aborted_threshold" and report.removed_files == 0
    assert len(music_files(settings)) == 5
    report = mgr.sync(force=True)
    assert report.playlists[PID] == "ok" and report.removed_files == 3
    assert music_files(settings) == {"Artist 0/Album 0/01 - Song 0.flac", "Artist 1/Album 1/02 - Song 1.flac"}
    # emptied artist folders are pruned
    assert not (settings.sync.music_dir / "Artist 4").exists()


def test_removed_tracks_kept_on_disk_without_flag(env) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(i) for i in range(4)])
    mgr.sync()
    scraper.set([tr(0), tr(1), tr(2)])  # 25% removal: under threshold
    report = mgr.sync()
    assert report.removed_files == 0 and len(music_files(settings)) == 4
    assert db.track_row(IDS[3])["status"] == "removed"
    # not in the m3u any more
    assert "Song 3" not in (settings.sync.music_dir / "My Mix.m3u8").read_text()


def test_track_shared_by_two_playlists_is_not_deleted(env, settings: Settings) -> None:
    mgr, db, scraper, resolver, _ = env
    mgr.cfg = with_sync(settings, delete_removed=True).sync
    other = "1" * 22
    db.add_playlist(other, "u")
    db.apply_scrape(other, [tr(3)], keep_missing=False)
    scraper.set([tr(i) for i in range(4)])
    mgr.sync(playlist_id=PID)
    scraper.set([tr(0), tr(1), tr(2)])
    mgr.sync(playlist_id=PID)
    assert db.track_row(IDS[3])["status"] == "done"
    assert "Artist 3/Album 3/04 - Song 3.flac" in music_files(settings)


def test_failed_track_retries_with_cap(env, settings: Settings) -> None:
    mgr, db, scraper, resolver, _ = env
    mgr.cfg = with_sync(settings, retry_base_minutes=0, max_attempts=2).sync
    resolver.fail = {IDS[1]}
    scraper.set([tr(0), tr(1)])
    mgr.sync()
    row = db.track_row(IDS[1])
    assert row["status"] == "failed" and row["attempts"] == 1 and "nothing found" in row["last_error"]
    mgr.sync()
    assert db.track_row(IDS[1])["attempts"] == 2
    resolver.calls.clear()
    mgr.sync()
    assert IDS[1] not in resolver.calls  # cap reached


def test_backoff_delays_retry(env) -> None:
    mgr, db, scraper, resolver, settings = env
    resolver.fail = {IDS[0]}
    scraper.set([tr(0)])
    mgr.sync()
    resolver.calls.clear()
    mgr.sync()
    assert resolver.calls == []  # next attempt is 30 min away


def test_missing_file_is_redownloaded(env) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0)])
    mgr.sync()
    path = settings.sync.music_dir / db.track_row(IDS[0])["file_path"]
    path.unlink()
    report = mgr.sync()
    assert report.downloaded == 1 and path.is_file()


def test_metadata_change_relocates_file(env) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0, album=None, track_number=None)])
    mgr.sync()
    assert music_files(settings) == {"Artist 0/Unknown Album/00 - Song 0.flac"}
    db.update_track(IDS[0], album="Real Album", track_number=4)
    report = mgr.sync()
    assert report.relocated == 1
    assert music_files(settings) == {"Artist 0/Real Album/04 - Song 0.flac"}
    assert "Real Album/04 - Song 0.flac" in (settings.sync.music_dir / "My Mix.m3u8").read_text()


def test_playlist_rename_replaces_m3u(env) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0)], name="Old Name")
    mgr.sync()
    scraper.set([tr(0)], name="New Name")
    mgr.sync()
    names = sorted(p.name for p in settings.sync.music_dir.glob("*.m3u8"))
    assert names == ["New Name.m3u8"]


def test_remove_playlist_deletes_m3u_and_orphans_tracks(env) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0)])
    mgr.sync()
    assert mgr.remove_playlist(PID)
    assert not list(settings.sync.music_dir.glob("*.m3u8"))
    mgr.sync()
    assert db.track_row(IDS[0])["status"] == "removed"
    assert len(music_files(settings)) == 1  # DELETE_REMOVED is false


def test_crash_recovery_resets_in_flight(env) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0)])
    db.apply_scrape(PID, [tr(0)], keep_missing=False)
    db.update_track(IDS[0], status="downloading")
    assert db.reset_in_flight() == 1
    assert db.track_row(IDS[0])["status"] == "pending"


def test_concurrent_sync_is_rejected(env) -> None:
    mgr, *_ = env
    mgr._lock.acquire()
    try:
        with pytest.raises(SyncBusy):
            mgr.sync(blocking=False)
    finally:
        mgr._lock.release()


def test_never_deletes_outside_library(env, settings: Settings, tmp_path: Path) -> None:
    mgr, db, scraper, resolver, _ = env
    mgr.cfg = with_sync(settings, delete_removed=True, max_removal_fraction=1.0).sync
    outside = tmp_path / "precious.flac"
    make_flac(outside, 1)
    scraper.set([tr(0)])
    mgr.sync()
    db.update_track(IDS[0], file_path="../precious.flac")
    scraper.set([], complete=True)
    mgr.sync(force=True)
    assert outside.exists()
