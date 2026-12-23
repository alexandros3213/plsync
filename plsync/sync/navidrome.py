"""Ask Navidrome to rescan via the Subsonic API (``/rest/startScan``).

Requires an admin account (NAVIDROME_USER / NAVIDROME_PASSWORD). Uses the
token auth scheme: t = md5(password + salt)."""

from __future__ import annotations

import hashlib
import logging
import secrets

import httpx

from plsync.common.retry import request_with_retry
from plsync.config import NavidromeConfig

log = logging.getLogger(__name__)


def subsonic_auth_params(username: str, password: str, salt: str | None = None) -> dict[str, str]:
    salt = salt or secrets.token_hex(8)
    token = hashlib.md5((password + salt).encode("utf-8")).hexdigest()  # noqa: S324 - protocol-mandated
    return {"u": username, "t": token, "s": salt, "v": "1.16.1", "c": "plsync", "f": "json"}


def trigger_scan(cfg: NavidromeConfig, client: httpx.Client | None = None) -> bool:
    """Returns True if Navidrome accepted the scan request."""
    if not cfg.enabled:
        log.info("Navidrome credentials not set; relying on watcher/scheduled scan")
        return False
    own = client is None
    client = client or httpx.Client(timeout=cfg.timeout_s)
    try:
        resp = request_with_retry(
            client, "GET", f"{cfg.base_url}/rest/startScan",
            params=subsonic_auth_params(cfg.username, cfg.password), attempts=3,
        )
        body = resp.json().get("subsonic-response", {})
        if body.get("status") != "ok":
            log.warning("Navidrome refused scan: %s", body.get("error"))
            return False
        log.info("Navidrome scan triggered")
        return True
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("could not trigger Navidrome scan: %s", exc)
        return False
    finally:
        if own:
            client.close()
