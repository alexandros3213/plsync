"""Finds, loads and runs plugins.

All hooks of all plugins run one at a time on one "plugins" thread, so a slow
plugin never holds up a sync and plugin code doesn't have to be thread-safe
(routes are the exception: they answer web requests directly). Every call is
wrapped: an error goes to the plugin's log, and after MAX_ERRORS_IN_ROW
errors in a row the plugin is switched off.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import queue
import sys
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from plsync.plugins.api import EVENTS, PluginAPI, PluginError, ffmpeg_decode
from plsync.plugins.manifest import API_VERSION, Manifest, ManifestError, load_manifest

log = logging.getLogger(__name__)

MAX_ERRORS_IN_ROW = 5
LOG_KEEP = 500  # lines per plugin


@dataclass
class Found:
    id: str
    folder: Path
    manifest: Manifest | None
    problems: list[str] = field(default_factory=list)


@dataclass
class Loaded:
    manifest: Manifest
    api: PluginAPI
    job_ids: list[str] = field(default_factory=list)


class RouteNotFound(LookupError):
    pass


class PluginHost:
    def __init__(self, db: Any, plugins_dir: Path, data_root: Path, music_dir: Callable[[], Path], *,
                 safe_mode: bool = False, http_transport: httpx.BaseTransport | None = None,
                 decoder: Callable[[Path, int], Any] | None = None) -> None:
        self.db = db
        self.plugins_dir = plugins_dir
        self.data_root = data_root
        self.music_dir = music_dir
        self.safe_mode = safe_mode  # PLSYNC_PLUGINS=off: list them, load none
        self.http_transport = http_transport
        self._decoder = decoder or ffmpeg_decode
        self.found: dict[str, Found] = {}
        self.loaded: dict[str, Loaded] = {}
        self._lock = threading.RLock()
        self._queue: queue.Queue[tuple[Any, ...] | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._scheduler: Any = None
        self._streak: dict[str, int] = {}
        self._logged = 0

    # -- life cycle ------------------------------------------------------------------------

    def start(self, scheduler: Any = None) -> None:
        self._scheduler = scheduler
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, name="plugins", daemon=True)
            self._thread.start()
        self.scan()

    def stop(self) -> None:
        with self._lock:
            for pid in list(self.loaded):
                self._unload(pid)
        if self._thread is not None:
            self._queue.put(None)
            self._thread.join(timeout=5)
            self._thread = None

    def wait_idle(self, timeout: float = 10.0) -> bool:
        """Until queued hook calls are done (tests and shutdown)."""
        done = threading.Event()
        self._queue.put(("__mark__", done))
        return done.wait(timeout)

    def scan(self) -> None:
        """Look at the plugins folder again: new folders appear, removed ones
        are unloaded, enabled ones are loaded."""
        try:
            self.plugins_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            log.warning("plugins folder %s can't be created: %s", self.plugins_dir, exc)
        found: dict[str, Found] = {}
        if self.plugins_dir.is_dir():
            for folder in sorted(p for p in self.plugins_dir.iterdir() if p.is_dir()):
                if folder.name.startswith((".", "_")):
                    continue
                try:
                    found[folder.name] = Found(folder.name, folder, load_manifest(folder))
                except ManifestError as exc:
                    found[folder.name] = Found(folder.name, folder, None, exc.problems)
        states = self.db.plugin_states()
        with self._lock:
            self.found = found
            for pid in list(self.loaded):
                f = found.get(pid)
                if f is None or f.manifest is None:
                    self._unload(pid)
            if self.safe_mode:
                return
            for pid, f in found.items():
                st = states.get(pid)
                if f.manifest is not None and st is not None and st["enabled"] and pid not in self.loaded:
                    self._load(pid)

    # -- loading -----------------------------------------------------------------------------

    @staticmethod
    def _module_name(pid: str) -> str:
        return "plsync_plugin_" + pid.replace("-", "_")

    def _load(self, pid: str) -> None:
        f = self.found[pid]
        assert f.manifest is not None
        name = self._module_name(pid)
        for mod in [m for m in sys.modules if m == name or m.startswith(name + ".")]:
            del sys.modules[mod]  # fresh code every time it is switched on
        api: PluginAPI | None = None
        try:
            spec = importlib.util.spec_from_file_location(name, f.folder / "plugin.py",
                                                          submodule_search_locations=[str(f.folder)])
            if spec is None or spec.loader is None:
                raise ImportError("plugin.py can't be loaded")
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            register = getattr(module, "register", None)
            if not callable(register):
                raise TypeError("plugin.py has no register(api) function")
            api = PluginAPI(self, f.manifest)
            register(api)
        except Exception as exc:  # noqa: BLE001 - a broken plugin must not stop plsync
            if api is not None:
                api.close()
            sys.modules.pop(name, None)
            msg = f"could not start: {_describe(exc, f.folder)}"
            self.log(pid, "error", msg)
            self.db.set_plugin_state(pid, enabled=0, last_error=msg, disabled_reason=msg)
            raise RuntimeError(msg) from exc
        rec = Loaded(f.manifest, api)
        self.loaded[pid] = rec
        self._streak[pid] = 0
        if self._scheduler is not None:
            for i, (minutes, fn) in enumerate(api._jobs):
                job_id = f"plugin:{pid}:{i}"
                self._scheduler.add_job(self.submit, "interval", minutes=minutes, id=job_id,
                                        args=(pid, getattr(fn, "__name__", "job"), fn),
                                        replace_existing=True, coalesce=True, max_instances=1)
                rec.job_ids.append(job_id)
        self.log(pid, "info", f"started (version {f.manifest.version})")

    def _unload(self, pid: str) -> None:
        rec = self.loaded.pop(pid, None)
        if rec is None:
            return
        for job_id in rec.job_ids:
            try:
                self._scheduler.remove_job(job_id)
            except Exception:  # noqa: BLE001 - already gone
                pass
        rec.api.close()
        name = self._module_name(pid)
        for mod in [m for m in sys.modules if m == name or m.startswith(name + ".")]:
            del sys.modules[mod]

    # -- running plugin code -------------------------------------------------------------------

    def submit(self, pid: str, label: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        rec = self.loaded.get(pid)
        if rec is not None:
            self._queue.put((pid, rec, label, fn, args, kwargs))

    def emit(self, event: str, data: dict[str, Any] | None = None) -> None:
        """Called by the sync (never raises): queue the event for every plugin
        that listens to it."""
        if event not in EVENTS:
            return
        with self._lock:
            targets = [(pid, rec, fn) for pid, rec in self.loaded.items() for fn in rec.api._handlers[event]]
        for pid, rec, fn in targets:
            self._queue.put((pid, rec, event, fn, (), dict(data or {})))

    def _work(self) -> None:
        while True:
            task = self._queue.get()
            if task is None:
                return
            if task[0] == "__mark__":
                task[1].set()
                continue
            pid, rec, label, fn, args, kwargs = task
            if self.loaded.get(pid) is not rec:
                continue  # switched off (or reloaded) since this was queued
            try:
                fn(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - logged and counted
                self._failed(pid, label, exc)
            else:
                self._streak[pid] = 0

    def _failed(self, pid: str, label: str, exc: BaseException) -> None:
        rec = self.loaded.get(pid)
        msg = f"{label}: {_describe(exc, rec.manifest.folder if rec else None)}"
        self.log(pid, "error", msg)
        self.db.set_plugin_state(pid, last_error=msg)
        self._streak[pid] = self._streak.get(pid, 0) + 1
        if self._streak[pid] >= MAX_ERRORS_IN_ROW:
            reason = f"switched off after {MAX_ERRORS_IN_ROW} errors in a row (last: {msg})"
            with self._lock:
                self._unload(pid)
            self.db.set_plugin_state(pid, enabled=0, disabled_reason=reason)
            self.log(pid, "error", reason)

    def call_route(self, pid: str, method: str, path: str, query: dict[str, str], body: Any) -> Any:
        rec = self.loaded.get(pid)
        if rec is None:
            raise RouteNotFound(f"plugin {pid} is not switched on")
        fn = rec.api._routes.get((method.upper(), path))
        if fn is None:
            raise RouteNotFound(f"plugin {pid} has no {method.upper()} {path}")
        try:
            return fn(query=query, body=body)
        except PluginError:
            raise
        except Exception as exc:  # noqa: BLE001 - shown to the user as a 500
            msg = f"route {path}: {_describe(exc, rec.manifest.folder)}"
            self.log(pid, "error", msg)
            raise PluginError(500, msg) from exc

    # -- what the Plugins page shows and changes ------------------------------------------------

    def settings_for(self, pid: str) -> dict[str, Any]:
        f = self.found.get(pid)
        if f is None or f.manifest is None:
            return {}
        values = f.manifest.defaults()
        st = self.db.plugin_state(pid)
        stored = json.loads(st["settings"]) if st is not None and st["settings"] else {}
        for key, value in stored.items():
            spec = f.manifest.setting(key)
            if spec is not None:
                try:
                    values[key] = spec.coerce(value)
                except ValueError:
                    pass  # plugin.json changed: the default applies again
        return values

    def describe(self, pid: str) -> dict[str, Any]:
        f = self.found[pid]
        st = self.db.plugin_state(pid)
        m = f.manifest
        on = pid in self.loaded
        out: dict[str, Any] = {
            "id": pid, "folder": f.folder.name, "problems": f.problems, "enabled": on,
            "state": "invalid" if m is None else "on" if on else "error" if st is not None and st["disabled_reason"] else "off",
            "last_error": st["last_error"] if st is not None else None,
            "disabled_reason": st["disabled_reason"] if st is not None else None,
            "has_panel": (f.folder / "static" / "panel.js").is_file(),
            "has_ui": (f.folder / "static" / "ui.js").is_file(),
        }
        if m is not None:
            values = self.settings_for(pid)
            rec = self.loaded.get(pid)
            out.update(name=m.name, version=m.version, author=m.author, description=m.description,
                       homepage=m.homepage, api_version=m.api_version, permissions=m.permissions(),
                       settings=[{**s.to_dict(), "value": values.get(s.key)} for s in m.settings],
                       hooks=sorted(e for e, fns in rec.api._handlers.items() if fns) if rec else [],
                       jobs=[mins for mins, _ in rec.api._jobs] if rec else [])
        else:
            out.update(name=pid, version="", permissions={"network": [], "music": "none"}, settings=[])
        return out

    def list(self) -> list[dict[str, Any]]:
        return [self.describe(pid) for pid in sorted(self.found, key=lambda p: (self.found[p].manifest is None, p))]

    def set_enabled(self, pid: str, enabled: bool) -> dict[str, Any]:
        f = self.found.get(pid)
        if f is None:
            raise KeyError(pid)
        if enabled and f.manifest is None:
            raise ValueError("this plugin can't be switched on: " + "; ".join(f.problems))
        if enabled and self.safe_mode:
            raise ValueError("plugins are switched off for this server (PLSYNC_PLUGINS=off)")
        with self._lock:
            if enabled:
                self.db.set_plugin_state(pid, enabled=1, disabled_reason=None, last_error=None)
                if pid in self.loaded:
                    self._unload(pid)  # switching on again reloads the code
                self._load(pid)  # raises RuntimeError with the reason
            else:
                self._unload(pid)
                self.db.set_plugin_state(pid, enabled=0, disabled_reason=None)
                self.log(pid, "info", "switched off")
        return self.describe(pid)

    def set_settings(self, pid: str, values: dict[str, Any]) -> dict[str, Any]:
        f = self.found.get(pid)
        if f is None or f.manifest is None:
            raise KeyError(pid)
        st = self.db.plugin_state(pid)
        stored = json.loads(st["settings"]) if st is not None and st["settings"] else {}
        problems = []
        for key, value in values.items():
            spec = f.manifest.setting(key)
            if spec is None:
                problems.append(f"{key}: not a setting of this plugin")
                continue
            try:
                stored[key] = spec.coerce(value)
            except ValueError as exc:
                problems.append(str(exc))
        if problems:
            raise ValueError("; ".join(problems))
        self.db.set_plugin_state(pid, settings=json.dumps(stored))
        self.emit_to(pid, "settings_changed", {"settings": self.settings_for(pid)})
        return self.describe(pid)

    def emit_to(self, pid: str, event: str, data: dict[str, Any]) -> None:
        rec = self.loaded.get(pid)
        if rec is not None:
            for fn in rec.api._handlers.get(event, []):
                self._queue.put((pid, rec, event, fn, (), dict(data)))

    def log(self, pid: str, level: str, message: str) -> None:
        level = level if level in ("info", "warning", "error") else "info"
        getattr(log, "error" if level == "error" else "warning" if level == "warning" else "info")(
            "[plugin %s] %s", pid, message)
        self.db.add_plugin_log(pid, level, str(message)[:4000])
        self._logged += 1
        if self._logged % 50 == 0:
            self.db.prune_plugin_log(LOG_KEEP)

    def panel_file(self, pid: str, rel: str) -> Path | None:
        f = self.found.get(pid)
        if f is None or f.manifest is None:
            return None
        root = (f.folder / "static").resolve()
        target = (root / rel).resolve()
        return target if target.is_relative_to(root) and target.is_file() else None

    # -- songs for the API ------------------------------------------------------------------------

    def _song(self, row: Any) -> dict[str, Any]:
        from plsync.sync.db import StateDB

        t = StateDB.row_to_track(row)
        rel = row["file_path"]
        path = self.music_dir().joinpath(*Path(rel).parts) if rel else None
        return {"id": t.spotify_id, "artists": list(t.artists), "artist": t.artist_display, "title": t.title,
                "album": t.album, "duration_ms": t.duration_ms, "isrc": row["isrc"] if "isrc" in row.keys() else None,
                "status": row["status"], "file_path": rel, "path": str(path) if path else None,
                "managed": bool(row["managed"])}

    def songs(self, *, limit: int = 500, offset: int = 0) -> list[dict[str, Any]]:
        return [self._song(r) for r in self.db.songs_with_files(limit=max(1, min(limit, 5000)), offset=max(0, offset))]

    def song(self, song_id: str) -> dict[str, Any] | None:
        row = self.db.track_row(song_id)
        return self._song(row) if row is not None else None

    def playlists(self) -> list[dict[str, Any]]:
        """Every playlist, in plsync's order, with its songs' ids (songs left
        out with "never include" are not listed)."""
        out = []
        for p in self.db.playlists():
            left_out = {r["spotify_id"] for r in self.db.query(
                "SELECT spotify_id FROM playlist_exclusions WHERE playlist_id=?", (p["id"],))}
            out.append({"id": p["id"], "name": p["name"] or p["id"], "kind": p["kind"],
                        "song_ids": [sid for sid in self.db.membership(p["id"]) if sid not in left_out]})
        return out

    def decode(self, path: Path, rate: int) -> Any:
        return self._decoder(path, rate)

    @property
    def api_version(self) -> int:
        return API_VERSION


def _describe(exc: BaseException, folder: Path | None) -> str:
    """"ValueError: bad thing (plugin.py:42)": the message and the plugin's own line."""
    where = ""
    if folder is not None:
        frames = [fr for fr in traceback.extract_tb(exc.__traceback__) if fr.filename
                  and Path(fr.filename).resolve().is_relative_to(folder.resolve())]
        if frames:
            where = f" ({Path(frames[-1].filename).name}:{frames[-1].lineno})"
    return f"{type(exc).__name__}: {exc}{where}"[:2000]
