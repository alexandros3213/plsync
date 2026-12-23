"""The plsync plugin API, version 1: the ``api`` object a plugin's
``register(api)`` receives. Everything a plugin may rely on is here; the rest
of plsync can change between versions.

Permissions declared in plugin.json are enforced by these helpers (network
hosts, music read/write). A plugin is still ordinary Python running inside
the worker: it is trusted code, not sandboxed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from plsync import __version__
from plsync.plugins.manifest import API_VERSION, Manifest

if TYPE_CHECKING:
    from plsync.plugins.host import PluginHost

EVENTS = ("sync_started", "track_installed", "sync_finished", "settings_changed")
METHODS = ("GET", "POST", "PUT", "DELETE")
ROUTE_RE = re.compile(r"^[a-z0-9][a-z0-9_/-]{0,79}$")
SIDECAR_EXTS = (".lrc",)          # files plsync moves and deletes together with their song
MAX_VALUE_BYTES = 1024 * 1024     # one stored value
MIN_EVERY_MINUTES = 5


class PluginError(Exception):
    """Raise from a route to answer with this HTTP status and message."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class PermissionDenied(PermissionError):
    pass


class PluginHTTP:
    """An httpx client that only reaches the hosts listed in
    ``permissions.network`` (redirects included). Generic User-Agent, no
    personal data."""

    def __init__(self, manifest: Manifest, transport: httpx.BaseTransport | None = None) -> None:
        self._manifest = manifest
        self._client = httpx.Client(
            timeout=15, follow_redirects=True, max_redirects=5, transport=transport,
            headers={"User-Agent": f"plsync/{__version__} plugin {manifest.id} (self-hosted)"},
            event_hooks={"request": [self._check]})

    def _check(self, request: httpx.Request) -> None:
        if request.url.scheme not in ("https", "http") or not self._manifest.allows_host(request.url.host):
            raise PermissionDenied(f"plugin {self._manifest.id} may not connect to {request.url.host} "
                                   "(not in permissions.network)")

    def request(self, method: str, url: str, **kw: Any) -> httpx.Response:
        return self._client.request(method, url, **kw)

    def get(self, url: str, **kw: Any) -> httpx.Response:
        return self._client.get(url, **kw)

    def post(self, url: str, **kw: Any) -> httpx.Response:
        return self._client.post(url, **kw)

    def close(self) -> None:
        self._client.close()


