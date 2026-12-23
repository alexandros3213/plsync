"""Push the Soulseek login, entered in the plsync UI, into slskd.

Verified against slskd 0.25.1 (2026-11-19):

* ``/api/v0/options/yaml`` requires a *web session* (JWT from
  ``POST /api/v0/session``); API keys are rejected even with the
  administrator role;
* it only exists when slskd runs with ``remote_configuration: true``;
* ``GET`` returns the YAML as a JSON string, ``POST .../validate`` checks a
  candidate, ``PUT`` saves it;
* after a save slskd reconnects with the new login by itself **only if it was
  connected before**. One that booted without a login stays disconnected
  (state "None") until ``PUT /api/v0/server`` asks it to connect; seen on the
  Pi on 2026-11-19, where every search then failed with 409.

slskd keeps its own plaintext copy of the login in ``slskd.yml``. That can't
be avoided: slskd reads its credentials from no other place.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
import yaml

from plsync.config import SlskdConfig

log = logging.getLogger(__name__)


class SlskdConfigError(RuntimeError):
    pass


@dataclass
class PushResult:
    ok: bool
    state: str
    detail: str = ""


def set_soulseek_login(yaml_text: str, username: str, password: str) -> str:
    """Pure: return ``yaml_text`` with ``soulseek.username/password`` replaced,
    keeping every other key."""
    data: Any = yaml.safe_load(yaml_text) if yaml_text and yaml_text.strip() else {}
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise SlskdConfigError("slskd.yml is not a mapping")
    soulseek = data.get("soulseek")
    if not isinstance(soulseek, dict):
        soulseek = {}
    soulseek["username"] = username
    soulseek["password"] = password
    data["soulseek"] = soulseek
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


class SlskdConfigClient:
    def __init__(
        self,
        cfg: SlskdConfig,
        client: httpx.Client | None = None,
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cfg = cfg
        self._client = client or httpx.Client(base_url=f"{cfg.base_url}/api/v0", timeout=cfg.timeout_s)
        self._sleep = sleep

    def close(self) -> None:
        self._client.close()

    def _session_headers(self) -> dict[str, str]:
        if not (self.cfg.web_user and self.cfg.web_password):
            raise SlskdConfigError(
                "SLSKD_WEB_USER / SLSKD_WEB_PASSWORD are not set for the worker; "
                "slskd only accepts config changes from a logged-in web session")
        r = self._client.post("/session", json={"username": self.cfg.web_user,
                                                "password": self.cfg.web_password})
        if r.status_code != 200:
            raise SlskdConfigError(f"slskd web login failed (HTTP {r.status_code})")
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def server_state(self) -> dict[str, Any]:
        r = self._client.get("/server", headers={"X-API-Key": self.cfg.api_key})
        r.raise_for_status()
        return r.json()

    def _wait_logged_in(self, wait_s: float) -> tuple[bool, dict[str, Any]]:
        state: dict[str, Any] = {}
        for attempt in range(max(1, int(wait_s)) + 1):
            if attempt:
                self._sleep(1.0)
            try:
                state = self.server_state()
            except httpx.HTTPError:
                state = {}
            if state.get("isLoggedIn"):
                return True, state
        return False, state

    def connect(self, *, wait_s: float = 20.0, headers: dict[str, str] | None = None) -> PushResult:
        """Ask slskd to connect and log in with the login it already has."""
        state = self.server_state()
        if state.get("isLoggedIn"):
            return PushResult(True, str(state.get("state", "")), "logged in")
        if not (state.get("isConnecting") or state.get("isLoggingIn") or state.get("isTransitioning")):
            headers = headers or self._session_headers()
            r = self._client.put("/server", headers=headers)
            if r.status_code >= 400:
                raise SlskdConfigError(f"slskd refused to connect (HTTP {r.status_code}): {r.text.strip()[:200]}")
            log.info("asked slskd to connect to Soulseek")
        ok, state = self._wait_logged_in(wait_s)
        if ok:
            return PushResult(True, str(state.get("state", "")), "logged in")
        # Most often the network or the Soulseek server is down (slskd keeps
        # retrying by itself); a wrong login is the less likely cause.
        return PushResult(False, str(state.get("state", "unknown")),
                          "slskd could not reach or log in to the Soulseek server: check the Pi's "
                          "internet connection, or the Soulseek login under Settings > Credentials")

    def recover(self, *, settle_s: float = 30.0, wait_s: float = 30.0) -> PushResult:
        """slskd is not logged in to Soulseek: get it back (v4.2).

        Seen on a Pi (2026-11-22): slskd stayed in "Disconnecting" for nine
        hours and failed every search until it was restarted. So: give a state
        change ``settle_s`` to finish by itself; if slskd is still stuck between
        states, disconnect it (``DELETE /server``), then connect (``PUT /server``)
        and wait ``wait_s`` for the login. Needs slskd's web login."""
        state = self.server_state()
        if state.get("isLoggedIn"):
            return PushResult(True, str(state.get("state", "")), "logged in")
        moving = lambda st: bool(st.get("isTransitioning") or st.get("isConnecting") or st.get("isLoggingIn"))  # noqa: E731
        for _ in range(int(settle_s)):
            if not moving(state):
                break
            self._sleep(1.0)
            state = self.server_state()
            if state.get("isLoggedIn"):
                return PushResult(True, str(state.get("state", "")), "logged in")
        headers = self._session_headers()
        stuck = moving(state)
        if stuck:  # e.g. "Disconnecting" that never ends: finish the disconnect first
            log.warning("slskd seems stuck (state %s); disconnecting and reconnecting it", state.get("state"))
            self._client.delete("/server", headers=headers)
            for _ in range(10):
                self._sleep(1.0)
                state = self.server_state()
                if not moving(state):
                    break
        r = self._client.put("/server", headers=headers)
        if r.status_code >= 400 and not moving(self.server_state()):
            raise SlskdConfigError(f"slskd refused to connect (HTTP {r.status_code}): {r.text.strip()[:200]}")
        ok, state = self._wait_logged_in(wait_s)
        if ok:
            log.info("slskd %s Soulseek", "recovered and logged in to" if stuck else "reconnected to")
            return PushResult(True, str(state.get("state", "")), "recovered" if stuck else "reconnected")
        return PushResult(False, str(state.get("state", "unknown")),
                          f"slskd did not log in to Soulseek (state: {state.get('state') or 'unknown'})")

    def push_login(self, username: str, password: str, *, wait_s: float = 20.0) -> PushResult:
        headers = self._session_headers()
        g = self._client.get("/options/yaml", headers=headers)
        if g.status_code == 404:
            raise SlskdConfigError("slskd remote configuration is off (remote_configuration: true)")
        if g.status_code != 200:
            raise SlskdConfigError(f"could not read slskd.yml (HTTP {g.status_code})")
        current = g.json() if "json" in (g.headers.get("content-type") or "") else g.text
        updated = set_soulseek_login(current or "", username, password)

        v = self._client.post("/options/yaml/validate", headers=headers, json=updated)
        if v.status_code != 200 or v.text.strip():
            raise SlskdConfigError(f"slskd rejected the new config: {v.text.strip()[:200]}")
        p = self._client.put("/options/yaml", headers=headers, json=updated)
        if p.status_code not in (200, 204):
            raise SlskdConfigError(f"could not save slskd.yml (HTTP {p.status_code})")
        log.info("Soulseek login pushed to slskd for user %s", username)

        # A connected slskd reconnects by itself; a never-connected one must be asked.
        ok, state = self._wait_logged_in(min(wait_s, 5.0))
        if ok:
            return PushResult(True, str(state.get("state", "")), "logged in")
        return self.connect(wait_s=wait_s, headers=headers)
