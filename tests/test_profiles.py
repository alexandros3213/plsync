"""Settings profiles (named presets), settings export and load."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from plsync.config import Settings
from plsync.profiles import BACKUP_NAME, BUILTIN, FILE_FORMAT, ProfileError, Profiles
from plsync.settings_store import DEFS_BY_KEY, SettingsStore, coerce
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.vault import Vault
from plsync.web.app import create_app
from test_sync_manager import PID, FakeResolver, FakeScraper

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}
OTHER = "4" * 22  # a second Spotify playlist id


@pytest.fixture
def env(settings: Settings, tmp_path: Path):
    db = StateDB(settings.sync.db_path)
    vault = Vault(db, Fernet.generate_key(), "docker-secret")
    store = SettingsStore(db, settings, vault)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    yield Profiles(db, store, mgr), store, db, mgr, vault
    db.close()


def test_builtin_profiles_are_valid() -> None:
    for name, b in BUILTIN.items():
        for key, value in b["values"].items():
            coerce(DEFS_BY_KEY[key], value)  # raises if a built-in is out of date
        assert b["about"] and b["name"], name


def test_builtin_profile_changes_only_its_own_settings_and_can_be_undone(env) -> None:
    pr, store, db, *_ = env
    store.update({"library.layout": "playlist", "match.min_bit_depth": 16})
    out = pr.apply("builtin:hires")
    assert out["backup"] == BACKUP_NAME
    cur = pr.current()
    assert cur["match.min_bit_depth"] == 24 and cur["quality.fallback"] == "off"
    assert cur["library.layout"] == "playlist"  # untouched by a built-in
    view = pr.overview()
    assert view["active"] == "builtin:hires"
    assert next(p for p in view["profiles"] if p["id"] == "builtin:hires")["matches"]
    pr.apply(f"user:{BACKUP_NAME}")  # undo
    assert pr.current()["match.min_bit_depth"] == 16 and pr.current()["quality.fallback"] == "last_resort"


def test_saved_profile_restores_exactly(env) -> None:
    pr, store, db, *_ = env
    store.update({"library.layout": "artist", "sync.max_attempts": 9})
    assert pr.save("My setup")["count"] == 2
    store.update({"library.layout": "album", "match.prefer_hires": False, "sync.max_attempts": None})
    p = next(x for x in pr.overview()["profiles"] if x["id"] == "user:My setup")
    assert not p["matches"]
    pr.apply("user:My setup")
    assert pr.overrides() == {"library.layout": "artist", "sync.max_attempts": 9}  # prefer_hires reset
    assert next(x for x in pr.overview()["profiles"] if x["id"] == "user:My setup")["matches"]
    pr.apply("builtin:defaults")
    assert pr.overrides() == {}


def test_profile_names(env) -> None:
    pr, *_ = env
    pr.save("  Night   mode ")
    assert [p["name"] for p in pr.overview()["profiles"] if not p["builtin"]] == ["Night mode"]
    for bad in ("", "x" * 61, BACKUP_NAME, "Night mode"):
        with pytest.raises(ProfileError):
            pr.save(bad)
    pr.save("Night mode", overwrite=True)
    assert pr.delete("Night mode") and not pr.delete("Night mode")
    with pytest.raises(ProfileError):
        pr.apply("user:Night mode")
    with pytest.raises(ProfileError):
        pr.apply("builtin:nope")


def test_export_has_settings_and_playlists_but_no_logins(env) -> None:
    pr, store, db, mgr, vault = env
    vault.set("lastfm.username", "someone")
    vault.set("lastfm.password", "secret-api-key-123")
    store.update({"library.layout": "album"})
    mgr.add_playlist(f"https://open.spotify.com/playlist/{PID}?si=sharer123", rotation="keep")
    mgr.set_discover_use(PID, True)
    doc = pr.export()
    assert "sharer123" not in json.dumps(doc)  # clean links only
    text = json.dumps(doc)
    assert "secret-api-key-123" not in text and "someone" not in text
    assert doc["format"] == FILE_FORMAT and doc["changed_in_ui"] == ["library.layout"]
    assert set(doc["settings"]) == {k for k, d in DEFS_BY_KEY.items() if not d.planned}
    assert doc["playlists"] == [{"url": f"https://open.spotify.com/playlist/{PID}", "name": None, "paused": False,
                                 "rotation": "keep", "use_for_discover": True}]
    assert "playlists" not in pr.export(playlists=False)


def test_load_previews_then_applies_only_differences(env) -> None:
    pr, store, db, mgr, _ = env
    mgr.add_playlist(PID)
    doc = pr.export()
    doc["settings"]["library.layout"] = "artist"
    doc["settings"]["match.min_bit_depth"] = 23          # invalid
    doc["settings"]["old.setting"] = 1                   # from another version
    doc["playlists"][0]["paused"] = True                 # existing playlist: switch changes
    doc["playlists"].append({"url": f"https://open.spotify.com/playlist/{OTHER}?si=x", "name": "DW",
                             "paused": False, "rotation": "replace", "use_for_discover": False})
    plan = pr.plan(doc)
    assert [c["key"] for c in plan["settings"]] == ["library.layout"]
    assert plan["settings"][0]["from_text"] == "Artist / Album / 01 - Title"  # labels, not ids
    assert plan["settings"][0]["to_text"] == "Artist / Title"
    assert plan["skipped"] == ["old.setting"] and "one of" in plan["invalid"][0]
    assert [p["id"] for p in plan["playlists_new"]] == [OTHER]
    assert [p["id"] for p in plan["playlists_update"]] == [PID]
    assert store.effective().library.layout == "artist_album"  # a preview changes nothing
    out = pr.load(doc)
    assert out["settings_changed"] == 1 and out["playlists_added"] == 1 and out["playlists_updated"] == 1
    assert pr.overrides() == {"library.layout": "artist"}  # unchanged values aren't pinned
    assert db.playlist(PID)["paused"] == 1 and db.playlist(OTHER)["rotation"] == "replace"
    assert db.profile(BACKUP_NAME) is not None


def test_load_rejects_other_files(env) -> None:
    pr, *_ = env
    for doc in ({"hello": 1}, [], {"format": FILE_FORMAT, "version": 99, "settings": {}}):
        with pytest.raises(ProfileError):
            pr.plan(doc)
    with pytest.raises(ProfileError):
        pr.plan({"format": FILE_FORMAT, "version": 1, "settings": [1, 2]})


def test_profile_and_file_routes(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    vault = Vault(db, Fernet.generate_key(), "docker-secret")
    store = SettingsStore(db, settings, vault)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    changed: list[int] = []
    app = create_app(mgr, TOKEN, store=store, vault=vault, on_settings_changed=lambda: changed.append(1))
    with TestClient(app) as c:
        assert c.get("/api/profiles").status_code == 401
        view = c.get("/api/profiles", headers=H).json()
        assert {p["id"] for p in view["profiles"]} >= {"builtin:defaults", "builtin:hires"}
        assert c.post("/api/profiles", headers=H, json={"name": "Mine"}).status_code == 201
        assert c.post("/api/profiles", headers=H, json={"name": "Mine"}).status_code == 409
        r = c.post("/api/profiles/apply", headers=H, json={"id": "builtin:everything"})
        assert r.status_code == 200 and changed == [1]
        assert c.post("/api/profiles/apply", headers=H, json={"id": "user:nope"}).status_code == 422
        assert c.delete("/api/profiles/Mine", headers=H).status_code == 200
        assert c.delete("/api/profiles/Mine", headers=H).status_code == 404

        exp = c.get("/api/settings/export?playlists=false", headers=H)
        assert exp.status_code == 200 and "attachment" in exp.headers["content-disposition"]
        doc = exp.json()
        assert doc["settings"]["sync.max_attempts"] == 8  # from "Find everything"
        doc["settings"]["sync.max_attempts"] = 4
        prev = c.post("/api/settings/import", headers=H, json={"document": doc}).json()["preview"]
        assert [x["key"] for x in prev["settings"]] == ["sync.max_attempts"]
        done = c.post("/api/settings/import", headers=H, json={"document": doc, "apply": True}).json()
        assert done["loaded"]["settings_changed"] == 1 and store.effective().sync.max_attempts == 4
        bad = c.post("/api/settings/import", headers=H, json={"document": {"format": "x"}})
        assert bad.status_code == 422 and "not a plsync settings file" in bad.json()["detail"]
    db.close()