class PluginAPI:
    """What a plugin sees. ``api.version`` is the API version (1)."""

    version = API_VERSION
    Error = PluginError

    def __init__(self, host: PluginHost, manifest: Manifest) -> None:
        self._host = host
        self.manifest = manifest
        self.id = manifest.id
        self.http = PluginHTTP(manifest, host.http_transport)
        self._handlers: dict[str, list[Callable[..., Any]]] = {e: [] for e in EVENTS}
        self._routes: dict[tuple[str, str], Callable[..., Any]] = {}
        self._jobs: list[tuple[float, Callable[[], Any]]] = []

    # -- registering ---------------------------------------------------------------------

    def on(self, event: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """``@api.on("track_installed")``. Handlers get keyword arguments and
        should accept ``**_`` so new fields never break them:

        - sync_started(run_id, trigger)
        - track_installed(song): a new or replaced file (see ``song()``)
        - sync_finished(run_id, status, summary, report)
        - settings_changed(settings)
        """
        if event not in EVENTS:
            raise ValueError(f"unknown event {event!r}; known: {', '.join(EVENTS)}")

        def add(fn: Callable[..., Any]) -> Callable[..., Any]:
            self._handlers[event].append(fn)
            return fn
        return add

    def every(self, minutes: float) -> Callable[[Callable[[], Any]], Callable[[], Any]]:
        """``@api.every(60)``: call the function every N minutes (at least 5)."""
        if minutes < MIN_EVERY_MINUTES:
            raise ValueError(f"every(): at least {MIN_EVERY_MINUTES} minutes")

        def add(fn: Callable[[], Any]) -> Callable[[], Any]:
            self._jobs.append((float(minutes), fn))
            return fn
        return add

    def route(self, path: str, methods: tuple[str, ...] | list[str] = ("GET",)) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """``@api.route("songs")`` answers ``/api/plugins/<id>/r/songs``. The
        function gets ``query`` (dict of strings) and ``body`` (parsed JSON or
        None) and returns something JSON can encode. Login is required."""
        if not ROUTE_RE.match(path):
            raise ValueError(f"route {path!r}: lower-case letters, digits, _ - /")
        bad = [m for m in methods if m.upper() not in METHODS]
        if bad:
            raise ValueError(f"route {path!r}: methods must be among {', '.join(METHODS)}")

        def add(fn: Callable[..., Any]) -> Callable[..., Any]:
            for m in methods:
                self._routes[(m.upper(), path)] = fn
            return fn
        return add

    def run_later(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        """Run ``fn`` soon on the plugin thread (for slow work started from a route)."""
        self._host.submit(self.id, getattr(fn, "__name__", "task"), fn, *args, **kwargs)

    # -- settings, storage, log ------------------------------------------------------------

    @property
    def settings(self) -> dict[str, Any]:
        return self._host.settings_for(self.id)

    def setting(self, key: str) -> Any:
        values = self.settings
        if key not in values:
            raise KeyError(f"{key!r} is not in plugin.json settings")
        return values[key]

    def get(self, key: str, default: Any = None) -> Any:
        raw = self._host.db.plugin_get(self.id, key)
        return default if raw is None else json.loads(raw)

    def put(self, key: str, value: Any) -> None:
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        if len(raw.encode()) > MAX_VALUE_BYTES:
            raise ValueError(f"value for {key!r} is larger than 1 MB")
        self._host.db.plugin_put(self.id, key[:200], raw)

    def delete(self, key: str) -> bool:
        return self._host.db.plugin_delete(self.id, key)

    def items(self, prefix: str = "") -> list[tuple[str, Any]]:
        return [(k, json.loads(v)) for k, v in self._host.db.plugin_items(self.id, prefix)]

    def keys(self, prefix: str = "") -> list[str]:
        return [k for k, _ in self._host.db.plugin_items(self.id, prefix)]

    def log(self, message: str, level: str = "info") -> None:
        """A line in the plugin's log on the Plugins page (info, warning, error)."""
        self._host.log(self.id, level, message)

    @property
    def data_dir(self) -> Path:
        """A folder of the plugin's own for files (caches and such)."""
        path = self._host.data_root / self.id
        path.mkdir(parents=True, exist_ok=True)
        return path

    # -- songs and files ---------------------------------------------------------------------

    def _need(self, access: str) -> None:
        order = ("none", "read", "write")
        if order.index(self.manifest.music) < order.index(access):
            raise PermissionDenied(f"plugin {self.id} needs permissions.music = \"{access}\"")

    def songs(self, *, limit: int = 500, offset: int = 0) -> list[dict[str, Any]]:
        """Songs that have a file, newest first. Each is a dict: id, artists,
        artist, title, album, duration_ms, isrc, file_path (inside the music
        folder), path (absolute), managed (downloaded by plsync: may be written)."""
        self._need("read")
        return self._host.songs(limit=limit, offset=offset)

    def song(self, song_id: str) -> dict[str, Any] | None:
        self._need("read")
        return self._host.song(song_id)

    def playlists(self) -> list[dict[str, Any]]:
        """The playlists, each a dict: id, name, kind, song_ids (in order).
        Added in plsync 4.2 (api_version 1 still)."""
        self._need("read")
        return self._host.playlists()

    def _writable(self, song: dict[str, Any] | str) -> Path:
        self._need("write")
        current = self._host.song(song if isinstance(song, str) else song["id"])
        if current is None or not current["path"]:
            raise PermissionDenied("that song has no file")
        if not current["managed"]:
            raise PermissionDenied("plugins only change files plsync downloaded, never your own files")
        return Path(current["path"])

    def write_sidecar(self, song: dict[str, Any] | str, ext: str, text: str) -> Path:
        """Write ``<song file name><ext>`` next to the song (ext: .lrc). plsync
        moves and deletes it together with the song."""
        if ext not in SIDECAR_EXTS:
            raise ValueError(f"sidecar files can be {', '.join(SIDECAR_EXTS)}")
        target = self._writable(song).with_suffix(ext)
        tmp = target.with_name(f".{target.name}.partial")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, target)
        return target

    def remove_sidecar(self, song: dict[str, Any] | str, ext: str) -> bool:
        if ext not in SIDECAR_EXTS:
            raise ValueError(f"sidecar files can be {', '.join(SIDECAR_EXTS)}")
        target = self._writable(song).with_suffix(ext)
        existed = target.exists()
        target.unlink(missing_ok=True)
        return existed

    def write_tags(self, song: dict[str, Any] | str, tags: dict[str, str | list[str] | None]) -> None:
        """Set (or, with None, remove) tags in a file plsync downloaded. FLAC:
        Vorbis comments by name; MP3: TXXX frames by name. Use write_lyrics()
        for lyrics. Only song metadata (BPM, mood, ISRC...): never anything
        about the user, the source or plsync; plsync rewrites a file's tags from
        scratch when the song's metadata changes, so these are not kept then."""
        from plsync.plugins import tags as tagio

        tagio.write_tags(self._writable(song), tags)

    def write_lyrics(self, song: dict[str, Any] | str, *, lrc: str | None = None,
                     plain: str | None = None, synced: list[tuple[float, str]] | None = None) -> None:
        """Lyrics into the file: FLAC LYRICS (the LRC text when there is one,
        else the plain text); MP3 USLT, plus SYLT when ``synced`` lines are given."""
        from plsync.plugins import tags as tagio

        tagio.write_lyrics(self._writable(song), lrc=lrc, plain=plain, synced=synced)
        # plsync keeps these lyrics when it rewrites the file's tags (it drops
        # any other lyrics, e.g. ones that came with a download).
        song_id = song if isinstance(song, str) else song["id"]
        self._host.db.set_lyrics_by(song_id, self.id if (lrc or plain or synced) else None)

    def decode(self, song: dict[str, Any] | str, rate: int = 11025) -> Any:
        """The song's audio as mono float32 samples at ``rate`` (numpy array),
        or None when it can't be decoded (needs ffmpeg)."""
        self._need("read")
        current = self._host.song(song if isinstance(song, str) else song["id"])
        if current is None or not current["path"]:
            return None
        return self._host.decode(Path(current["path"]), rate)

    def close(self) -> None:
        self.http.close()


def ffmpeg_decode(path: Path, rate: int = 11025, timeout: float = 300) -> Any:
    """Mono float32 samples via ffmpeg; None without ffmpeg or on errors."""
    import numpy as np

    if shutil.which("ffmpeg") is None or not path.is_file():
        return None
    try:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-vn", "-ac", "1",
                              "-ar", str(int(rate)), "-f", "f32le", "-"],
                             capture_output=True, timeout=timeout, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return np.frombuffer(raw, dtype="<f4").copy()
