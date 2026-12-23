"""v3.2 phase 3 (vision4 items 2, 3): C-90's memory and lore, the share-back
counter, and every (?) in the UI has a help text."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from plsync.mascot_state import MascotState
from plsync.resolve.slskd_client import summarise_shares
from plsync.settings_store import GROUPS
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.web.app import create_app
from test_sync_manager import FakeResolver, FakeScraper

STATIC = Path(__file__).resolve().parents[1] / "plsync" / "web" / "static"
LINES = STATIC / "js" / "mascot-lines.json"
TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 21, 12, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def test_memory_affection_and_lore(settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    clock = Clock()
    c90 = MascotState(db, LINES, clock)
    first = c90.view()
    assert first["new_lore"] == ["side_a"] and first["state"]["affection"] == 0
    assert c90.view()["new_lore"] == []  # stored
    assert c90.event("pet")["state"]["affection"] == 1
    assert c90.event("pet")["state"]["affection"] == 1  # too soon after the last pet
    clock.now += timedelta(seconds=11)
    assert c90.event("pet")["state"]["pets"] == 2
    for _ in range(2):
        c90.event("rant")
    third = c90.event("rant")
    assert "rants" in third["new_lore"] and third["state"]["affection"] == 2 - 9
    clock.now += timedelta(days=8)
    assert "week" in c90.view()["new_lore"]
    for _ in range(30):
        c90.event("poke")
    assert c90.view()["state"]["affection"] == -20  # floor
    with pytest.raises(ValueError):
        c90.event("hack")
    db.close()


def test_lore_conditions_only_use_known_facts(settings) -> None:
    db = StateDB(settings.sync.db_path)
    c90 = MascotState(db, LINES)
    facts = c90.view()["facts"]
    lore = json.loads(LINES.read_text(encoding="utf-8"))["lore"]
    assert len({entry["id"] for entry in lore}) == len(lore)
    for entry in lore:
        assert set(entry["when"]) <= set(facts), entry["id"]
        assert entry["title"] and 0 < len(entry["text"]) <= 220
    db.close()


def test_lines_never_encourage_piracy() -> None:
    """The public repo carries no piracy advocacy (the user's decision)."""
    text = LINES.read_text(encoding="utf-8").lower()
    for word in ("pirat", "torrent", "crack", "warez", "ripped this", "share your downloads", "unavailable"):
        assert word not in text, word


@pytest.mark.parametrize("data,expected", [
    ({"local": [{"directories": 3, "files": 120}, {"directories": 1, "files": 9, "isExcluded": True}]}, (3, 120)),
    ([{"host": "x", "shares": [{"directories": 2, "files": 5}]}], (2, 5)),
    ({}, (0, 0)),
])
def test_share_counts(data, expected) -> None:
    out = summarise_shares(data)
    assert (out["directories"], out["files"]) == expected


def test_every_help_button_has_a_text() -> None:
    help_js = (STATIC / "js" / "help.js").read_text(encoding="utf-8")
    known = set(re.findall(r'^\s+"([a-z0-9_.]+)": \[', help_js, re.M))
    used = set()
    for name in ("pages.js", "app.js"):
        used |= set(re.findall(r'helpTip\("([a-z0-9_.]+)"', (STATIC / "js" / name).read_text(encoding="utf-8")))
    assert used and used <= known, used - known
    for gid, *_ in GROUPS:
        assert f"set.group.{gid}" in known, gid
    for view in ("decide", "missing", "lower", "skipped"):
        assert f"review.{view}" in known
    for page in ("overview", "welcome", "playlists", "queue", "discover", "review", "logs", "settings"):
        assert f"page.{page}" in known


def test_mascot_routes(settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    with TestClient(create_app(mgr, TOKEN, slskd_shares=lambda: {"directories": 4, "files": 80})) as c:
        assert c.get("/api/mascot", headers=H).json()["state"]["unlocked"] == ["side_a"]
        r = c.post("/api/mascot/event", headers=H, json={"kind": "help"}).json()
        assert r["state"]["helps"] == 1
        assert c.post("/api/mascot/event", headers=H, json={"kind": "nope"}).status_code == 422
        assert c.get("/api/slskd/shares", headers=H).json() == {"directories": 4, "files": 80}
    with TestClient(create_app(mgr, TOKEN)) as c:
        assert c.get("/api/slskd/shares", headers=H).json()["files"] is None
    db.close()
