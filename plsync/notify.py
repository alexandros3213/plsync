"""Phone notifications through ntfy, a Discord webhook or a Telegram bot.

The channel addresses and tokens are kept in the encrypted vault
(``notify.<channel>.<field>``) and never returned by the API. Which events
are sent is a setting (``Settings.notify``). The same event is sent at most
once every 12 hours (the weekly Review summary and the Test button excepted).
Messages never contain secrets.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx

log = logging.getLogger(__name__)

CHANNELS = ("ntfy", "discord", "telegram")
FIELDS = {"ntfy": ("url", "token"), "discord": ("url",), "telegram": ("token", "chat")}
REQUIRED = {"ntfy": ("url",), "discord": ("url",), "telegram": ("token", "chat")}
DEDUPE = timedelta(hours=12)
MAX_TEXT = 1500
UA = "plsync (self-hosted playlist sync)"


class NotifyError(ValueError):
    """Shown to the user as is."""


def _check(channel: str, values: dict[str, str]) -> dict[str, str]:
    if channel not in CHANNELS:
        raise NotifyError(f"unknown channel {channel!r}")
    clean = {k: str(values.get(k) or "").strip() for k in FIELDS[channel]}
    for k in REQUIRED[channel]:
        if not clean[k]:
            raise NotifyError(f"{channel}: {k} is required")
    if channel == "ntfy":
        u = urlsplit(clean["url"])
        if u.scheme not in ("http", "https") or not u.netloc or len(u.path.strip("/").split("/")) != 1 \
                or not u.path.strip("/"):
            raise NotifyError("ntfy: use the topic address, like https://ntfy.sh/my-secret-topic")
    elif channel == "discord":
        u = urlsplit(clean["url"])
        if u.scheme != "https" or u.netloc not in ("discord.com", "discordapp.com", "ptb.discord.com",
                                                   "canary.discord.com") \
                or not u.path.startswith("/api/webhooks/"):
            raise NotifyError("Discord: paste the webhook address (https://discord.com/api/webhooks/…)")
    else:
        if not re.fullmatch(r"\d{5,}:[A-Za-z0-9_-]{20,}", clean["token"]):
            raise NotifyError("Telegram: the bot token looks like 123456789:ABC… (from @BotFather)")
        if not re.fullmatch(r"-?\d{3,}|@[A-Za-z0-9_]{5,}", clean["chat"]):
            raise NotifyError("Telegram: the chat id is a number (or @channelname)")
    return {k: v for k, v in clean.items() if v}


class Notifier:
    def __init__(self, vault: Any, db: Any, *, enabled: Callable[[str], bool] | None = None,
                 client: httpx.Client | None = None, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.vault = vault
        self.db = db
        self.enabled = enabled or (lambda _event: True)  # the event switches in Settings
        self._client = client
        self.clock = clock

    # -- channels (write-only) ------------------------------------------------------------

    def _get(self, channel: str, field: str) -> str | None:
        try:
            return self.vault.get(f"notify.{channel}.{field}")
        except Exception:  # noqa: BLE001 - an unreadable vault means "not set"
            return None

    def channels(self) -> dict[str, dict[str, Any]]:
        out = {}
        for ch in CHANNELS:
            stored = {f: bool(self._get(ch, f)) for f in FIELDS[ch]}
            out[ch] = {"set": all(stored[f] for f in REQUIRED[ch]), "fields": stored}
        return out

    def configured(self) -> list[str]:
        return [ch for ch, st in self.channels().items() if st["set"]]

    def save(self, channel: str, values: dict[str, str]) -> None:
        clean = _check(channel, values)
        for field in FIELDS[channel]:
            if field in clean:
                self.vault.set(f"notify.{channel}.{field}", clean[field])
            elif field not in REQUIRED[channel]:
                self.vault.delete(f"notify.{channel}.{field}")

    def delete(self, channel: str) -> None:
        if channel not in CHANNELS:
            raise NotifyError(f"unknown channel {channel!r}")
        for field in FIELDS[channel]:
            self.vault.delete(f"notify.{channel}.{field}")

    # -- sending --------------------------------------------------------------------------

    def _http(self) -> httpx.Client:
        return self._client or httpx.Client(timeout=15, headers={"User-Agent": UA})

    def _send_one(self, channel: str, title: str, message: str) -> tuple[bool, str]:
        text = message[:MAX_TEXT]
        c = self._http()
        try:
            if channel == "ntfy":
                u = urlsplit(self._get("ntfy", "url") or "")
                headers = {"Authorization": f"Bearer {tok}"} if (tok := self._get("ntfy", "token")) else {}
                r = c.post(f"{u.scheme}://{u.netloc}/", json={"topic": u.path.strip("/"), "title": title,
                                                             "message": text, "tags": ["cassette"]},
                           headers=headers)
                ok = r.status_code < 300
            elif channel == "discord":
                r = c.post(self._get("discord", "url") or "", json={
                    "username": "plsync", "content": f"**{title}**\n{text}"[:1900]})
                ok = r.status_code < 300
            else:
                r = c.post(f"https://api.telegram.org/bot{self._get('telegram', 'token')}/sendMessage",
                           json={"chat_id": self._get("telegram", "chat"), "text": f"{title}\n{text}",
                                 "disable_web_page_preview": True})
                ok = r.status_code < 300 and bool((r.json() if r.content else {}).get("ok"))
            return ok, "sent" if ok else f"{channel} answered HTTP {r.status_code}"
        except (httpx.HTTPError, ValueError) as exc:
            # never echo the URL: for Telegram it contains the bot token
            log.warning("notification via %s failed: %s", channel, type(exc).__name__)
            return False, f"could not reach {channel}"
        finally:
            if self._client is None:
                c.close()

    def send(self, title: str, message: str) -> dict[str, dict[str, Any]]:
        """Send now to every configured channel (no switches, no dedupe)."""
        out = {}
        for ch in self.configured():
            ok, detail = self._send_one(ch, title, message)
            out[ch] = {"ok": ok, "detail": detail}
        return out

    def event(self, event: str, title: str, message: str, *, dedupe: bool = True) -> bool:
        """An app event. Sent when its switch is on, a channel is set and the
        same event wasn't sent in the last 12 hours. True when sent."""
        if not self.enabled(event) or not self.configured():
            return False
        key = f"notify.last.{event}"
        now = self.clock()
        if dedupe:
            last = self.db.meta(key)
            if last and now - datetime.fromisoformat(last) < DEDUPE:
                return False
        results = self.send(title, message)
        if any(r["ok"] for r in results.values()):
            self.db.set_meta(key, now.isoformat(timespec="seconds"))
            return True
        return False
