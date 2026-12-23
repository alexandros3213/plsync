"""Does each stored login actually work?

Each check makes the smallest real request the service offers:

* **Soulseek**: is slskd logged in to the Soulseek server (``GET /api/v0/server``)?
  The Soulseek login itself is set in slskd (v4.1), not in plsync.
* **slskd**: does slskd answer with the API key, and can plsync write to the
  folder slskd downloads into (mounted at ``STAGING_DIR``)?
* **Navidrome**: Subsonic ``ping`` with the stored login (error 40 = wrong login).
* **ListenBrainz**: ``GET /1/validate-token`` with the user token.
* **Last.fm**: ``user.getInfo`` for the stored username with the API key.

Results are saved (``credential_checks`` table) when a login is saved, every time
plsync uses it for real (``record``), and when the user presses *Test*.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from plsync import __version__
from plsync.config import Settings
from plsync.sync.db import StateDB
from plsync.sync.navidrome import subsonic_auth_params

log = logging.getLogger(__name__)

SERVICES = ("soulseek", "navidrome", "listenbrainz", "lastfm", "acoustid", "slskd")


class CredentialChecker:
    def __init__(
        self,
        db: StateDB,
        settings_provider: Callable[[], Settings],
        secrets: Callable[[str], tuple[str | None, str | None]],
        *,
        slskd_state: Callable[[], dict[str, Any]] | None = None,
        client: httpx.Client | None = None,
        on_broken: Callable[[str, str], None] | None = None,
        staging_dir: Callable[[], Path] | None = None,
        slskd_web: Callable[[], tuple[str, str]] | None = None,
    ) -> None:
        self.slskd_web = slskd_web  # slskd's web login (optional), for the slskd test
        self.staging_dir = staging_dir  # where slskd's downloads appear for plsync
        self.db = db
        self.settings_provider = settings_provider
        self.secrets = secrets  # service -> (username, secret) from the vault
        self.slskd_state = slskd_state
        self._client = client
        self.on_broken = on_broken  # (service, message) when a working login stops working

    def record(self, service: str, ok: bool, message: str) -> None:
        """Store a result; called by the code that just used the login."""
        try:
            before = self.db.credential_checks().get(service)
            self.db.set_credential_check(service, ok, message)
        except Exception:  # noqa: BLE001 - bookkeeping must never break a sync
            log.debug("could not record credential check", exc_info=True)
            return
        if not ok and before and before["ok"] and self.on_broken is not None:
            try:
                self.on_broken(service, message)
            except Exception:  # noqa: BLE001
                log.debug("login-broken callback failed", exc_info=True)

    def status(self) -> dict[str, dict[str, Any]]:
        return self.db.credential_checks()

    def _http(self) -> httpx.Client:
        return self._client or httpx.Client(timeout=15, headers={"User-Agent": f"plsync/{__version__} (self-hosted playlist sync)"})

    def check(self, service: str) -> dict[str, Any]:
        if service not in SERVICES:
            raise ValueError(f"unknown service {service!r}")
        user, secret = self.secrets(service)
        if not (user and secret) and service != "soulseek":
            ok, msg = False, "not set"
        else:
            try:
                ok, msg = getattr(self, f"_check_{service}")(user or "", secret or "")
            except httpx.HTTPError as exc:
                ok, msg = False, f"could not reach the service: {exc}"
        self.record(service, ok, msg)
        return {"service": service, "ok": ok, "message": msg}

    # -- the individual checks --------------------------------------------------------

    def _check_soulseek(self, user: str, secret: str) -> tuple[bool, str]:
        if self.slskd_state is None:
            return False, "slskd is not configured"
        state = self.slskd_state()
        if state.get("isLoggedIn"):
            return True, f"slskd is logged in to Soulseek{f' as {user}' if user else ''}"
        return False, (f"slskd is not logged in to Soulseek (state: {state.get('state') or 'disconnected'}); "
                       "check the Soulseek login in slskd's own settings and the server's internet connection")

    def _check_slskd(self, url: str, key: str) -> tuple[bool, str]:
        """Your slskd, step by step: does the address answer, is the API key
        accepted, does the web login work (when one is set), is its downloads
        folder mounted here, and is it logged in to Soulseek."""
        if not url.startswith(("http://", "https://")):
            return False, "the address must start with http:// or https://"
        base = url.rstrip("/")
        try:
            r = self._http().get(f"{base}/api/v0/application", headers={"X-API-Key": key})
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            return False, (f"nothing answers at {base} ({exc.__class__.__name__}). Is slskd running? From plsync's "
                           "container, use slskd's container name on a shared Docker network (SLSKD_NETWORK), or the "
                           "server's IP, and slskd's web port (5030 by default; 50300 is the port for Soulseek peers)")
        if r.status_code in (401, 403):
            return False, "slskd answers, but says the API key is not valid"
        if r.status_code != 200:
            return False, f"slskd answered {r.status_code}"
        version = (r.json().get("version") or {}).get("full") if r.headers.get("content-type", "").startswith(
            "application/json") else None
        answers = f"slskd answers{f' (version {version})' if version else ''}, API key accepted"
        web_user, web_pw = self.slskd_web() if self.slskd_web is not None else ("", "")
        if web_user and web_pw:
            s = self._http().post(f"{base}/api/v0/session", json={"username": web_user, "password": web_pw})
            if s.status_code != 200:
                return False, f"{answers}, but the web login was refused (HTTP {s.status_code}): check the username and password"
            answers += ", web login works"
        if self.staging_dir is not None:
            folder = self.staging_dir()
            if not folder.is_dir():
                return False, (f"{answers}, but its downloads folder is not mounted in plsync ({folder} is missing). "
                               "Set SLSKD_DOWNLOADS_PATH in .env to the folder slskd downloads into")
            if not os.access(folder, os.W_OK | os.X_OK):
                return False, (f"{answers}, but plsync can't write to its downloads folder ({folder}). "
                               "Run slskd and plsync with the same PUID/PGID")
            answers += ", downloads folder ok"
        if self.slskd_state is not None:
            try:
                state = self.slskd_state()
                answers += (", logged in to Soulseek" if state.get("isLoggedIn")
                            else ", but not logged in to Soulseek yet (set the account in slskd)")
            except Exception:  # noqa: BLE001 - the Soulseek line is extra
                pass
        return True, answers

    def _check_navidrome(self, user: str, secret: str) -> tuple[bool, str]:
        cfg = self.settings_provider().navidrome
        c = self._http()
        try:
            r = c.get(f"{cfg.base_url}/rest/ping", params=subsonic_auth_params(user, secret))
            body = r.json().get("subsonic-response", {})
        finally:
            if self._client is None:
                c.close()
        if body.get("status") == "ok":
            return True, f"logged in to Navidrome {body.get('serverVersion', '')}".strip()
        err = body.get("error") or {}
        if err.get("code") == 40:
            return False, "Navidrome says the username or password is wrong"
        return False, f"Navidrome answered: {err.get('message', 'error')}"

    def _check_listenbrainz(self, user: str, secret: str) -> tuple[bool, str]:
        base = self.settings_provider().sources.listenbrainz_url
        c = self._http()
        try:
            r = c.get(f"{base}/1/validate-token", headers={"Authorization": f"Token {secret}"})
            body = r.json() if r.content else {}
        finally:
            if self._client is None:
                c.close()
        if body.get("valid"):
            name = body.get("user_name") or ""
            if user and name and name.lower() != user.lower():
                return False, f"the token belongs to {name}, not {user}"
            return True, f"token valid for {name or user}"
        return False, "ListenBrainz says the user token is not valid"

    def _check_acoustid(self, user: str, secret: str) -> tuple[bool, str]:
        """AcoustID has no "check my key" call: a lookup with a dummy
        fingerprint answers "invalid API key" (code 4) only for a bad key."""
        c = self._http()
        try:
            r = c.post("https://api.acoustid.org/v2/lookup",
                       data={"client": secret, "duration": "30", "fingerprint": "AQAAAA", "format": "json"})
            body = r.json()
        finally:
            if self._client is None:
                c.close()
        if body.get("status") == "ok":
            return True, "AcoustID accepted the key"
        err = body.get("error") or {}
        if err.get("code") == 4:
            return False, "AcoustID says the API key is not valid"
        return True, "AcoustID accepted the key"

    def _check_lastfm(self, user: str, secret: str) -> tuple[bool, str]:
        c = self._http()
        try:
            r = c.get("https://ws.audioscrobbler.com/2.0/",
                      params={"method": "user.getinfo", "user": user, "api_key": secret, "format": "json"})
            body = r.json()
        finally:
            if self._client is None:
                c.close()
        if "user" in body:
            return True, f"API key works; found user {body['user'].get('name', user)}"
        code = body.get("error")
        if code in (10, 26):
            return False, "Last.fm says the API key is not valid"
        if code == 6:
            return False, f"Last.fm has no user called {user}"
        return False, f"Last.fm answered: {body.get('message', 'error')}"
