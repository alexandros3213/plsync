"""Settings profiles (named presets) and the settings export file.

* **Profiles.** A saved profile is a snapshot of every change made on the
  Settings page; applying it restores exactly that (settings it doesn't list
  go back to the .env value or default). Built-in profiles are partial: they
  set only their own few settings and leave the rest alone. Before any switch
  the current settings are saved as "Before last switch", so a switch can be
  undone by applying that profile.
* **Export / load.** A JSON file with every value on the Settings page and,
  optionally, the Spotify playlists with their switches. Logins are never in
  it. Loading first returns a preview of what would change; only values that
  differ from the current ones are saved.
"""

from __future__ import annotations

import json
from typing import Any

from plsync import __version__
from plsync.ingest.spotify import normalize_playlist_id, playlist_url
from plsync.settings_store import DEFS_BY_KEY, SettingsError, SettingsStore, coerce
from plsync.sync.db import StateDB, utcnow
from plsync.sync.weekly import ROTATIONS

FILE_FORMAT = "plsync-settings"
FILE_VERSION = 1
BACKUP_NAME = "Before last switch"
MAX_NAME = 60

BUILTIN: dict[str, dict[str, Any]] = {
    "defaults": {
        "name": "Defaults", "partial": False, "values": {},
        "about": "Clears every change made on the Settings page: the .env values and built-in "
                 "defaults apply again."},
    "hires": {
        "name": "Hi-res only", "partial": True,
        "about": "24-bit FLAC or WAV only, hi-res preferred, no lower-quality last resort. Songs "
                 "without a hi-res copy wait under Not found.",
        "values": {"match.allowed_formats": ["flac", "wav"], "match.min_bit_depth": 24,
                   "match.min_sample_rate": 44100, "match.prefer_lossless": True,
                   "match.prefer_hires": True, "quality.fallback": "off"}},
    "lossless": {
        "name": "Lossless, CD or better", "partial": True,
        "about": "FLAC or WAV at CD quality or better, hi-res preferred. A lower-quality copy only "
                 "as a last resort, replaced when a better one turns up.",
        "values": {"match.allowed_formats": ["flac", "wav"], "match.min_bit_depth": 16,
                   "match.min_sample_rate": 44100, "match.prefer_lossless": True,
                   "match.prefer_hires": True, "quality.fallback": "last_resort",
                   "quality.fallback_after_attempts": 3}},
    "everything": {
        "name": "Find everything", "partial": True,
        "about": "Also MP3 from 256 kbps and busy peers, more attempts, last resort earlier. "
                 "Lossless still wins when both exist.",
        "values": {"match.allowed_formats": ["flac", "wav", "mp3"], "match.min_mp3_bitrate_kbps": 256,
                   "match.require_free_slot": False, "quality.search_variants": True,
                   "quality.fallback": "last_resort", "quality.fallback_after_attempts": 2,
                   "sync.max_attempts": 8}},
    "careful": {
        "name": "Careful matching", "partial": True,
        "about": "Stricter length and name checks: fewer wrong songs, more songs left under "
                 "Not found for you to decide.",
        "values": {"match.duration_tolerance_s": 2.0, "match.min_title_score": 88.0,
                   "match.min_artist_score": 80.0, "library.owned_match": "strict"}},
}


class ProfileError(ValueError):
    """Shown to the user as is."""


