from __future__ import annotations

from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from conftest import with_sync
from plsync.config import Settings
from plsync.settings_store import SettingsError, SettingsStore, apply_overrides
from plsync.sync.db import StateDB
from plsync.vault import Vault, VaultError, load_key


# ---- vault --------------------------------------------------------------------

def test_vault_round_trip_and_ciphertext_at_rest(tmp_path: Path) -> None:
    db = StateDB(tmp_path / "s.db")
    v = Vault(db, Fernet.generate_key())
    v.set("soulseek.password", "hunter2-ünïcode")
    assert v.get("soulseek.password") == "hunter2-ünïcode"
    raw = (tmp_path / "s.db").read_bytes() + (tmp_path / "s.db-wal").read_bytes()
    assert b"hunter2" not in raw  # never stored in plain text
    assert v.status()["soulseek.password"]["set"] is True
    assert "value" not in v.status()["soulseek.password"]


def test_vault_wrong_key_fails_loudly(tmp_path: Path) -> None:
    db = StateDB(tmp_path / "s.db")
    Vault(db, Fernet.generate_key()).set("navidrome.password", "x")
    with pytest.raises(VaultError, match="master key changed"):
        Vault(db, Fernet.generate_key()).get("navidrome.password")


def test_vault_rejects_empty_and_deletes(tmp_path: Path) -> None:
    v = Vault(StateDB(tmp_path / "s.db"), Fernet.generate_key())
    with pytest.raises(VaultError):
        v.set("navidrome.password", "")
    v.set("navidrome.password", "p")
    assert v.delete("navidrome.password") and v.get("navidrome.password") is None
    assert v.delete("navidrome.password") is False


def test_import_from_env_only_once(tmp_path: Path) -> None:
    v = Vault(StateDB(tmp_path / "s.db"), Fernet.generate_key())
    env = {"SOULSEEK_USERNAME": "me", "SOULSEEK_PASSWORD": "pw", "NAVIDROME_USER": ""}
    assert v.import_from_env(env) == ["SOULSEEK_USERNAME", "SOULSEEK_PASSWORD"]
    v.set("soulseek.password", "changed-in-ui")
    assert v.import_from_env(env) == []  # the UI value wins
    assert v.get("soulseek.password") == "changed-in-ui"


def test_load_key_prefers_secret_then_creates_file(tmp_path: Path) -> None:
    secret = tmp_path / "secret.key"
    secret.write_bytes(Fernet.generate_key())
    key, src = load_key(secret, tmp_path / "fallback.key")
    assert src == "docker-secret" and key == secret.read_bytes()
    key2, src2 = load_key(tmp_path / "missing", tmp_path / "data" / "master.key")
    assert src2 == "key-file" and (tmp_path / "data" / "master.key").read_bytes() == key2
    key3, _ = load_key(None, tmp_path / "data" / "master.key")
    assert key3 == key2  # stable across restarts
    (tmp_path / "bad.key").write_text("not a key")
    with pytest.raises(VaultError):
        load_key(tmp_path / "bad.key", tmp_path / "x.key")


# ---- settings store -----------------------------------------------------------------

def test_overrides_win_over_env_and_reset_restores(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(tmp_path / "s.db")
    store = SettingsStore(db, settings)
    assert store.effective().match.min_bit_depth == 0
    store.update({"match.min_bit_depth": 24, "match.allowed_formats": ["mp3", "flac", "flac"],
                  "sync.interval_hours": "2", "library.owned_action": "use_silently"})
    eff = store.effective()
    assert eff.match.min_bit_depth == 24
    assert eff.match.allowed_formats == ["flac", "mp3"]
    assert eff.sync.interval_hours == 2.0
    assert eff.library.owned_action == "use_silently"
    assert eff.sync.music_dir == settings.sync.music_dir  # untouched sections survive
    store.update({"match.min_bit_depth": None})
    assert store.effective().match.min_bit_depth == 0


@pytest.mark.parametrize("values,msg", [
    ({"match.min_bit_depth": 20}, "one of"),
    ({"sync.interval_hours": 0}, "at least"),
    ({"sync.max_removal_fraction": 1.5}, "at most"),
    ({"match.allowed_formats": []}, "at least one"),
    ({"match.allowed_formats": ["ogg"]}, "unknown option"),
    ({"sync.max_attempts": 2.5}, "whole number"),
    ({"sync.delete_removed": "yes"}, "true or false"),
    ({"sync.music_dir": "/etc"}, "unknown setting"),
    ({"recommendations.batch_size": 0}, "at least"),
])
def test_invalid_updates_rejected_atomically(settings: Settings, tmp_path: Path, values: dict, msg: str) -> None:
    store = SettingsStore(StateDB(tmp_path / "s.db"), settings)
    with pytest.raises(SettingsError, match=msg):
        store.update({"match.min_bit_depth": 16, **values})
    assert store.db.settings_overrides() == {}  # nothing saved when anything is invalid


def test_corrupt_stored_values_are_ignored(settings: Settings) -> None:
    eff = apply_overrides(settings, {"match.min_bit_depth": "banana", "nope.key": 1, "sync.max_attempts": 7})
    assert eff.match.min_bit_depth == 0 and eff.sync.max_attempts == 7


def test_describe_has_groups_values_and_planned(settings: Settings, tmp_path: Path) -> None:
    store = SettingsStore(StateDB(tmp_path / "s.db"), with_sync(settings, max_attempts=9))
    d = store.describe()
    groups = {g["id"]: g for g in d["groups"]}
    assert set(groups) == {"library", "matching", "quality", "sync", "sources", "recommendations",
                           "navidrome", "sharing", "soulseek", "notifications"}
    attempts = next(i for i in groups["sync"]["items"] if i["key"] == "sync.max_attempts")
    assert attempts["value"] == 9 and attempts["overridden"] is False
    assert not any(i["planned"] for g in groups.values() for i in g["items"])  # all built
    layout = next(i for i in groups["library"]["items"] if i["key"] == "library.layout")
    assert len(layout["labels"]) == len(layout["choices"])


def test_vault_navidrome_login_overrides_env(settings: Settings, tmp_path: Path) -> None:
    db = StateDB(tmp_path / "s.db")
    v = Vault(db, Fernet.generate_key())
    v.set("navidrome.username", "admin")
    v.set("navidrome.password", "pw")
    eff = SettingsStore(db, settings, v).effective()
    assert eff.navidrome.username == "admin" and eff.navidrome.enabled
