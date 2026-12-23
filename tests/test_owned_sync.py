"""Owned-check, run logs and the safety rules around files the user owns."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from conftest import with_sync
from plsync.config import Settings
from plsync.library.match import LibraryItem
from plsync.resolve.slskd_client import ResolveError
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager, derive_outcome
from test_library_index import tagged_flac
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr


def with_library(settings: Settings, **kw: object) -> Settings:
    return replace(settings, library=replace(settings.library, **kw))


@pytest.fixture
def owned_env(settings: Settings, tmp_path: Path):
    music = settings.sync.music_dir
    # The user's own files, from before plsync (e.g. the old XENITEMENA/ folder).
    mine = tagged_flac(music / "XENITEMENA" / "Song 1.flac", "Song 1", "Artist 1", 10)
    db = StateDB(settings.sync.db_path)
    scraper, resolver = FakeScraper(), FakeResolver(tmp_path / "staging")
    mgr = SyncManager(settings, db, scraper, resolver)
    mgr.add_playlist(PID)
    yield mgr, db, scraper, resolver, settings, mine
    db.close()


def test_owned_file_is_used_not_downloaded(owned_env) -> None:
    mgr, db, scraper, resolver, settings, mine = owned_env
    scraper.set([tr(0), tr(1), tr(2)])
    report = mgr.sync()
    assert report.owned == 1 and report.downloaded == 2
    assert IDS[1] not in resolver.calls
    row = db.track_row(IDS[1])
    assert row["status"] == "owned" and row["file_path"] == "XENITEMENA/Song 1.flac"
    assert row["managed"] == 0 and row["owned_review"] == 1
    m3u = (settings.sync.music_dir / "My Mix.m3u8").read_text(encoding="utf-8")
    assert "XENITEMENA/Song 1.flac" in m3u  # playable right away
    assert [r["spotify_id"] for r in db.review_queue()] == [IDS[1]]


def test_owned_file_never_touched(owned_env) -> None:
    mgr, db, scraper, resolver, settings, mine = owned_env
    before = mine.read_bytes()
    mgr.cfg = with_sync(settings, delete_removed=True, max_removal_fraction=1.0).sync
    scraper.set([tr(1, album="New Album", title="Song 1")])
    mgr.sync()
    db.update_track(IDS[1], album="Changed Album")  # metadata change must not relocate it
    mgr.sync()
    assert mine.read_bytes() == before and mine.exists()
    scraper.set([], complete=True)  # track leaves every playlist, deletions on
    mgr.sync(force=True)
    assert mine.exists() and mine.read_bytes() == before
    assert db.track_row(IDS[1])["status"] == "removed"
    # ... and when it comes back it is owned again, not re-downloaded
    scraper.set([tr(1, title="Song 1")])
    mgr.sync(force=True)
    assert db.track_row(IDS[1])["status"] == "owned" and IDS[1] not in resolver.calls


def test_download_again_never_overwrites_the_owned_file(owned_env, tmp_path: Path) -> None:
    mgr, db, scraper, resolver, settings, mine = owned_env
    # The owned file sits exactly where plsync would install the download.
    path = settings.sync.music_dir / "Artist 1" / "Album 1" / "02 - Song 1.flac"
    tagged_flac(path, "Song 1", "Artist 1", 10)
    mine.unlink()
    original = path.read_bytes()
    scraper.set([tr(1)])
    mgr.sync()
    assert db.track_row(IDS[1])["status"] == "owned"
    assert mgr.owned_decision(IDS[1], "download")
    mgr.sync()
    row = db.track_row(IDS[1])
    assert row["status"] == "done" and row["managed"] == 1
    assert row["file_path"] != "Artist 1/Album 1/02 - Song 1.flac"  # disambiguated
    assert path.read_bytes() == original


def test_accept_and_accept_all(owned_env) -> None:
    mgr, db, scraper, *_ = owned_env
    scraper.set([tr(1)])
    mgr.sync()
    assert mgr.owned_decision(IDS[1], "accept") and db.review_queue() == []
    assert mgr.owned_decision(IDS[0], "accept") is False  # not owned
    with pytest.raises(ValueError):
        mgr.owned_decision(IDS[1], "explode")


def test_use_silently_and_always_download(owned_env) -> None:
    mgr, db, scraper, resolver, settings, _ = owned_env
    mgr.settings = with_library(settings, owned_action="use_silently")
    scraper.set([tr(1)])
    mgr.sync()
    assert db.track_row(IDS[1])["owned_review"] == 0
    db2_settings = with_library(settings, owned_action="always_download")
    mgr.settings = db2_settings
    db.update_track(IDS[1], status="pending", file_path=None, managed=1)
    mgr.sync()
    assert db.track_row(IDS[1])["status"] == "done" and IDS[1] in resolver.calls


def test_owned_check_off(owned_env) -> None:
    mgr, db, scraper, resolver, settings, _ = owned_env
    mgr.settings = with_library(settings, owned_check=False)
    scraper.set([tr(1)])
    mgr.sync()
    assert db.track_row(IDS[1])["status"] == "done"


def test_failed_track_is_rescued_by_owned_check(owned_env) -> None:
    mgr, db, scraper, resolver, settings, mine = owned_env
    mine.rename(mine.with_name("tmp.bin"))  # not there during the first sync
    resolver.fail = {IDS[1]}
    scraper.set([tr(1)])
    mgr.sync()
    assert db.track_row(IDS[1])["status"] == "failed"
    mine.with_name("tmp.bin").rename(mine)  # the user copies the file in
    mgr.sync()
    assert db.track_row(IDS[1])["status"] == "owned"


def test_missing_owned_file_requeues(owned_env) -> None:
    mgr, db, scraper, resolver, settings, mine = owned_env
    scraper.set([tr(1)])
    mgr.sync()
    mine.unlink()
    mgr.sync()
    row = db.track_row(IDS[1])
    assert row["status"] == "done" and row["managed"] == 1 and IDS[1] in resolver.calls


def test_navidrome_source(owned_env) -> None:
    mgr, db, scraper, resolver, settings, mine = owned_env

    class FakeNavidrome:
        def __init__(self) -> None:
            self.queries: list[str] = []

        def candidates(self, track):
            self.queries.append(track.title)
            return [LibraryItem("XENITEMENA/Song 1.flac", ("Artist 1",), "Song 1", None, 10_000)]

    nd = FakeNavidrome()
    mgr.owned_source_factory = lambda s: nd
    mgr.settings = with_library(settings, owned_source="navidrome")
    scraper.set([tr(1)])
    mgr.sync()
    assert nd.queries == ["Song 1"] and db.track_row(IDS[1])["status"] == "owned"


def test_broken_navidrome_does_not_block_downloads(owned_env) -> None:
    mgr, db, scraper, resolver, settings, _ = owned_env

    class Broken:
        def candidates(self, track):
            raise RuntimeError("navidrome down")

    mgr.owned_source_factory = lambda s: Broken()
    mgr.settings = with_library(settings, owned_source="navidrome")
    scraper.set([tr(0)])
    assert mgr.sync().downloaded == 1


# ---- run logs -----------------------------------------------------------------

def test_run_log_records_every_track_with_reason(owned_env) -> None:
    mgr, db, scraper, resolver, settings, _ = owned_env
    resolver.fail = {IDS[2]}
    scraper.set([tr(0), tr(1), tr(2)])
    report = mgr.sync()
    events = {e["spotify_id"]: e for e in db.run_events(report.run_id, PID)}
    assert events[IDS[0]]["outcome"] == "downloaded" and "from u" in events[IDS[0]]["reason"]
    assert events[IDS[1]]["outcome"] == "owned" and "XENITEMENA/Song 1.flac" in events[IDS[1]]["reason"]
    assert events[IDS[2]]["outcome"] == "failed"  # FakeResolver raises kind=transfer
    assert db.run(report.run_id)["status"] == "ok"

    scraper.set([tr(0), tr(1)])  # IDS[2] removed (1/3 is over the 30% threshold, so force)
    report2 = mgr.sync(force=True)
    ev2 = {e["spotify_id"]: e["outcome"] for e in db.run_events(report2.run_id, PID)}
    assert ev2 == {IDS[0]: "unchanged", IDS[1]: "owned", IDS[2]: "removed"}


@pytest.mark.parametrize("kind,outcome", [("not_found", "not_found"), ("mismatch", "mismatch"), ("transfer", "failed")])
def test_resolve_error_kind_becomes_outcome(owned_env, kind: str, outcome: str) -> None:
    mgr, db, scraper, resolver, *_ = owned_env

    class Picky:
        calls: list[str] = []

        def resolve(self, track, on_status=None, **_opts):
            raise ResolveError("nope", kind=kind)

    mgr.resolver = Picky()
    scraper.set([tr(0)])
    report = mgr.sync()
    assert db.run_events(report.run_id)[0]["outcome"] == outcome


def test_settings_provider_is_applied_per_run(owned_env) -> None:
    mgr, db, scraper, resolver, settings, _ = owned_env
    calls = []
    mgr.settings_provider = lambda: calls.append(1) or with_library(settings, owned_check=False)
    scraper.set([tr(1)])
    mgr.sync()
    assert calls and db.track_row(IDS[1])["status"] == "done"


def test_derive_outcome_for_untouched_tracks() -> None:
    base = {"status": "failed", "attempts": 5, "last_error": "x", "next_attempt_at": None, "file_path": None}
    assert derive_outcome(base, 5)[0] == "failed"
    assert derive_outcome({**base, "attempts": 1}, 5)[0] == "deferred"
    assert derive_outcome({**base, "status": "done"}, 5)[0] == "unchanged"
    assert derive_outcome({**base, "status": "pending"}, 5)[0] == "deferred"


def test_progress_is_reset_after_sync(owned_env) -> None:
    mgr, db, scraper, *_ = owned_env
    scraper.set([tr(0)])
    mgr.sync()
    assert mgr.progress["running"] is False and mgr.busy is False
