"""Phase A (vision3 items 1, 4, 5): structured progress events from the
resolver, the per-run queue, the idle "next up" view and its endpoint."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from plsync.config import MatchConfig, Settings, SlskdConfig
from plsync.resolve.scoring import Candidate
from plsync.resolve.slskd_client import Resolver
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.web.app import create_app
from test_slskd_client import TRACK, Clock, make_resolver, response
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


def test_resolver_reports_search_and_candidate(tmp_path: Path) -> None:
    resolver, api, staging = make_resolver(
        tmp_path, [response("good", "Music\\Rick Astley\\01 Never Gonna Give You Up.flac")], {})
    events: list[dict[str, Any]] = []
    resolver.on_event = events.append
    resolver.resolve(TRACK)
    kinds = [e["type"] for e in events]
    assert kinds[:3] == ["search", "search_result", "candidate"]
    assert events[0]["index"] == 1 and events[0]["of"] >= 1
    assert events[1]["peers"] == 1 and events[1]["files"] == 1 and events[1]["passed"] == 1
    assert events[2]["peer"] == "good" and events[2]["file"] == "01 Never Gonna Give You Up.flac"


class SlowApi:
    """A transfer that is queued, then in progress, then done."""

    def __init__(self) -> None:
        self.calls = 0

    def user_downloads(self, username: str) -> list[dict[str, Any]]:
        self.calls += 1
        states = [("Queued, Remotely", 0, None), ("InProgress", 400, 200.0), ("Completed, Succeeded", 1000, 0)]
        state, done, speed = states[min(self.calls - 1, 2)]
        # SlskdApi.user_downloads already flattens slskd's {directories: [{files}]} shape
        return [{"id": "x", "filename": "a\\b.flac", "state": state, "size": 1000,
                 "bytesTransferred": done, "averageSpeed": speed,
                 "bytesRemaining": 1000 - done, "placeInQueue": 3 if done == 0 else None}]

    def cancel(self, *a: Any, **k: Any) -> None:
        pass


def test_transfer_events_compute_time_left() -> None:
    clock = Clock()
    r = Resolver(SlowApi(), SlskdConfig(transfer_poll_interval_s=1), MatchConfig(),  # type: ignore[arg-type]
                 sleep=clock.sleep, clock=clock)
    events: list[dict[str, Any]] = []
    r.on_event = events.append
    cand = Candidate("peer", "a\\b.flac", 1000, "flac", None, False, 10, True, 0, 0, 100, 100)
    r.wait_for_transfer(cand)
    transfers = [e for e in events if e["type"] == "transfer"]
    assert transfers[0]["queue"] == 3 and transfers[0]["percent"] == 0.0
    assert transfers[1]["percent"] == 40.0 and transfers[1]["speed"] == 200 and transfers[1]["eta_s"] == 3


def test_event_handler_errors_never_break_a_download(tmp_path: Path) -> None:
    resolver, *_ = make_resolver(
        tmp_path, [response("good", "Music\\Rick Astley\\01 Never Gonna Give You Up.flac")], {})

    def broken(ev: dict[str, Any]) -> None:
        raise ValueError("ui bug")
    resolver.on_event = broken
    assert resolver.resolve(TRACK).path.is_file()


class EventResolver(FakeResolver):
    """FakeResolver that also emits progress like the real one."""

    on_event = None

    def resolve(self, track, on_status=None, **opts):
        if self.on_event:
            self.on_event({"type": "search", "query": track.title, "index": 1, "of": 2})
            self.on_event({"type": "search_result", "query": track.title, "index": 1, "of": 2,
                           "peers": 4, "files": 9, "passed": 2})
            self.on_event({"type": "candidate", "peer": "p", "file": "f.flac", "size": 10,
                           "quality": "flac 16-bit/44.1 kHz", "attempt": 1, "of": 2,
                           "queue_length": 0, "free_slot": True})
            self.on_event({"type": "transfer", "state": "InProgress", "percent": 50.0, "speed": 5,
                           "eta_s": 1, "queue": None, "bytes": 5, "size": 10, "peer": "p"})
        return super().resolve(track, on_status, **opts)


def test_queue_tracks_each_song_of_the_run(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    scraper, resolver = FakeScraper(), EventResolver(tmp_path / "staging")
    resolver.fail.add(IDS[1])
    mgr = SyncManager(settings, db, scraper, resolver)
    mgr.add_playlist(PID)
    seen: list[dict[str, Any]] = []
    real = mgr._on_resolver_event

    def spy(ev: dict[str, Any]) -> None:
        real(ev)
        seen.append(dict(mgr.progress["download"]))
    resolver.on_event = None
    scraper.set([tr(0), tr(1)])
    mgr._wire_events = lambda: setattr(resolver, "on_event", spy)  # type: ignore[method-assign]
    mgr.sync()
    states = {e["id"]: e for e in mgr.queue}
    assert states[IDS[0]]["state"] == "done" and states[IDS[0]]["percent"] == 100.0
    assert states[IDS[0]]["detail"] == "from u" and states[IDS[0]]["quality"]
    assert states[IDS[1]]["state"] == "failed" and states[IDS[1]]["attempts"] == 1
    assert states[IDS[1]]["detail"] is None and "nothing found" in states[IDS[1]]["reason"]
    assert seen[-1]["percent"] == 50.0 and seen[-1]["peer"] == "p" and seen[1]["passed"] == 2
    assert mgr.progress["download"] is None  # cleared after each song
    db.close()


def test_idle_queue_shows_what_the_next_run_will_try(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    scraper, resolver = FakeScraper(), FakeResolver(tmp_path / "staging")
    resolver.fail.update({IDS[0], IDS[1]})
    mgr = SyncManager(settings, db, scraper, resolver)
    mgr.add_playlist(PID)
    scraper.set([tr(0), tr(1), tr(2)])
    mgr.sync()
    db.update_track(IDS[1], attempts=settings.sync.max_attempts)
    view = mgr.queue_view()
    states = {i["id"]: i["state"] for i in view["items"]}
    assert view["running"] is False and states == {IDS[0]: "later", IDS[1]: "gave_up"}
    assert {e["id"] for e in view["last_run"]} == {IDS[0], IDS[1], IDS[2]}
    with TestClient(create_app(mgr, TOKEN)) as c:
        body = c.get("/api/sync/queue", headers=H).json()
        assert body["running"] is False and len(body["items"]) == 2
        assert c.get("/api/sync/progress", headers=H).json()["running"] is False
    db.close()
