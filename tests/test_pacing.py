"""Search pacing (vision 9 item 4): be kind to the Soulseek network."""

from __future__ import annotations

import threading

import pytest

from plsync.config import MatchConfig, SlskdConfig
from plsync.models import Track
from plsync.resolve.pacing import PacingStopped, SearchLimiter, wait_needed
from plsync.resolve.slskd_client import Resolver, ResolveError


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0
        self.slept = 0.0

    def clock(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.now += s
        self.slept += s


def test_wait_needed_gap_and_window():
    assert wait_needed([], 10.0, max_searches=3, window_s=60, min_gap_s=2) == 0
    assert wait_needed([9.0], 10.0, max_searches=3, window_s=60, min_gap_s=2) == pytest.approx(1.0)
    # three searches in the window: wait until the oldest leaves it
    assert wait_needed([0.0, 5.0, 8.0], 10.0, max_searches=3, window_s=60, min_gap_s=0) == pytest.approx(50.0)
    # older searches outside the window don't count
    assert wait_needed([-100.0, 5.0, 8.0], 10.0, max_searches=3, window_s=60, min_gap_s=0) == 0


def test_limiter_never_exceeds_the_window():
    t = FakeTime()
    lim = SearchLimiter(max_searches=34, window_s=220, min_gap_s=0, clock=t.clock, sleep=t.sleep)
    starts = []
    for _ in range(100):
        lim.acquire()
        starts.append(t.now)
    for i, s in enumerate(starts):
        inside = [x for x in starts if s <= x < s + 220]
        assert len(inside) <= 34, f"window at search {i} had {len(inside)} searches"
    assert lim.total == 100
    assert t.slept > 0


def test_limiter_gap_between_searches():
    t = FakeTime()
    lim = SearchLimiter(max_searches=0, window_s=0, min_gap_s=3, clock=t.clock, sleep=t.sleep)
    lim.acquire()
    first = t.now
    lim.acquire()
    assert t.now - first >= 3


def test_limiter_stop_interrupts_the_wait():
    t = FakeTime()
    lim = SearchLimiter(max_searches=1, window_s=600, min_gap_s=0, clock=t.clock, sleep=t.sleep)
    lim.acquire()
    calls = []
    with pytest.raises(PacingStopped):
        lim.acquire(stop=lambda: len(calls) > 2 or calls.append(1) or False)


def test_limiter_tells_about_long_waits_once():
    t = FakeTime()
    lim = SearchLimiter(max_searches=1, window_s=60, min_gap_s=0, clock=t.clock, sleep=t.sleep)
    lim.acquire()
    told = []
    lim.acquire(on_wait=told.append)
    assert len(told) == 1 and told[0] == pytest.approx(60)


def test_limiter_is_thread_safe():
    lim = SearchLimiter(max_searches=0, window_s=0, min_gap_s=0)
    threads = [threading.Thread(target=lambda: [lim.acquire() for _ in range(50)]) for _ in range(4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert lim.total == 200


class CountingApi:
    def __init__(self) -> None:
        self.searches: list[str] = []

    def start_search(self, text: str) -> str:
        self.searches.append(text)
        return str(len(self.searches))

    def get_search(self, sid: str) -> dict:
        return {"isComplete": True}

    def get_responses(self, sid: str) -> list:
        return []

    def delete_search(self, sid: str) -> None:
        pass


def test_resolver_caps_queries_per_song_and_waits_its_turn():
    t = FakeTime()
    api = CountingApi()
    lim = SearchLimiter(clock=t.clock, sleep=t.sleep)
    cfg = SlskdConfig(queries_per_song=2, searches_per_window=34, search_window_s=220, search_gap_s=1.5)
    r = Resolver(api, cfg, MatchConfig(), sleep=t.sleep, clock=t.clock, limiter=lim)
    track = Track("x", ("Some Artist feat. Other",), "A Song (Remastered 2011)", "Album", 200_000, 0)
    assert r.find_candidates(track, variants=True) == []
    assert len(api.searches) == 2
    assert lim.min_gap_s == 1.5  # the resolver passes its settings on
    assert t.slept >= 1.5


def test_resolver_stop_while_pacing_cancels():
    t = FakeTime()
    api = CountingApi()
    lim = SearchLimiter(max_searches=1, window_s=600, min_gap_s=0, clock=t.clock, sleep=t.sleep)
    cfg = SlskdConfig(searches_per_window=1, search_window_s=600, search_gap_s=0)
    r = Resolver(api, cfg, MatchConfig(), sleep=t.sleep, clock=t.clock, limiter=lim)
    r.search("first")
    r.stop_level = lambda: 1
    with pytest.raises(ResolveError):
        r.search("second")
    assert api.searches == ["first"]
