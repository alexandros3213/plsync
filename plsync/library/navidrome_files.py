"""What only Navidrome's own API tells (the one its web page uses): which file a
playlist comes from, and where a song's file really is.

The Subsonic API has no playlist paths, and it makes a song's path up from the
tags unless "Report Real Path" is on for the player. This uses the Navidrome
login from Credentials (an admin sees every playlist). When Navidrome can't be
asked, the answers are empty and plsync goes by names.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Iterable
from typing import Any

import httpx

from plsync.config import NavidromeConfig

log = logging.getLogger(__name__)

TIMEOUT_S = 5.0        # an app is waiting for the answer
PAUSE_S = 30.0         # after a failure, leave Navidrome alone for a while (it limits logins)
SONGS_PER_CALL = 100
_SONG_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class NavidromeFiles:
    def __init__(self, cfg: Callable[[], NavidromeConfig], client: httpx.Client | None = None) -> None:
        self._cfg = cfg
        self._client = client or httpx.Client(timeout=TIMEOUT_S)
        self._lock = threading.Lock()
        self._login: tuple[str, str, str] | None = None  # the login the token belongs to
        self._token = ""
        self._paused_until = 0.0

    def close(self) -> None:
        self._client.close()

    def playlists(self) -> list[dict[str, Any]]:
        """Playlists with id, name, path (its file as Navidrome sees it; "" when
        it was made in an app) and synced (its songs come from that file)."""
        return [{"id": str(p["id"]), "name": str(p.get("name") or ""),
                 "path": str(p.get("path") or "").replace("\\", "/"), "synced": bool(p.get("sync"))}
                for p in self._get("playlist") if p.get("id")]

    def song_paths(self, ids: Iterable[str]) -> dict[str, str]:
        """Navidrome's song id -> the path of its file, as Navidrome sees it."""
        ids = [i for i in dict.fromkeys(ids) if _SONG_ID.fullmatch(i)]
        out: dict[str, str] = {}
        for n in range(0, len(ids), SONGS_PER_CALL):
            some = ids[n:n + SONGS_PER_CALL]
            for s in self._get("song", [("_start", "0"), ("_end", str(len(some))), *(("id", i) for i in some)]):
                path = str(s.get("path") or "")
                if path and s.get("id"):
                    out[str(s["id"])] = path if path.startswith("/") else f"{s.get('libraryPath') or ''}/{path}"
        return out

    def _get(self, what: str, params: list[tuple[str, str]] | None = None) -> list[dict[str, Any]]:
        cfg = self._cfg()
        if not cfg.enabled or time.monotonic() < self._paused_until:
            return []
        login = (cfg.base_url, cfg.username, cfg.password)

        def ask() -> httpx.Response:
            return self._client.get(f"{cfg.base_url}/api/{what}", params=params or [],
                                    headers={"X-ND-Authorization": f"Bearer {self._token}"})
        with self._lock:
            try:
                answer = ask() if self._token and self._login == login else None
                if answer is None or answer.status_code == 401:  # no token yet, or it is too old
                    r = self._client.post(f"{cfg.base_url}/auth/login",
                                          json={"username": cfg.username, "password": cfg.password})
                    r.raise_for_status()
                    self._token, self._login = str(r.json()["token"]), login
                    answer = ask()
                answer.raise_for_status()
                return [row for row in answer.json() if isinstance(row, dict)]
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                self._paused_until = time.monotonic() + PAUSE_S
                log.info("Navidrome's own API can't be used now, going by names: %s", exc)
                return []