def _known(values: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Split stored/loaded values into valid settings and skipped keys."""
    ok: dict[str, Any] = {}
    skipped: list[str] = []
    for key, value in values.items():
        d = DEFS_BY_KEY.get(key)
        if d is None or d.planned:
            skipped.append(key)
            continue
        try:
            ok[key] = coerce(d, value)
        except SettingsError:
            skipped.append(key)
    return ok, skipped


def shown(key: str, value: Any) -> str:
    """A value as the Settings page shows it (choice labels, on/off)."""
    d = DEFS_BY_KEY[key]
    if value is None:
        return "default"
    if isinstance(value, bool):
        return "on" if value else "off"
    if d.labels and d.type in {"choice", "multi", "order"}:
        def label(v: Any) -> str:
            matches = [i for i, c in enumerate(d.choices) if c == v or str(c) == str(v)]
            return d.labels[matches[0]] if matches and matches[0] < len(d.labels) else str(v)
        if isinstance(value, (list, tuple)):
            return ", ".join(label(v) for v in value)
        return label(value)
    if isinstance(value, (list, tuple)):
        return ", ".join(map(str, value))
    return f"{value:g}" if isinstance(value, float) else str(value)


def _same(key: str, a: Any, b: Any) -> bool:
    d = DEFS_BY_KEY[key]
    try:
        return coerce(d, a) == coerce(d, b)
    except SettingsError:
        return False


class Profiles:
    def __init__(self, db: StateDB, store: SettingsStore, manager: Any | None = None) -> None:
        self.db = db
        self.store = store
        self.manager = manager  # for playlists in the export file

    # -- current values -----------------------------------------------------------------

    def current(self) -> dict[str, Any]:
        """Every value shown on the Settings page (effective: UI > .env > default)."""
        return {item["key"]: item["value"] for g in self.store.describe()["groups"]
                for item in g["items"] if not item["planned"]}

    def overrides(self) -> dict[str, Any]:
        return _known(self.db.settings_overrides())[0]

    # -- profiles ------------------------------------------------------------------------

    def _resolve(self, pid: str) -> dict[str, Any]:
        kind, _, name = pid.partition(":")
        if kind == "builtin" and name in BUILTIN:
            b = BUILTIN[name]
            return {"id": pid, "name": b["name"], "builtin": True, "partial": b["partial"],
                    "about": b["about"], "values": dict(b["values"])}
        if kind == "user":
            row = self.db.profile(name)
            if row is not None:
                return {"id": pid, "name": row["name"], "builtin": False, "partial": False,
                        "about": "", "values": json.loads(row["values_json"]),
                        "updated_at": row["updated_at"], "backup": row["name"] == BACKUP_NAME}
        raise ProfileError("no such profile")

    def _matches(self, p: dict[str, Any], current: dict[str, Any], overrides: dict[str, Any]) -> bool:
        values, _ = _known(p["values"])
        if p["partial"]:
            return all(k in current and _same(k, current[k], v) for k, v in values.items())
        return set(values) == set(overrides) and all(_same(k, overrides[k], v) for k, v in values.items())

    def overview(self) -> dict[str, Any]:
        current, overrides = self.current(), self.overrides()
        active = self.db.meta("active_profile")
        ids = [f"builtin:{k}" for k in BUILTIN] + [f"user:{r['name']}" for r in self.db.profiles()]
        out = []
        for pid in ids:
            p = self._resolve(pid)
            values, skipped = _known(p["values"])
            p.update(count=len(values), skipped=skipped, active=pid == active,
                     matches=self._matches(p, current, overrides),
                     labels={k: DEFS_BY_KEY[k].label for k in values},
                     shown={k: shown(k, v) for k, v in values.items()})
            out.append(p)
        return {"profiles": out, "active": active, "changed": len(overrides)}

    def save(self, name: str, *, overwrite: bool = False) -> dict[str, Any]:
        name = " ".join(name.split())
        if not name or len(name) > MAX_NAME:
            raise ProfileError(f"give the profile a name of 1 to {MAX_NAME} characters")
        if name == BACKUP_NAME:
            raise ProfileError(f"“{BACKUP_NAME}” is kept by plsync itself; choose another name")
        if self.db.profile(name) is not None and not overwrite:
            raise ProfileError(f"a profile called “{name}” already exists")
        values = self.overrides()
        self.db.save_profile(name, values)
        self.db.set_meta("active_profile", f"user:{name}")
        return {"id": f"user:{name}", "name": name, "count": len(values)}

    def delete(self, name: str) -> bool:
        if self.db.meta("active_profile") == f"user:{name}":
            self.db.set_meta("active_profile", None)
        return self.db.delete_profile(name)

    def apply(self, pid: str) -> dict[str, Any]:
        target = self._resolve(pid)  # read it before the backup may overwrite it
        values, skipped = _known(target["values"])
        overrides = self.overrides()
        self.db.save_profile(BACKUP_NAME, overrides)
        if target["partial"]:
            change = values
        else:  # restore exactly: settings the profile doesn't list are reset
            change = {k: None for k in overrides if k not in values} | values
        self.store.update(change)
        self.db.set_meta("active_profile", pid)
        return {"id": pid, "name": target["name"], "changed": len(change), "skipped": skipped,
                "backup": BACKUP_NAME}

    # -- export / load ------------------------------------------------------------------

    def export(self, *, playlists: bool = True) -> dict[str, Any]:
        doc: dict[str, Any] = {
            "format": FILE_FORMAT, "version": FILE_VERSION, "app_version": __version__,
            "exported_at": utcnow(),
            "note": "plsync settings. Logins are never included; enter them under Settings > Credentials.",
            "settings": self.current(),
            "changed_in_ui": sorted(self.overrides()),
        }
        if playlists:
            doc["playlists"] = [
                {"url": playlist_url(p["id"]), "name": p["name"], "paused": bool(p["paused"]),
                 "rotation": p["rotation"], "use_for_discover": bool(p["discover_use"])}
                for p in self.db.playlists() if p["kind"] == "spotify"]
        return doc

    def plan(self, doc: Any) -> dict[str, Any]:
        """What loading ``doc`` would change, without changing anything."""
        if not isinstance(doc, dict) or doc.get("format") != FILE_FORMAT:
            raise ProfileError("this is not a plsync settings file")
        if not isinstance(doc.get("version"), int) or doc["version"] > FILE_VERSION:
            raise ProfileError("this settings file was made by a newer plsync; update plsync first")
        raw = doc.get("settings") or {}
        if not isinstance(raw, dict):
            raise ProfileError("the file's settings are not readable")
        current = self.current()
        changes, skipped, invalid = [], [], []
        for key, value in raw.items():
            d = DEFS_BY_KEY.get(key)
            if d is None or d.planned:
                skipped.append(key)
                continue
            try:
                new = coerce(d, value)
            except SettingsError as exc:
                invalid.append(str(exc))
                continue
            if not _same(key, current[key], new):
                changes.append({"key": key, "label": d.label, "from": current[key],
                                "to": list(new) if isinstance(new, tuple) else new,
                                "from_text": shown(key, current[key]), "to_text": shown(key, new)})
        pl_new, pl_update = [], []
        for item in doc.get("playlists") or []:
            if not isinstance(item, dict):
                continue
            try:
                pid = normalize_playlist_id(str(item.get("url") or item.get("id") or ""))
            except ValueError:
                invalid.append(f"playlist {item.get('url')!r}: not a Spotify playlist link")
                continue
            rotation = item.get("rotation")
            if rotation is not None and rotation not in ROTATIONS:
                invalid.append(f"playlist {item.get('name') or pid}: unknown weekly mode {rotation!r}")
                continue
            want = {"paused": bool(item.get("paused")), "rotation": rotation,
                    "discover_use": bool(item.get("use_for_discover"))}
            entry = {"id": pid, "name": item.get("name") or pid, **want}
            row = self.db.playlist(pid)
            if row is None:
                pl_new.append(entry)
            elif (bool(row["paused"]), row["rotation"], bool(row["discover_use"])) != \
                    (want["paused"], want["rotation"], want["discover_use"]):
                pl_update.append(entry)
        return {"app_version": doc.get("app_version"), "exported_at": doc.get("exported_at"),
                "settings": changes, "skipped": skipped, "invalid": invalid,
                "playlists_new": pl_new, "playlists_update": pl_update,
                "has_playlists": "playlists" in doc}

    def load(self, doc: Any, *, settings: bool = True, playlists: bool = True) -> dict[str, Any]:
        plan = self.plan(doc)
        if settings and plan["settings"]:
            self.db.save_profile(BACKUP_NAME, self.overrides())
            self.store.update({c["key"]: c["to"] for c in plan["settings"]})
            self.db.set_meta("active_profile", None)
        added = updated = 0
        if playlists and self.manager is not None:
            for p in plan["playlists_new"] + plan["playlists_update"]:
                if self.db.playlist(p["id"]) is None:
                    self.manager.add_playlist(p["id"], rotation=p["rotation"])
                    added += 1
                else:
                    self.manager.set_rotation(p["id"], p["rotation"])
                    updated += 1
                self.manager.set_paused(p["id"], p["paused"])
                self.manager.set_discover_use(p["id"], p["discover_use"])
        return {"settings_changed": len(plan["settings"]) if settings else 0,
                "playlists_added": added, "playlists_updated": updated,
                "skipped": plan["skipped"], "invalid": plan["invalid"],
                "backup": BACKUP_NAME if settings and plan["settings"] else None}
