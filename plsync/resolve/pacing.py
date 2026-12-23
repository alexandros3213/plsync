"""Search pacing: be a good citizen on the Soulseek network.

Every search plsync starts (sync, manual search, upgrades, Discover) goes
through one shared :class:`SearchLimiter`:

* at most ``max_searches`` searches in any ``window_s`` seconds. The default,
  34 searches per 220 s, is the window slsk-batchdl uses to stay under the
  Soulseek server's search ban (a client that searches faster is kicked off
  for a while, and its searches are useless to everyone meanwhile);
* at least ``min_gap_s`` seconds between two searches, so a burst of songs
  with no results doesn't fire queries back to back.

The limiter is thread-safe: the sync thread and a manual search from the web
UI share it. Waiting can be cut short by a ``stop`` callback (the sync was
stopped), which raises :class:`PacingStopped`.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

DEFAULT_MAX_SEARCHES = 34
DEFAULT_WINDOW_S = 220.0
DEFAULT_MIN_GAP_S = 2.0
DEFAULT_QUERIES_PER_SONG = 6
WAIT_STEP_S = 1.0  # waits are sliced so a stop request is noticed quickly


class PacingStopped(RuntimeError):
    pass


def wait_needed(history: list[float] | deque[float], now: float, *, max_searches: int, window_s: float,
                min_gap_s: float) -> float:
    """Pure: seconds to wait before the next search may start (0 = now).
    ``history`` holds the start times of earlier searches, oldest first."""
    wait = 0.0
    if history and min_gap_s > 0:
        wait = max(wait, history[-1] + min_gap_s - now)
    if max_searches > 0 and window_s > 0:
        recent = [t for t in history if t > now - window_s]
        if len(recent) >= max_searches:
            # the oldest search inside the window must leave it first
            wait = max(wait, recent[len(recent) - max_searches] + window_s - now)
    return max(0.0, wait)


class SearchLimiter:
    def __init__(self, *, max_searches: int = DEFAULT_MAX_SEARCHES, window_s: float = DEFAULT_WINDOW_S,
                 min_gap_s: float = DEFAULT_MIN_GAP_S, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.max_searches = max_searches
        self.window_s = window_s
        self.min_gap_s = min_gap_s
        self._clock = clock
        self._sleep = sleep
        self._history: deque[float] = deque()
        self._lock = threading.Lock()
        self.total = 0
        self.waited_s = 0.0

    def configure(self, *, max_searches: int | None = None, window_s: float | None = None,
                  min_gap_s: float | None = None) -> None:
        with self._lock:
            if max_searches is not None:
                self.max_searches = max(0, int(max_searches))
            if window_s is not None:
                self.window_s = max(0.0, float(window_s))
            if min_gap_s is not None:
                self.min_gap_s = max(0.0, float(min_gap_s))

    def _prune(self, now: float) -> None:
        keep = max(self.window_s, self.min_gap_s)
        while self._history and self._history[0] <= now - keep:
            self._history.popleft()

    def acquire(self, *, stop: Callable[[], bool] | None = None,
                on_wait: Callable[[float], None] | None = None) -> float:
        """Block until a search may start, record it, return the seconds waited."""
        waited = 0.0
        told = False
        while True:
            with self._lock:
                now = self._clock()
                self._prune(now)
                wait = wait_needed(self._history, now, max_searches=self.max_searches,
                                   window_s=self.window_s, min_gap_s=self.min_gap_s)
                if wait <= 0:
                    self._history.append(now)
                    self.total += 1
                    self.waited_s += waited
                    return waited
            if stop is not None and stop():
                raise PacingStopped("stopped while waiting to search")
            if on_wait is not None and not told and wait >= 5:
                told = True
                try:
                    on_wait(wait)
                except Exception:  # noqa: BLE001 - reporting must never block a search
                    pass
            step = min(wait, WAIT_STEP_S)
            self._sleep(step)
            waited += step

    def status(self) -> dict[str, float | int]:
        with self._lock:
            now = self._clock()
            self._prune(now)
            recent = sum(1 for t in self._history if t > now - self.window_s)
            return {"recent": recent, "max": self.max_searches, "window_s": self.window_s,
                    "min_gap_s": self.min_gap_s, "total": self.total, "waited_s": round(self.waited_s, 1)}
