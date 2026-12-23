"""FastAPI app: playlists, per-track status, run logs, owned review, settings,
credentials, library, stats, manual sync, health. Serves the UI from
``plsync/web/static``.

Auth: every route except ``/health`` needs the WEB_AUTH_TOKEN, sent either as
``Authorization: Bearer <token>`` or as the password of HTTP Basic auth (any
username), so a browser's built-in login prompt works for the UI. Credentials
can be written and deleted through the API but are never returned by it.
"""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import hmac
import json
import logging
import mimetypes
import re
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from plsync import __version__
from plsync.common import logging_setup
from plsync.library import index as library_index
from plsync.sync.db import OUTCOMES, StateDB
from plsync.sync.manager import ManualError, SyncBusy, SyncManager
from plsync.discovery.engine import Discovery
from plsync.discovery.sources import Deezer, SourceError
from plsync.plugins.api import PluginError
from plsync.plugins.host import RouteNotFound
from plsync import backup as backups
from plsync.notify import NotifyError
from plsync.profiles import ProfileError, Profiles
from plsync.settings_store import SettingsError
from plsync.resolve.scoring import fold
from plsync.tagging.artwork import PREVIEW_PREFIXES, CoverCache, _is_mp3, image_mime
from plsync.web import exports

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("text/javascript", ".js")


class PlaylistIn(BaseModel):
    url: str
    sync: bool = True  # read it from Spotify (or Deezer) right away
    rotation: str | None = None  # keep | replace: changes completely every week (Discover Weekly)
    discover_use: bool | None = None


class RotationIn(BaseModel):
    rotation: str | None = None


class DiscoverUseIn(BaseModel):
    use: bool


class FastIn(BaseModel):
    fast: bool


class SettingsIn(BaseModel):
    values: dict[str, Any]


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    overwrite: bool = False


class ProfileApplyIn(BaseModel):
    id: str = Field(min_length=1, max_length=80)


class ImportIn(BaseModel):
    document: dict[str, Any]
    apply: bool = False          # False: only show what would change
    settings: bool = True
    playlists: bool = True


class CredentialIn(BaseModel):
    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=500)


class SlskdConnectionIn(BaseModel):
    """Settings > Credentials > slskd. Empty secrets keep the stored ones."""
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(default=5030, ge=1, le=65535)
    https: bool = False
    api_key: str = Field(default="", max_length=500)
    web_user: str = Field(default="", max_length=200)
    web_password: str = Field(default="", max_length=500)


def slskd_url(host: str, port: int, https: bool) -> str:
    """http(s)://host:port from the form; a pasted URL is reduced to its host."""
    h = host.strip()
    for prefix in ("http://", "https://"):
        if h.lower().startswith(prefix):
            h = h[len(prefix):]
    h = h.split("/")[0].strip()
    if h.count(":") == 1:  # "slskd:5030" pasted into the host field
        h = h.split(":")[0]
    if not re.fullmatch(r"[A-Za-z0-9._-]+|\[[0-9A-Fa-f:]+\]", h or ""):
        raise ValueError("the host must be a name or an IP address, e.g. slskd or 192.168.1.5")
    return f"{'https' if https else 'http'}://{h}:{port}"


def split_slskd_url(url: str) -> dict[str, Any]:
    m = re.match(r"^(https?)://([^/:]+|\[[^\]]+\])(?::(\d+))?", url or "")
    if not m:
        return {"host": "slskd", "port": 5030, "https": False}
    return {"host": m.group(2), "port": int(m.group(3) or (443 if m.group(1) == "https" else 80)),
            "https": m.group(1) == "https"}


class OwnedDecisionIn(BaseModel):
    action: str


class PauseIn(BaseModel):
    paused: bool


class RetryIn(BaseModel):
    lower_quality: bool = False


class SkipIn(BaseModel):
    reason: str = Field(default="", max_length=500)


class LinkIn(BaseModel):
    path: str = Field(min_length=1, max_length=2000)


class ExcludeIn(BaseModel):
    excluded: bool


class NamesIn(BaseModel):
    names: list[str] = Field(default_factory=list, max_length=10)
    search: bool = False


class SongLinkIn(BaseModel):
    path: str = Field(min_length=1, max_length=2000)
    artist: str = Field(default="", max_length=300)
    title: str = Field(default="", max_length=300)
    album: str | None = Field(default=None, max_length=300)
    after: str | None = None


def _tags_of(path: Path) -> tuple[str, str, str | None]:
    """Artist, title and album from a file's own tags (empty when it has none)."""
    try:
        import mutagen

        f = mutagen.File(path, easy=True)
        tags = (f.tags or {}) if f is not None else {}
        first = lambda k: (tags.get(k) or [""])[0]  # noqa: E731
        return first("artist"), first("title"), first("album") or None
    except Exception:  # noqa: BLE001 - tags are only a convenience
        return "", "", None


MAX_UPLOAD_BYTES = 2 * 1024**3
UPLOAD_TYPES = {".flac", ".mp3", ".wav"}  # WAV is converted to FLAC


CREDENTIAL_SERVICES = ("soulseek", "navidrome", "listenbrainz", "lastfm", "acoustid", "slskd")

# Live updates (GET /api/sync/stream, server-sent events).
STREAM_TICK_S = 0.5        # how often the stream looks for a change
STREAM_ATTENTION_S = 5.0   # Review counts: looked up at most this often
STREAM_HEARTBEAT_S = 15.0  # a comment line when nothing changed, so proxies keep it open
STREAM_MAX_AGE_S = 300.0   # then the browser reconnects (EventSource does it by itself)

# Cookie login (for phones: home-screen apps handle the Basic sign-in box badly).
SESSION_COOKIE = "plsync_session"
SESSION_DAYS = 90
LOGIN_MAX_FAILS = 8        # wrong tokens per address ...
LOGIN_WINDOW_S = 900       # ... within this many seconds, then refused for a while
LOGIN_FAIL_DELAY_S = 1.0   # each wrong token waits this long
# Static folders anyone may load: no data in them, and the login page and the
# installed phone app need them before signing in. The scripts stay behind login.
PUBLIC_STATIC = ("css/", "fonts/", "sprites/", "pwa/")


def _session_sig(auth_token: str, issued: int) -> str:
    return hmac.new(auth_token.encode(), f"plsync-session:{issued}".encode(), hashlib.sha256).hexdigest()


def make_session(auth_token: str, now: float | None = None) -> str:
    issued = int(now if now is not None else time.time())
    return f"{issued}.{_session_sig(auth_token, issued)}"


def session_valid(value: str | None, auth_token: str, revoked_before: int = 0, now: float | None = None) -> bool:
    """A login cookie is valid when it was signed with the current token, is
    younger than SESSION_DAYS and was issued after the last "sign out everywhere"."""
    if not value or "." not in value:
        return False
    issued_s, _, sig = value.partition(".")
    if not issued_s.isdigit():
        return False
    issued = int(issued_s)
    now = now if now is not None else time.time()
    if issued < revoked_before or issued > now + 60 or now - issued > SESSION_DAYS * 86400:
        return False
    return hmac.compare_digest(sig, _session_sig(auth_token, issued))


def safe_next(value: str | None) -> str:
    """Where to go after signing in: only paths on this server."""
    if not value or not value.startswith("/") or value.startswith(("//", "/\\")) or "\\" in value:
        return "/"
    return value


class SisterIn(BaseModel):
    recipes: list[str] = Field(default_factory=list, max_length=3)
    size: int | None = Field(default=None, ge=1, le=200)


class OnIn(BaseModel):
    on: bool


class ManualSearchIn(BaseModel):
    query: str | None = Field(default=None, max_length=300)


class ManualPickIn(BaseModel):
    username: str = Field(min_length=1, max_length=300)
    filename: str = Field(min_length=1, max_length=2000)
    force: bool = False


class InboxIn(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


class MixtapeIn(BaseModel):
    format: str = "original"


class CleanupIn(BaseModel):
    kind: str
    paths: list[str] = Field(default_factory=list, max_length=2000)


class PluginEnabledIn(BaseModel):
    enabled: bool


class PluginSettingsIn(BaseModel):
    values: dict[str, Any]


class LoginIn(BaseModel):
    token: str = Field(min_length=1, max_length=500)
    next: str | None = Field(default=None, max_length=2000)


def _token_from_request(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() == "bearer":
        return value.strip()
    if scheme.lower() == "basic":
        try:
            decoded = base64.b64decode(value.strip()).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return None
        return decoded.partition(":")[2]
    return None


def _rows(rows: list[Any]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def create_app(
    manager: SyncManager,
    auth_token: str,
    scheduler: Any | None = None,
    *,
    store: Any | None = None,
    vault: Any | None = None,
    slskd_push: Callable[[str, str], Any] | None = None,
    on_settings_changed: Callable[[], None] | None = None,
    discovery: Discovery | None = None,
    sync_playlist: Callable[[str], None] | None = None,
    checker: Any | None = None,
    log_file: Path | None = None,
    notifier: Any | None = None,
    slskd_shares: Callable[[], dict[str, int]] | None = None,
    slskd_messages: Callable[[], int] | None = None,
    plugins: Any | None = None,
    song_plays: Callable[[], dict[str, int]] | None = None,
    slskd_uploads: Callable[[], Any] | None = None,
) -> FastAPI:
    app = FastAPI(title="plsync", docs_url=None, redoc_url=None)
    db = manager.db

    sessions = {"revoked_before": int(db.meta("session.revoked_before") or 0)}
    login_fails: dict[str, list[float]] = {}

    def signed_in(request: Request) -> bool:
        supplied = _token_from_request(request)
        if supplied is not None and hmac.compare_digest(supplied.encode(), auth_token.encode()):
            return True
        return session_valid(request.cookies.get(SESSION_COOKIE), auth_token, sessions["revoked_before"])

    def require_auth(request: Request) -> None:
        if signed_in(request):
            return
        # The UI's own requests say who they are: no browser sign-in box for them
        # (the UI shows its login page instead).
        ui = request.headers.get("x-requested-with") == "plsync"
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="unauthorized",
            headers=None if ui else {"WWW-Authenticate": 'Basic realm="plsync"'},
        )

    auth = [Depends(require_auth)]

    def need(obj: Any, what: str) -> Any:
        if obj is None:
            raise HTTPException(status_code=503, detail=f"{what} is not configured")
        return obj

    # -- health / meta ---------------------------------------------------------

    @app.get("/health")
    def health() -> dict[str, Any]:
        try:
            db.query("SELECT 1")
        except Exception as exc:  # pragma: no cover - only on a broken volume
            return JSONResponse({"status": "error", "detail": str(exc)}, status_code=503)  # type: ignore[return-value]
        return {"status": "ok", "sync_running": manager.busy}

    @app.get("/api/version", dependencies=auth)
    def version() -> dict[str, Any]:
        return {"version": __version__, "schema": db.schema_version}

    # -- playlists and tracks ----------------------------------------------------

    @app.get("/api/playlists", dependencies=auth)
    def list_playlists() -> list[dict[str, Any]]:
        out = []
        for p in db.playlists():
            row = dict(p)
            counts = db.query(
                """SELECT CASE WHEN x.spotify_id IS NULL THEN t.status ELSE 'excluded' END AS status,
                          COUNT(*) AS n FROM playlist_tracks pt
                   JOIN tracks t ON t.spotify_id = pt.spotify_id
                   LEFT JOIN playlist_exclusions x ON x.playlist_id = pt.playlist_id AND x.spotify_id = pt.spotify_id
                   WHERE pt.playlist_id=? GROUP BY 1""", (p["id"],))
            row["counts"] = {r["status"]: r["n"] for r in counts}
            # Your own files waiting for a listen: counted in "needs attention"
            # like the Review badge, which adds failed + held + these.
            row["owned_review"] = db.query(
                """SELECT COUNT(*) AS n FROM playlist_tracks pt JOIN tracks t ON t.spotify_id = pt.spotify_id
                   LEFT JOIN playlist_exclusions x ON x.playlist_id = pt.playlist_id AND x.spotify_id = pt.spotify_id
                   WHERE pt.playlist_id=? AND x.spotify_id IS NULL AND t.status='owned' AND t.owned_review=1""",
                (p["id"],))[0]["n"]
            out.append(row)
        return out

    @app.post("/api/playlists", status_code=201, dependencies=auth)
    def add_playlist(body: PlaylistIn) -> dict[str, Any]:
        try:
            pid = manager.add_playlist(body.url, rotation=body.rotation)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if body.discover_use is not None:
            manager.set_discover_use(pid, body.discover_use)
        if not body.sync:
            return {"id": pid, "sync": "none"}
        queued = manager.busy

        def run() -> None:
            # Waits for a running sync to finish, then reads just this playlist.
            try:
                manager.sync(playlist_id=pid, blocking=True, trigger="manual")
            except Exception:
                log.exception("sync of the new playlist %s crashed", pid)

        threading.Thread(target=run, name="new-playlist-sync", daemon=True).start()
        return {"id": pid, "sync": "queued" if queued else "started"}

    @app.delete("/api/playlists/{playlist_id}", dependencies=auth)
    def remove_playlist(playlist_id: str) -> dict[str, Any]:
        if not manager.remove_playlist(playlist_id):
            raise HTTPException(status_code=404, detail="no such playlist")
        return {"removed": playlist_id}

    @app.post("/api/playlists/{playlist_id}/pause", dependencies=auth)
    def pause_playlist(playlist_id: str, body: PauseIn) -> dict[str, Any]:
        if not manager.set_paused(playlist_id, body.paused):
            raise HTTPException(status_code=404, detail="no such playlist")
        return {"id": playlist_id, "paused": body.paused}

    @app.post("/api/playlists/{playlist_id}/rotation", dependencies=auth)
    def playlist_rotation(playlist_id: str, body: RotationIn) -> dict[str, Any]:
        try:
            ok = manager.set_rotation(playlist_id, body.rotation)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not ok:
            raise HTTPException(status_code=404, detail="no such Spotify playlist")
        return {"id": playlist_id, "rotation": body.rotation}

    @app.post("/api/playlists/{playlist_id}/discover", dependencies=auth)
    def playlist_discover_use(playlist_id: str, body: DiscoverUseIn) -> dict[str, Any]:
        if not manager.set_discover_use(playlist_id, body.use):
            raise HTTPException(status_code=404, detail="no such Spotify playlist")
        return {"id": playlist_id, "discover_use": body.use}

    @app.post("/api/playlists/{playlist_id}/fast", dependencies=auth)
    def playlist_fast(playlist_id: str, body: FastIn) -> dict[str, Any]:
        """Fast: MP3 320 first (no slow checks), upgraded to lossless later."""
        if not db.set_playlist_fast(playlist_id, body.fast):
            raise HTTPException(status_code=404, detail="no such playlist")
        return {"id": playlist_id, "fast": body.fast}

    @app.post("/api/metadata/refresh", dependencies=auth)
    def metadata_refresh() -> dict[str, Any]:
        return manager.refresh_metadata()

    @app.get("/api/tracks", dependencies=auth)
    def tracks(playlist_id: str | None = None) -> list[dict[str, Any]]:
        if playlist_id:
            rows = db.playlist_entries(playlist_id)
        else:
            rows = db.query("SELECT * FROM tracks ORDER BY updated_at DESC")
        out = _rows(rows)
        if playlist_id:
            _fill_quality(out)
        return out

    def _fill_quality(items: list[dict[str, Any]], limit: int = 80) -> None:
        """Files you already had (and older downloads) have no quality label
        yet, so their rows lacked the "flac 16-bit/44.1 kHz" line. Read it
        from the file once and keep it (a few per request, so a big playlist
        doesn't wait on hundreds of file reads)."""
        from plsync.resolve.slskd_client import CandidateFailed, audio_quality, inspect_audio
        todo = [d for d in items if not d.get("quality") and d.get("file_path")
                and d.get("status") in ("done", "owned")][:limit]
        for d in todo:
            path = manager.audio_path(d["spotify_id"], "file")
            if path is None:
                continue
            try:
                q = audio_quality(inspect_audio(path))
            except (CandidateFailed, OSError, ValueError):
                continue
            if q:
                db.set_quality(d["spotify_id"], q)
                d["quality"] = q

    # -- run logs ----------------------------------------------------------------

    def _run_dict(r: Any, playlist_id: str | None = None) -> dict[str, Any]:
        d = dict(r)
        d["summary"] = json.loads(d.pop("summary_json") or "null")
        d["outcomes"] = db.outcome_counts(r["id"], playlist_id)
        return d

    @app.get("/api/runs", dependencies=auth)
    def runs(limit: int = 50) -> list[dict[str, Any]]:
        return [_run_dict(r) for r in db.recent_runs(min(max(limit, 1), 500))]

    @app.get("/api/playlists/{playlist_id}/runs", dependencies=auth)
    def playlist_runs(playlist_id: str, limit: int = 50) -> list[dict[str, Any]]:
        if db.playlist(playlist_id) is None:
            raise HTTPException(status_code=404, detail="no such playlist")
        return [_run_dict(r, playlist_id) for r in db.runs_for_playlist(playlist_id, min(max(limit, 1), 500))]

    @app.get("/api/runs/{run_id}/events", dependencies=auth)
    def run_events(run_id: int, playlist_id: str | None = None,
                   outcome: str | None = None) -> dict[str, Any]:
        run = db.run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="no such run")
        if outcome and outcome not in OUTCOMES:
            raise HTTPException(status_code=422, detail=f"outcome must be one of {', '.join(OUTCOMES)}")
        return {"run": _run_dict(run, playlist_id),
                "events": _rows(db.run_events(run_id, playlist_id, outcome))}

    def _export_format(fmt: str) -> str:
        if fmt not in exports.FORMATS:
            raise HTTPException(status_code=422, detail=f"format must be one of {', '.join(exports.FORMATS)}")
        return fmt

    def _download(text: str, fmt: str, name: str) -> Response:
        return Response(text, media_type=exports.FORMATS[fmt],
                        headers={"Content-Disposition": f'attachment; filename="{name}.{fmt}"',
                                 "Cache-Control": "no-store"})

    def _names() -> dict[str, str]:
        return {p["id"]: p["name"] or p["id"] for p in db.playlists()}

    def _export_run(r: Any, playlist_id: str | None = None) -> dict[str, Any]:
        d = _run_dict(r, playlist_id)
        d["events"] = _rows(db.run_events(r["id"], playlist_id))
        return d

    @app.get("/api/runs/{run_id}/export", dependencies=auth)
    def export_run(run_id: int, format: str = "txt", playlist_id: str | None = None) -> Response:
        fmt = _export_format(format)
        run = db.run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="no such run")
        text = exports.render([_export_run(run, playlist_id)], _names(), fmt, f"plsync run #{run_id}")
        return _download(text, fmt, f"plsync-run-{run_id}")

    @app.get("/api/playlists/{playlist_id}/runs/export", dependencies=auth)
    def export_playlist_runs(playlist_id: str, format: str = "txt", limit: int = 100) -> Response:
        fmt = _export_format(format)
        pl = db.playlist(playlist_id)
        if pl is None:
            raise HTTPException(status_code=404, detail="no such playlist")
        runs = [_export_run(r, playlist_id) for r in db.runs_for_playlist(playlist_id, min(max(limit, 1), 500))]
        runs = [r for r in runs if r["events"] or r.get("playlist_id") == playlist_id]
        name = pl["name"] or playlist_id
        text = exports.render(runs, _names(), fmt, f"plsync history: {name}")
        return _download(text, fmt, f"plsync-history-{playlist_id}")

    @app.get("/api/logs/worker", dependencies=auth)
    def worker_log(format: str = "txt", lines: int = 2000) -> Response:
        fmt = _export_format(format)
        if log_file is None:
            raise HTTPException(status_code=503, detail="the worker log file is not configured")
        tail = logging_setup.tail(log_file, min(max(lines, 1), 50000))
        text = exports.render_log(tail, logging_setup.parse(tail), fmt, "plsync worker log")
        return _download(text, fmt, "plsync-worker")

    # -- owned review --------------------------------------------------------------

    @app.get("/api/review", dependencies=auth)
    def review() -> list[dict[str, Any]]:
        return _rows(db.review_queue())

    @app.post("/api/tracks/{spotify_id}/owned", dependencies=auth)
    def owned_decision(spotify_id: str, body: OwnedDecisionIn) -> dict[str, Any]:
        if body.action not in ("accept", "download"):
            raise HTTPException(status_code=422, detail="action must be accept or download")
        if not manager.owned_decision(spotify_id, body.action):
            raise HTTPException(status_code=404, detail="no owned track with that id")
        return {"spotify_id": spotify_id, "action": body.action}

    @app.post("/api/review/accept-all", dependencies=auth)
    def accept_all() -> dict[str, Any]:
        return {"accepted": manager.accept_all_owned()}

    # -- needs attention (Phase 2) ------------------------------------------------------

    def manual(fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        try:
            return fn()
        except ManualError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/attention", dependencies=auth)
    def attention() -> dict[str, Any]:
        st = manager.settings
        groups = {k: _rows(v) for k, v in db.attention(st.sync.max_attempts).items()}
        groups["owned"] = _rows(db.review_queue())
        groups["suspect"] = _rows(db.suspects())  # vision 9: downloads that may be the wrong song
        ids = {r["spotify_id"] for g in groups.values() for r in g}
        in_playlists: dict[str, list[dict[str, str]]] = {}
        for r in db.query("""SELECT pt.spotify_id, p.id, p.name FROM playlist_tracks pt
                             JOIN playlists p ON p.id = pt.playlist_id"""):
            if r["spotify_id"] in ids:
                in_playlists.setdefault(r["spotify_id"], []).append({"id": r["id"], "name": r["name"] or r["id"]})
        return {**groups, "counts": {k: len(v) for k, v in groups.items()},
                "playlists": in_playlists, "queued": len(manager._queued),
                "policy": {"max_attempts": st.sync.max_attempts, "fallback": st.quality.fallback,
                           "fallback_after": st.quality.fallback_after_attempts,
                           "formats": st.match.allowed_formats, "min_bit_depth": st.match.min_bit_depth}}

    @app.post("/api/tracks/{spotify_id}/retry", dependencies=auth)
    def retry(spotify_id: str, body: RetryIn) -> dict[str, Any]:
        return manual(lambda: manager.retry_track(spotify_id, lower_quality=body.lower_quality))

    @app.post("/api/attention/retry-failed", dependencies=auth)
    def retry_failed() -> dict[str, Any]:
        return manager.retry_all_failed()

    @app.post("/api/tracks/{spotify_id}/skip", dependencies=auth)
    def skip(spotify_id: str, body: SkipIn) -> dict[str, Any]:
        return manual(lambda: manager.skip_track(spotify_id, body.reason))

    @app.post("/api/tracks/{spotify_id}/held", dependencies=auth)
    def held(spotify_id: str, body: OwnedDecisionIn) -> dict[str, Any]:
        return manual(lambda: manager.held_decision(spotify_id, body.action))

    @app.post("/api/tracks/{spotify_id}/upgrade-now", dependencies=auth)
    def upgrade_now(spotify_id: str) -> dict[str, Any]:
        return manual(lambda: manager.upgrade_now(spotify_id))

    @app.post("/api/tracks/{spotify_id}/link", dependencies=auth)
    def link(spotify_id: str, body: LinkIn) -> dict[str, Any]:
        return manual(lambda: manager.use_library_file(spotify_id, body.path))

    @app.put("/api/tracks/{spotify_id}/upload", dependencies=auth)
    async def upload(spotify_id: str, request: Request, filename: str = "upload.flac",
                     force: bool = False) -> dict[str, Any]:
        """Raw request body = the audio file (no multipart, so no extra
        dependency); ``filename`` only gives the extension and the log text."""
        ext = Path(filename).suffix.lower()
        if ext not in UPLOAD_TYPES:
            raise HTTPException(status_code=422, detail="Only FLAC, WAV and MP3 files can be used.")
        if db.track_row(spotify_id) is None:
            raise HTTPException(status_code=404, detail="no such track")
        folder = manager.cfg.db_path.parent / "uploads"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"{spotify_id}-{uuid.uuid4().hex[:8]}{ext}"
        size = 0
        try:
            with open(dest, "wb") as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="file is larger than 2 GB")
                    out.write(chunk)
            if size == 0:
                raise HTTPException(status_code=422, detail="the upload was empty")
            result = manual(lambda: manager.use_upload(spotify_id, dest, force=force,
                                                       original_name=Path(filename).name))
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        return result

    # -- per-song menu (v3.2) ------------------------------------------------------------

    @app.post("/api/tracks/{spotify_id}/redownload", dependencies=auth)
    def redownload(spotify_id: str) -> dict[str, Any]:
        return manual(lambda: manager.redownload(spotify_id))

    @app.post("/api/tracks/{spotify_id}/delete-file", dependencies=auth)
    def delete_file(spotify_id: str) -> dict[str, Any]:
        return manual(lambda: manager.delete_file(spotify_id))

    @app.post("/api/tracks/{spotify_id}/search-now", dependencies=auth)
    def search_now(spotify_id: str) -> dict[str, Any]:
        return manual(lambda: manager.search_now(spotify_id))

    @app.put("/api/tracks/{spotify_id}/names", dependencies=auth)
    def custom_names(spotify_id: str, body: NamesIn) -> dict[str, Any]:
        return manual(lambda: manager.set_custom_queries(spotify_id, body.names, search=body.search))

    @app.post("/api/playlists/{playlist_id}/tracks/{spotify_id}/exclude", dependencies=auth)
    def exclude_track(playlist_id: str, spotify_id: str, body: ExcludeIn) -> dict[str, Any]:
        return manual(lambda: manager.set_excluded(playlist_id, spotify_id, body.excluded))

    @app.put("/api/playlists/{playlist_id}/songs", dependencies=auth)
    async def add_song_upload(playlist_id: str, request: Request, filename: str = "upload.flac",
                              artist: str = "", title: str = "", album: str = "", after: str = "",
                              force: bool = False) -> dict[str, Any]:
        """A song that isn't on Spotify: raw body = the audio file. Missing artist
        or title are taken from the file's tags."""
        ext = Path(filename).suffix.lower()
        if ext not in UPLOAD_TYPES:
            raise HTTPException(status_code=422, detail="Only FLAC, WAV and MP3 files can be used.")
        if db.playlist(playlist_id) is None:
            raise HTTPException(status_code=404, detail="no such playlist")
        folder = manager.cfg.db_path.parent / "uploads"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"new-{uuid.uuid4().hex[:8]}{ext}"
        size = 0
        try:
            with open(dest, "wb") as out:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="file is larger than 2 GB")
                    out.write(chunk)
            if size == 0:
                raise HTTPException(status_code=422, detail="the upload was empty")
            t_artist, t_title, t_album = _tags_of(dest)
            stem = re.sub(r"^\d{1,3}[\s._-]+", "", Path(filename).stem)
            n_artist, _, n_title = stem.partition(" - ") if " - " in stem else ("", "", stem)
            t_artist, t_title = t_artist or n_artist.strip(), t_title or n_title.strip()
            result = manual(lambda: manager.add_local_song(
                playlist_id, dest, artist=artist or t_artist, title=title or t_title,
                album=album or t_album, after_id=after or None, upload=True, force=force,
                original_name=Path(filename).name))
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        return result

    @app.post("/api/playlists/{playlist_id}/songs/link", dependencies=auth)
    def add_song_link(playlist_id: str, body: SongLinkIn) -> dict[str, Any]:
        path = manager.cfg.music_dir / body.path.replace("\\", "/").lstrip("/")
        t_artist, t_title, t_album = _tags_of(path) if path.is_file() else ("", "", None)
        return manual(lambda: manager.add_local_song(
            playlist_id, Path(body.path), artist=body.artist or t_artist, title=body.title or t_title,
            album=body.album or t_album, after_id=body.after, upload=False))

    @app.delete("/api/playlists/{playlist_id}/songs/{spotify_id}", dependencies=auth)
    def remove_song(playlist_id: str, spotify_id: str) -> dict[str, Any]:
        return manual(lambda: manager.remove_local_song(playlist_id, spotify_id))

    @app.get("/api/library/search", dependencies=auth)
    def library_search(q: str = "", limit: int = 30) -> list[dict[str, Any]]:
        terms = [t for t in q.lower().split() if t][:6]
        if not terms:
            return []
        where = " AND ".join(
            "(lower(path) LIKE ? OR lower(coalesce(title,'')) LIKE ? OR lower(artists_json) LIKE ?)"
            for _ in terms)
        params: list[Any] = []
        for t in terms:
            params += [f"%{t}%"] * 3
        rows = db.query(f"SELECT path, title, artists_json, album, duration_ms, fmt FROM library_files "
                        f"WHERE {where} ORDER BY path LIMIT ?", (*params, min(max(limit, 1), 100)))
        return _rows(rows)

    # -- media: listen, previews, covers -----------------------------------------------

    previews = CoverCache(manager.cfg.db_path.parent / "previews", prefixes=PREVIEW_PREFIXES,
                          kind="audio")
    covers = manager.cover_cache or CoverCache(manager.cfg.db_path.parent / "covers")

    @app.get("/api/tracks/search", dependencies=auth)
    def search_tracks(q: str = "", limit: int = 100) -> list[dict[str, Any]]:
        """Songs in any playlist whose title, artists or album contain every word
        of ``q`` (case and accents ignored)."""
        words = fold(q).split()
        if not words:
            return []
        names = {p["id"]: p["name"] or p["id"] for p in db.playlists()}
        rows = db.query(
            """SELECT t.*, GROUP_CONCAT(pt.playlist_id, char(31)) AS playlist_ids
               FROM tracks t JOIN playlist_tracks pt ON pt.spotify_id = t.spotify_id
               GROUP BY t.spotify_id ORDER BY t.title COLLATE NOCASE""")
        out = []
        for r in rows:
            try:
                people = " ".join(json.loads(r["artists_json"] or "[]"))
            except ValueError:
                people = ""
            hay = fold(f"{r['title']} {people} {r['album'] or ''}")
            if all(w in hay for w in words):
                d = dict(r)
                ids = list(dict.fromkeys((d.pop("playlist_ids") or "").split("\x1f")))
                d["playlists"] = [{"id": i, "name": names.get(i, i)} for i in ids if i]
                out.append(d)
                if len(out) >= min(max(limit, 1), 500):
                    break
        return out

    @app.get("/api/tracks/{spotify_id}/audio", dependencies=auth)
    def audio(spotify_id: str, src: str = "file") -> FileResponse:
        path = manager.audio_path(spotify_id, "held" if src == "held" else "file")
        if path is None:
            raise HTTPException(status_code=404, detail="no playable file")
        media = "audio/flac" if path.suffix.lower() == ".flac" else "audio/mpeg"
        return FileResponse(path, media_type=media, headers={"Cache-Control": "no-store"})

    def deezer_preview(ref: str) -> bytes | None:
        """Deezer preview links are signed and expire: ask for a fresh one,
        cache the MP3 by track id."""
        track_id = ref.removeprefix("deezer:")
        if not track_id.isdigit():
            return None
        cached = previews.directory / f"deezer-{track_id}.mp3"
        if cached.is_file():
            return cached.read_bytes()
        dz = Deezer()
        try:
            url = dz.preview_url(track_id)
            if not url or not url.startswith("https://cdnt-preview.dzcdn.net/"):
                return None
            r = dz.http._client.get(url)
            if r.status_code != 200 or not _is_mp3(r.content):
                return None
            previews.directory.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(r.content)
            return r.content
        except (SourceError, OSError, Exception):  # noqa: BLE001 - no preview is fine
            return None
        finally:
            dz.close()

    def any_preview(ref: str | None) -> bytes | None:
        if not ref:
            return None
        return deezer_preview(ref) if ref.startswith("deezer:") else previews.get(ref)

    @app.get("/api/tracks/{spotify_id}/preview", dependencies=auth)
    def preview(spotify_id: str) -> Response:
        row = db.track_row(spotify_id)
        data = any_preview(row["preview_url"]) if row is not None else None
        if not data:
            raise HTTPException(status_code=404, detail="Spotify has no preview for this track")
        return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/tracks/{spotify_id}/cover", dependencies=auth)
    def track_cover(spotify_id: str) -> Response:
        row = db.track_row(spotify_id)
        data = manager._cover(row) if manager.cover_cache else (
            covers.get(row["cover_url"]) if row is not None else None)
        if not data:
            raise HTTPException(status_code=404, detail="no cover")
        return Response(data, media_type=image_mime(data), headers={"Cache-Control": "private, max-age=604800"})

    @app.get("/api/playlists/{playlist_id}/image", dependencies=auth)
    def playlist_image(playlist_id: str) -> Response:
        row = db.playlist(playlist_id)
        data = covers.get(row["image_url"]) if row is not None else None
        if not data:
            raise HTTPException(status_code=404, detail="no image")
        return Response(data, media_type=image_mime(data), headers={"Cache-Control": "private, max-age=86400"})

    # -- discovery (Phase 3) -------------------------------------------------------------

    def disc() -> Discovery:
        return need(discovery, "Discovery")

    @app.get("/api/discovery", dependencies=auth)
    def discovery_page() -> dict[str, Any]:
        d = disc()
        batches = []
        for b in db.discovery_playlists():
            counts = {r["status"]: r["n"] for r in db.query(
                """SELECT t.status, COUNT(*) AS n FROM playlist_tracks pt JOIN tracks t
                   ON t.spotify_id = pt.spotify_id WHERE pt.playlist_id=? GROUP BY t.status""", (b["id"],))}
            batches.append({**dict(b), "counts": counts})
        return {"status": d.status(), "candidates": _rows(db.candidates()),
                "batches": batches, "blocked": _rows(db.blocked_artists()),
                "releases": _rows(db.releases(("new",), 100))}

    # -- Phase 7: sister mixes, Release Radar, full albums, changelog, Never forget ---------------

    def _background(name: str, fn: Callable[[], Any]) -> None:
        def run() -> None:
            try:
                fn()
            except Exception:  # noqa: BLE001 - logged; the UI shows the stored result
                log.exception("%s failed", name)
        threading.Thread(target=run, name=name, daemon=True).start()

    @app.post("/api/playlists/{playlist_id}/sister-mix", status_code=202, dependencies=auth)
    def sister_mix(playlist_id: str, body: SisterIn) -> dict[str, Any]:
        d = disc()
        if db.playlist(playlist_id) is None:
            raise HTTPException(status_code=404, detail="no such playlist")
        bad = [r for r in body.recipes if r not in d.status()["recipes"]]
        if bad:
            raise HTTPException(status_code=422, detail=f"unknown recipe {bad[0]!r}")
        if d.state.get("running"):
            return {"started": False, "message": "Discover is busy; try again in a minute"}
        _background("sister-mix", lambda: d.sister_mix(playlist_id, body.recipes, body.size))
        return {"started": True, "message": "Making a sister mix; it takes a minute or so"}

    @app.post("/api/discovery/radar", status_code=202, dependencies=auth)
    def radar_now() -> dict[str, Any]:
        d = disc()
        if d.radar_state.get("running"):
            return {"started": False, "message": "Release Radar is already checking"}
        _background("release-radar", d.release_radar)
        return {"started": True, "message": "Checking for new releases"}

    def _album(**kw: Any) -> dict[str, Any]:
        try:
            return disc().fetch_album(**kw)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except SourceError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post("/api/discovery/releases/{release_id}/{action}", dependencies=auth)
    def release_action(release_id: str, action: str) -> dict[str, Any]:
        r = db.release(release_id)
        if r is None:
            raise HTTPException(status_code=404, detail="no such release")
        if action == "dismiss":
            db.set_release_state(release_id, "dismissed")
            return {"done": True, "message": f"Hidden: {r['artist']} – {r['title']}"}
        if action == "fetch":
            return _album(album_id=release_id, artist=r["artist"], album=r["title"])
        raise HTTPException(status_code=404, detail="unknown action")

    @app.post("/api/tracks/{spotify_id}/album", dependencies=auth)
    def track_album(spotify_id: str) -> dict[str, Any]:
        row = db.track_row(spotify_id)
        if row is None:
            raise HTTPException(status_code=404, detail="no such song")
        t = StateDB.row_to_track(row)
        if not t.album and not spotify_id.startswith("dz:"):
            raise HTTPException(status_code=422, detail="this song has no album name to look for")
        return _album(song_id=spotify_id, artist=t.primary_artist, album=t.album)

    @app.post("/api/discovery/candidates/{cid}/album", dependencies=auth)
    def candidate_album(cid: str) -> dict[str, Any]:
        row = db.candidate(cid)
        if row is None:
            raise HTTPException(status_code=404, detail="that suggestion is gone")
        return _album(song_id=cid, artist=row["artist"], album=row["album"])

    @app.get("/api/playlists/{playlist_id}/changes", dependencies=auth)
    def playlist_changes(playlist_id: str, limit: int = Query(30, ge=1, le=200)) -> dict[str, Any]:
        if db.playlist(playlist_id) is None:
            raise HTTPException(status_code=404, detail="no such playlist")
        names: dict[str, dict[str, str]] = {}

        def song(sid: str) -> dict[str, str]:
            if sid not in names:
                r = db.track_row(sid)
                t = StateDB.row_to_track(r) if r is not None else None
                names[sid] = {"id": sid, "artist": t.artist_display if t else "", "title": t.title if t else sid}
            return names[sid]
        out = []
        for c in db.playlist_changes(playlist_id, limit):
            added, removed = json.loads(c["added"]), json.loads(c["removed"])
            out.append({"at": c["at"], "first": bool(c["first"]), "added_n": len(added), "removed_n": len(removed),
                        "added": [song(s) for s in added[:30]], "removed": [song(s) for s in removed[:30]]})
        nf = db.never_forget_of(playlist_id)
        return {"changes": out, "never_forget": {"id": nf["id"], "name": nf["name"]} if nf else None}

    # -- Phase 9: manual picker, Inbox, library health ------------------------------------------

    @app.post("/api/tracks/{spotify_id}/manual-search", dependencies=auth)
    def manual_search(spotify_id: str, body: ManualSearchIn) -> dict[str, Any]:
        try:
            return manager.manual_search(spotify_id, body.query)
        except ManualError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"slskd: {exc}") from exc

    @app.post("/api/tracks/{spotify_id}/manual-pick", status_code=202, dependencies=auth)
    def manual_pick(spotify_id: str, body: ManualPickIn) -> dict[str, Any]:
        if spotify_id not in manager._manual:
            raise HTTPException(status_code=422, detail="Search again first")
        if (body.username, body.filename) not in manager._manual[spotify_id]:
            raise HTTPException(status_code=422, detail="Search again first: that file isn't in the last results.")
        manager.manual_state[spotify_id] = {"state": "starting", "message": "Starting the download…"}
        _background("manual-pick", lambda: manager.manual_pick(spotify_id, body.username, body.filename,
                                                               force=body.force))
        return {"started": True}

    @app.get("/api/tracks/{spotify_id}/manual-pick", dependencies=auth)
    def manual_pick_state(spotify_id: str) -> dict[str, Any]:
        return manager.manual_state.get(spotify_id) or {"state": "none", "message": ""}

    @app.post("/api/inbox", dependencies=auth)
    def inbox(body: InboxIn) -> dict[str, Any]:
        try:
            out = manager.inbox_add(body.text)
        except ManualError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if out["added"] and sync_playlist is not None:
            sync_playlist(out["playlist_id"])
        return out

    @app.get("/api/library/health", dependencies=auth)
    def library_health() -> dict[str, Any]:
        return manager.library_health()

    @app.get("/api/library/clean-tags", dependencies=auth)
    def clean_tags_status() -> dict[str, Any]:
        return manager.clean_tags_status()

    @app.post("/api/library/clean-tags", dependencies=auth)
    def clean_tags() -> dict[str, Any]:
        return manager.start_clean_tags()

    @app.post("/api/library/cleanup", dependencies=auth)
    def library_cleanup(body: CleanupIn) -> dict[str, Any]:
        try:
            return manager.library_cleanup(body.kind, body.paths)
        except ManualError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    # -- Phase 10: mixtapes and Wrapped ------------------------------------------------------

    from plsync.mixtape import FORMATS as MIX_FORMATS
    from plsync.mixtape import MixtapeError, Mixtapes

    mixtapes = Mixtapes(db, lambda: manager.music_dir, manager.cfg.db_path.parent / "mixtapes",
                        min_free_gb=lambda: manager.cfg.min_free_gb)
    app.state.mixtapes = mixtapes

    @app.get("/api/mixtapes", dependencies=auth)
    def list_mixtapes() -> dict[str, Any]:
        return {"mixtapes": mixtapes.list(), "formats": {k: v[0] for k, v in MIX_FORMATS.items()}}

    @app.post("/api/playlists/{playlist_id}/mixtape", status_code=202, dependencies=auth)
    def make_mixtape(playlist_id: str, body: MixtapeIn) -> dict[str, Any]:
        try:
            return mixtapes.start(playlist_id, body.format)
        except MixtapeError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/mixtapes/{job_id}", dependencies=auth)
    def mixtape_state(job_id: str) -> dict[str, Any]:
        job = mixtapes.jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="that mixtape is gone (they are kept 24 hours)")
        return dict(job)

    @app.get("/api/mixtapes/{job_id}/download", dependencies=auth)
    def mixtape_download(job_id: str) -> FileResponse:
        path = mixtapes.path(job_id)
        if path is None:
            raise HTTPException(status_code=404, detail="not ready, or gone (mixtapes are kept 24 hours)")
        return FileResponse(path, media_type="application/zip", filename=mixtapes.download_name(job_id))

    @app.delete("/api/mixtapes/{job_id}", dependencies=auth)
    def mixtape_delete(job_id: str) -> dict[str, Any]:
        return {"deleted": mixtapes.delete(job_id)}

    @app.get("/api/wrapped", dependencies=auth)
    def wrapped(days: int = Query(365, ge=7, le=3650)) -> dict[str, Any]:
        from plsync import wrapped as wr

        plays, note = None, None
        if song_plays is not None:
            try:
                plays = song_plays()
            except Exception as exc:  # noqa: BLE001 - shown as a note
                note = f"Navidrome's play counts couldn't be read: {exc}"
        else:
            note = "Navidrome isn't connected, so plays aren't counted"
        return {**wr.compute(db, days=days, plays=plays), "note": note}

    @app.post("/api/playlists/{playlist_id}/never-forget", dependencies=auth)
    def never_forget(playlist_id: str, body: OnIn) -> dict[str, Any]:
        try:
            return manager.set_never_forget(playlist_id, body.on)
        except ManualError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/discovery/generate", status_code=202, dependencies=auth)
    def discovery_generate() -> dict[str, Any]:
        d = disc()
        if d.state.get("running"):
            return {"started": False, "message": "Already looking for suggestions"}
        threading.Thread(target=d.generate, name="discovery", daemon=True).start()
        return {"started": True, "message": "Looking for suggestions…"}

    @app.post("/api/discovery/batch", dependencies=auth)
    def discovery_batch() -> dict[str, Any]:
        return disc().build_batch()

    @app.post("/api/discovery/candidates/{cid}/{action}", dependencies=auth)
    def discovery_candidate(cid: str, action: str) -> dict[str, Any]:
        d = disc()
        row = db.candidate(cid)
        if row is None:
            raise HTTPException(status_code=404, detail="no such suggestion")
        if action == "pick":
            db.set_candidate_state(cid, "picked")
            return {"done": True, "message": "Added to the next batch"}
        if action == "unpick":
            db.set_candidate_state(cid, "new")
            return {"done": True, "message": "Removed from the next batch"}
        if action == "dismiss":
            db.set_candidate_state(cid, "dismissed")
            return {"done": True, "message": "Won't be suggested again"}
        if action == "block":
            db.block_artist(fold(row["artist"]), row["artist"])
            return {"done": True, "message": f"No more suggestions by {row['artist']}"}
        if action == "now":
            return d.download_now(cid)
        raise HTTPException(status_code=422, detail="action must be pick, unpick, dismiss, block or now")

    @app.delete("/api/discovery/blocked/{key}", dependencies=auth)
    def discovery_unblock(key: str) -> dict[str, Any]:
        db.unblock_artist(key)
        return {"done": True}

    @app.get("/api/discovery/candidates/{cid}/cover", dependencies=auth)
    def candidate_cover(cid: str) -> Response:
        row = db.candidate(cid)
        data = covers.get(row["cover_url"]) if row is not None and row["cover_url"] else None
        if not data:
            raise HTTPException(status_code=404, detail="no cover")
        return Response(data, media_type=image_mime(data), headers={"Cache-Control": "private, max-age=604800"})

    @app.get("/api/discovery/releases/{release_id}/cover", dependencies=auth)
    def release_cover(release_id: str) -> Response:
        row = db.release(release_id)
        data = covers.get(row["cover_url"]) if row is not None and row["cover_url"] else None
        if not data:
            raise HTTPException(status_code=404, detail="no cover")
        return Response(data, media_type=image_mime(data), headers={"Cache-Control": "private, max-age=604800"})

    @app.get("/api/discovery/candidates/{cid}/preview", dependencies=auth)
    def candidate_preview(cid: str) -> Response:
        row = db.candidate(cid)
        data = any_preview(row["preview_ref"]) if row is not None else None
        if not data:
            raise HTTPException(status_code=404, detail="no preview for this song")
        return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})

    # -- library ---------------------------------------------------------------------

    @app.get("/api/library", dependencies=auth)
    def library() -> dict[str, Any]:
        stats = db.library_stats()
        owned = db.query("SELECT COUNT(*) AS n FROM tracks WHERE status='owned'")[0]["n"]
        return {**stats, "owned_tracks": owned, "music_dir": str(manager.music_dir)}

    @app.post("/api/library/rescan", status_code=202, dependencies=auth)
    def rescan() -> dict[str, Any]:
        if manager.busy:
            raise HTTPException(status_code=409, detail="a sync is running; it rescans the library itself")

        def run() -> None:
            try:
                library_index.scan(db, manager.music_dir)
            except Exception:
                log.exception("library rescan crashed")

        threading.Thread(target=run, name="library-rescan", daemon=True).start()
        return {"started": True}

    # -- stats / progress ----------------------------------------------------------

    @app.get("/api/status", dependencies=auth)
    def status_summary() -> dict[str, Any]:
        report = manager.last_report
        next_run = None
        if scheduler is not None:
            job = scheduler.get_job("sync")
            next_run = job.next_run_time.isoformat() if job and job.next_run_time else None
        return {
            "sync_running": manager.busy,
            "stopping": bool(manager.busy and manager.progress.get("stopping")),
            "counts": db.status_counts(),
            "last_report": report.__dict__ if report else None,
            "next_scheduled_run": next_run,
            "disk": manager.disk_status(),
            "key_backup_confirmed": bool(db.meta(backups.KEY_CONFIRMED)),
        }

    @app.get("/api/stats", dependencies=auth)
    def stats() -> dict[str, Any]:
        review_n = db.query("SELECT COUNT(*) AS n FROM tracks WHERE status='owned' AND owned_review=1")[0]["n"]
        return {
            "counts": db.status_counts(),
            "playlists": len(db.playlists()),
            "review": review_n,
            "library": db.library_stats(),
            **db.activity(30),
        }

    def _copy(value: Any) -> Any:
        # the sync thread mutates these while we read; retry the copy if it raced
        for _ in range(5):
            try:
                return copy.deepcopy(value)
            except RuntimeError:
                continue
        return copy.deepcopy(value)

    @app.get("/api/sync/progress", dependencies=auth)
    def progress() -> dict[str, Any]:
        return {**_copy(manager.progress), "running": manager.busy}

    def _attention_counts() -> dict[str, Any]:
        counts = db.attention_counts()
        return {"counts": counts, "review": counts["failed"] + counts["held"] + counts["owned"]}

    @app.get("/api/attention/counts", dependencies=auth)
    def attention_counts() -> dict[str, Any]:
        return _attention_counts()

    @app.get("/api/sync/stream", dependencies=auth)
    async def sync_stream(limit: int = Query(0, ge=0, le=100_000)) -> StreamingResponse:
        """Server-sent events: "progress" whenever the sync's progress changes,
        "attention" when the Review counts change, a comment line every
        STREAM_HEARTBEAT_S otherwise. ``limit`` ends it after that many events."""
        async def events():  # noqa: ANN202
            sent, last_p, last_a, was_running = 0, None, None, None
            started = last_out = time.monotonic()
            next_a = 0.0
            yield "retry: 3000\n\n"
            while True:
                now = time.monotonic()
                p = jsonable_encoder({**_copy(manager.progress), "running": manager.busy})
                out: list[str] = []
                text = json.dumps(p, separators=(",", ":"))
                if text != last_p:
                    last_p = text
                    out.append(f"event: progress\ndata: {text}\n\n")
                if now >= next_a or p["running"] != was_running:
                    was_running, next_a = p["running"], now + STREAM_ATTENTION_S
                    a = json.dumps(await run_in_threadpool(_attention_counts), separators=(",", ":"))
                    if a != last_a:
                        last_a = a
                        out.append(f"event: attention\ndata: {a}\n\n")
                if not out and now - last_out >= STREAM_HEARTBEAT_S:
                    out.append(": still here\n\n")
                for chunk in out:
                    yield chunk
                    sent += chunk.startswith("event:")
                if out:
                    last_out = now
                if (limit and sent >= limit) or now - started >= STREAM_MAX_AGE_S:
                    return
                await asyncio.sleep(STREAM_TICK_S)

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/sync/queue", dependencies=auth)
    def sync_queue() -> dict[str, Any]:
        return _copy(manager.queue_view())

    @app.post("/sync", status_code=202, dependencies=auth)
    def trigger_sync(force: bool = False, playlist_id: str | None = None) -> dict[str, Any]:
        if manager.busy:
            raise HTTPException(status_code=409, detail="a sync is already running")

        def run() -> None:
            try:
                manager.sync(force=force, playlist_id=playlist_id, blocking=False, trigger="manual")
            except SyncBusy:
                log.info("manual sync skipped: already running")
            except Exception:
                log.exception("manual sync crashed")

        threading.Thread(target=run, name="manual-sync", daemon=True).start()
        return {"started": True, "force": force, "playlist_id": playlist_id}

    @app.post("/sync/cancel", dependencies=auth)
    def cancel_sync(hard: bool = False) -> dict[str, Any]:
        """Stop the running sync after the current song (``hard``: now).
        Playlist files are still written."""
        stopping = manager.request_cancel(hard=hard)
        return {"stopping": stopping,
                "message": "Stopping after this song" if stopping else "No sync is running"}

    # -- C-90: memory and the share-back reminder ----------------------------------------

    from plsync.mascot_state import MascotState

    c90 = MascotState(db, STATIC_DIR / "js" / "mascot-lines.json")

    @app.get("/api/mascot", dependencies=auth)
    def mascot_view() -> dict[str, Any]:
        return c90.view()

    @app.post("/api/mascot/event", dependencies=auth)
    def mascot_event(body: dict[str, Any]) -> dict[str, Any]:
        try:
            return c90.event(str(body.get("kind", "")))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/slskd/shares", dependencies=auth)
    def shares() -> dict[str, Any]:
        if slskd_shares is None:
            return {"directories": None, "files": None}
        try:
            return slskd_shares()
        except Exception as exc:  # noqa: BLE001 - only a reminder
            log.info("could not read slskd shares: %s", exc)
            return {"directories": None, "files": None}

    # -- slskd connection (Settings > Credentials > slskd) ------------------------------------

    def _slskd_in_use() -> Any:
        current = getattr(manager, "slskd_current", None)
        return current() if callable(current) else manager.settings.slskd

    @app.get("/api/slskd/connection", dependencies=auth)
    def slskd_connection() -> dict[str, Any]:
        """Where plsync reaches slskd. Never returns the key or the password."""
        v = vault
        stored = bool(v and v.is_set("slskd.username") and v.is_set("slskd.password"))
        cfg = _slskd_in_use()
        url = (v.get("slskd.username") if stored else None) or cfg.base_url
        web_set = bool(v and v.is_set("slskd_web.username") and v.is_set("slskd_web.password"))
        web_user = (v.get("slskd_web.username") if web_set else None) or cfg.web_user
        return {**split_slskd_url(url), "url": url, "source": "credentials" if stored else "env",
                "api_key_set": stored or bool(cfg.api_key), "web_user": web_user or "",
                "web_password_set": web_set or bool(cfg.web_password)}

    @app.put("/api/slskd/connection", dependencies=auth)
    def set_slskd_connection(body: SlskdConnectionIn) -> dict[str, Any]:
        v = need(vault, "credential vault")
        try:
            url = slskd_url(body.host, body.port, body.https)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        key = body.api_key.strip() or (v.get("slskd.password") if v.is_set("slskd.password") else "")             or _slskd_in_use().api_key
        if not key:
            raise HTTPException(status_code=422, detail="enter slskd's API key (web.authentication.api_keys in slskd.yml)")
        v.set("slskd.username", url)
        v.set("slskd.password", key)
        if body.web_user.strip():
            v.set("slskd_web.username", body.web_user.strip())
            if body.web_password:
                v.set("slskd_web.password", body.web_password)
            elif not v.is_set("slskd_web.password"):
                raise HTTPException(status_code=422, detail="enter the web password too, or leave both web fields empty")
        else:  # no web login: plsync only uses the API key
            v.delete("slskd_web.username")
            v.delete("slskd_web.password")
        if on_settings_changed is not None:
            on_settings_changed()
        out: dict[str, Any] = {"saved": True, "url": url}
        if checker is not None:
            try:
                out["check"] = checker.check("slskd")
            except Exception as exc:  # noqa: BLE001 - saving worked; the test is extra
                log.warning("testing slskd failed: %s", exc)
        return out

    @app.delete("/api/slskd/connection", dependencies=auth)
    def reset_slskd_connection() -> dict[str, Any]:
        """Forget the form's values: back to SLSKD_URL / SLSKD_API_KEY from .env."""
        v = need(vault, "credential vault")
        removed = [n for n in ("slskd.username", "slskd.password", "slskd_web.username", "slskd_web.password")
                   if v.delete(n)]
        db.delete_credential_check("slskd")
        if on_settings_changed is not None:
            on_settings_changed()
        return {"removed": removed}

    @app.get("/api/slskd/messages", dependencies=auth)
    def slskd_messages_view() -> dict[str, Any]:
        """Unread Soulseek messages waiting in slskd (C-90 reminds you)."""
        url = getattr(manager.settings.slskd, "public_url", "") or None
        if slskd_messages is None:
            return {"unread": None, "url": url}
        try:
            return {"unread": slskd_messages(), "url": url}
        except Exception as exc:  # noqa: BLE001 - only a reminder
            log.info("could not read slskd messages: %s", exc)
            return {"unread": None, "url": url}

    # -- Soulseek peers that failed before ------------------------------------------------

    @app.get("/api/peers", dependencies=auth)
    def peers(limit: int = 20) -> list[dict[str, Any]]:
        return _rows(db.worst_peers(min(max(limit, 1), 200)))

    @app.delete("/api/peers", dependencies=auth)
    def reset_peers() -> dict[str, Any]:
        return {"reset": db.reset_peers()}

    # -- backups -------------------------------------------------------------------------

    bdir = backups.backup_dir(manager.cfg.db_path)

    @app.get("/api/backups", dependencies=auth)
    def list_backups() -> dict[str, Any]:
        return {"keep": manager.settings.sync.backup_keep, "folder": "data/worker/backups",
                "items": backups.list_backups(bdir), "key_confirmed_at": db.meta(backups.KEY_CONFIRMED)}

    @app.post("/api/backups", status_code=201, dependencies=auth)
    def backup_now() -> dict[str, Any]:
        made = backups.make_backup(db, bdir, max(manager.settings.sync.backup_keep, 1))
        return {"name": made.name, "size": made.stat().st_size}

    @app.get("/api/backups/{name}", dependencies=auth)
    def download_backup(name: str) -> FileResponse:
        path = bdir / name
        if not backups.NAME_RE.match(name) or not path.is_file():
            raise HTTPException(status_code=404, detail="no such backup")
        return FileResponse(path, media_type="application/vnd.sqlite3", filename=name,
                            headers={"Cache-Control": "no-store"})

    @app.post("/api/backups/key-confirmed", dependencies=auth)
    def key_confirmed() -> dict[str, Any]:
        from plsync.sync.db import utcnow

        db.set_meta(backups.KEY_CONFIRMED, utcnow())
        return {"confirmed": True}

    # -- notifications -------------------------------------------------------------------

    @app.get("/api/notify", dependencies=auth)
    def notify_channels() -> dict[str, Any]:
        return {"channels": need(notifier, "notifications").channels()}

    @app.put("/api/notify/{channel}", dependencies=auth)
    def notify_save(channel: str, body: dict[str, str]) -> dict[str, Any]:
        n = need(notifier, "notifications")
        try:
            n.save(channel, body)
        except NotifyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"saved": channel, "channels": n.channels()}

    @app.delete("/api/notify/{channel}", dependencies=auth)
    def notify_delete(channel: str) -> dict[str, Any]:
        n = need(notifier, "notifications")
        try:
            n.delete(channel)
        except NotifyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"deleted": channel}

    @app.post("/api/notify/test", dependencies=auth)
    def notify_test() -> dict[str, Any]:
        n = need(notifier, "notifications")
        if not n.configured():
            raise HTTPException(status_code=422, detail="Set up a channel first.")
        return {"results": n.send("plsync test", "If you can read this, notifications work. \U0001F4FC")}

    # -- settings ----------------------------------------------------------------------

    @app.get("/api/settings", dependencies=auth)
    def get_settings() -> dict[str, Any]:
        return need(store, "settings store").describe()

    @app.put("/api/settings", dependencies=auth)
    def put_settings(body: SettingsIn) -> dict[str, Any]:
        from plsync.settings_store import SettingsError

        try:
            saved = need(store, "settings store").update(body.values)
        except SettingsError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if on_settings_changed is not None:
            on_settings_changed()
        return {"saved": saved}

    # -- profiles and settings files ----------------------------------------------------

    profiles = Profiles(db, store, manager) if store is not None else None

    def profile_call(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except (ProfileError, SettingsError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def changed() -> None:
        if on_settings_changed is not None:
            on_settings_changed()

    @app.get("/api/profiles", dependencies=auth)
    def list_profiles() -> dict[str, Any]:
        return need(profiles, "settings store").overview()

    @app.post("/api/profiles", status_code=201, dependencies=auth)
    def save_profile(body: ProfileIn) -> dict[str, Any]:
        pr = need(profiles, "settings store")
        try:
            return pr.save(body.name, overwrite=body.overwrite)
        except ProfileError as exc:
            code = 409 if "already exists" in str(exc) else 422
            raise HTTPException(status_code=code, detail=str(exc)) from exc

    @app.post("/api/profiles/apply", dependencies=auth)
    def apply_profile(body: ProfileApplyIn) -> dict[str, Any]:
        pr = need(profiles, "settings store")
        out = profile_call(lambda: pr.apply(body.id))
        changed()
        return out

    @app.delete("/api/profiles/{name}", dependencies=auth)
    def delete_profile(name: str) -> dict[str, Any]:
        if not need(profiles, "settings store").delete(name):
            raise HTTPException(status_code=404, detail="no such profile")
        return {"deleted": name}

    @app.get("/api/settings/export", dependencies=auth)
    def export_settings(playlists: bool = True) -> Response:
        doc = need(profiles, "settings store").export(playlists=playlists)
        stamp = doc["exported_at"][:10]
        return Response(json.dumps(doc, ensure_ascii=False, indent=2), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="plsync-settings-{stamp}.json"',
                                 "Cache-Control": "no-store"})

    @app.post("/api/settings/import", dependencies=auth)
    def import_settings(body: ImportIn) -> dict[str, Any]:
        pr = need(profiles, "settings store")
        if not body.apply:
            return {"preview": profile_call(lambda: pr.plan(body.document))}
        out = profile_call(lambda: pr.load(body.document, settings=body.settings, playlists=body.playlists))
        changed()
        return {"loaded": out}

    # -- credentials (write-only) --------------------------------------------------

    @app.get("/api/credentials", dependencies=auth)
    def credentials() -> dict[str, Any]:
        v = need(vault, "credential vault")
        return {"key_source": v.key_source, "items": v.status(),
                "checks": checker.status() if checker is not None else {}}

    @app.post("/api/credentials/{service}/test", dependencies=auth)
    def test_credentials(service: str) -> dict[str, Any]:
        if service not in CREDENTIAL_SERVICES:
            raise HTTPException(status_code=404, detail=f"unknown service {service!r}")
        return need(checker, "credential checker").check(service)

    @app.put("/api/credentials/{service}", dependencies=auth)
    def set_credentials(service: str, body: CredentialIn) -> dict[str, Any]:
        v = need(vault, "credential vault")
        if service not in CREDENTIAL_SERVICES:
            raise HTTPException(status_code=404, detail=f"unknown service {service!r}")
        v.set(f"{service}.username", body.username)
        v.set(f"{service}.password", body.password)
        result: dict[str, Any] = {"service": service, "saved": True}
        if service == "soulseek":
            if slskd_push is None:  # v4.1: the Soulseek login lives in slskd only
                result["slskd"] = {"ok": False, "detail": "plsync doesn't send the Soulseek login to slskd any "
                                                          "more: set it in slskd's own settings"}
            else:
                try:
                    pushed = slskd_push(body.username, body.password)
                    result["slskd"] = {"ok": pushed.ok, "state": pushed.state, "detail": pushed.detail}
                except Exception as exc:  # report, don't leak a traceback
                    log.warning("pushing the Soulseek login to slskd failed: %s", exc)
                    result["slskd"] = {"ok": False, "detail": str(exc)}
                if checker is not None:
                    ok = bool(result["slskd"]["ok"])
                    msg = ("slskd logged in with the new login" if ok
                           else f"slskd could not log in: {result['slskd'].get('detail')}")
                    checker.record("soulseek", ok, msg)
                    result["check"] = {"service": service, "ok": ok, "message": msg}
        else:
            if on_settings_changed is not None:
                on_settings_changed()
            if checker is not None:
                try:
                    result["check"] = checker.check(service)
                except Exception as exc:  # noqa: BLE001 - saving worked; the test is extra
                    log.warning("testing the %s login failed: %s", service, exc)
        return result

    @app.delete("/api/credentials/{service}", dependencies=auth)
    def delete_credentials(service: str) -> dict[str, Any]:
        v = need(vault, "credential vault")
        if service not in CREDENTIAL_SERVICES:
            raise HTTPException(status_code=404, detail=f"unknown service {service!r}")
        removed = [n for n in (f"{service}.username", f"{service}.password") if v.delete(n)]
        db.delete_credential_check(service)
        return {"service": service, "removed": removed}

    # -- plugins (Phase 6) ----------------------------------------------------------------

    def host() -> Any:
        return need(plugins, "the plugin system")

    def plugin_or_404(pid: str) -> None:
        if pid not in host().found:
            raise HTTPException(status_code=404, detail=f"no plugin {pid!r}")

    @app.get("/api/plugins", dependencies=auth)
    def list_plugins() -> dict[str, Any]:
        h = host()
        return {"plugins": h.list(), "folder": str(h.plugins_dir), "api_version": h.api_version,
                "safe_mode": h.safe_mode}

    @app.get("/api/plugins/ui", dependencies=auth)
    def plugin_uis() -> list[dict[str, Any]]:
        """Plugins that add something to the whole UI (static/ui.js), switched on."""
        if plugins is None:
            return []
        h = host()
        return [{"id": p["id"], "name": p["name"], "version": p.get("version", ""), "settings":
                 {s["key"]: s["value"] for s in p.get("settings", [])}}
                for p in h.list() if p["enabled"] and p.get("has_ui")]

    # The plugin developer guide and a template plugin, to download (v4.1).
    project_root = Path(__file__).resolve().parents[2]

    @app.get("/api/plugins/guide.md", dependencies=auth)
    def plugin_guide() -> FileResponse:
        path = project_root / "docs" / "plugins.md"
        if not path.is_file():
            raise HTTPException(status_code=404, detail="the guide is not installed (docs/plugins.md)")
        return FileResponse(path, media_type="text/markdown; charset=utf-8", filename="plsync-plugin-guide.md")

    @app.get("/api/plugins/template.zip", dependencies=auth)
    def plugin_template() -> Response:
        import io
        import zipfile

        folder = project_root / "plugins" / "my-plugin"
        if not folder.is_dir():
            raise HTTPException(status_code=404, detail="the template is not installed (plugins/my-plugin)")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(folder.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts:
                    z.write(f, f"my-plugin/{f.relative_to(folder).as_posix()}")
            guide = project_root / "docs" / "plugins.md"
            if guide.is_file():
                z.write(guide, "my-plugin/GUIDE.md")
        return Response(buf.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": 'attachment; filename="plsync-plugin-template.zip"'})

    @app.post("/api/plugins/rescan", dependencies=auth)
    def rescan_plugins() -> dict[str, Any]:
        host().scan()
        return list_plugins()

    @app.post("/api/plugins/{pid}/enabled", dependencies=auth)
    def plugin_enabled(pid: str, body: PluginEnabledIn) -> dict[str, Any]:
        plugin_or_404(pid)
        try:
            return host().set_enabled(pid, body.enabled)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.put("/api/plugins/{pid}/settings", dependencies=auth)
    def plugin_settings(pid: str, body: PluginSettingsIn) -> dict[str, Any]:
        plugin_or_404(pid)
        try:
            return host().set_settings(pid, body.values)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc).strip("'\"")) from exc

    @app.get("/api/plugins/{pid}/log", dependencies=auth)
    def plugin_log(pid: str, limit: int = Query(200, ge=1, le=1000)) -> list[dict[str, Any]]:
        plugin_or_404(pid)
        return _rows(db.plugin_log(pid, limit))

    @app.delete("/api/plugins/{pid}/log", dependencies=auth)
    def clear_plugin_log(pid: str) -> dict[str, Any]:
        plugin_or_404(pid)
        return {"cleared": db.clear_plugin_log(pid)}

    @app.get("/api/plugins/{pid}/static/{rel:path}", dependencies=auth)
    def plugin_static(pid: str, rel: str) -> FileResponse:
        path = host().panel_file(pid, rel)
        if path is None:
            raise HTTPException(status_code=404, detail="not found")
        return FileResponse(path, headers={"Cache-Control": "no-cache"})

    @app.api_route("/api/plugins/{pid}/r/{route:path}", methods=["GET", "POST", "PUT", "DELETE"], dependencies=auth)
    async def plugin_route(pid: str, route: str, request: Request) -> JSONResponse:
        body = None
        raw = await request.body()
        if raw:
            try:
                body = json.loads(raw)
            except ValueError:
                raise HTTPException(status_code=400, detail="the body must be JSON") from None
        query = dict(request.query_params)
        try:
            result = await run_in_threadpool(host().call_route, pid, request.method, route, query, body)
        except RouteNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PluginError as exc:
            raise HTTPException(status_code=exc.status if 400 <= exc.status < 600 else 500, detail=str(exc)) from exc
        return JSONResponse(jsonable_encoder(result))

    # -- UI ----------------------------------------------------------------------------

    @app.get("/static/{path:path}")
    def static(path: str, request: Request) -> FileResponse:
        root = STATIC_DIR.resolve()
        target = (root / path).resolve()
        inside = target.is_relative_to(root)
        # Decide on the resolved path, so "pwa/../js/app.js" still needs a login.
        if not (inside and target.relative_to(root).as_posix().startswith(PUBLIC_STATIC)):
            require_auth(request)
        if not inside or not target.is_file():
            raise HTTPException(status_code=404, detail="not found")
        return FileResponse(target, headers={"Cache-Control": "no-cache"})

    def _page(name: str, **headers: str) -> HTMLResponse:
        page = STATIC_DIR / name
        if not page.is_file():  # pragma: no cover - packaging error
            return HTMLResponse("<h1>plsync</h1><p>UI files are missing.</p>", status_code=500)
        return HTMLResponse(page.read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache", **headers})

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request) -> Response:
        if not signed_in(request):
            if "text/html" in request.headers.get("accept", ""):  # a browser: show the login page
                return RedirectResponse("/login", status_code=303)
            require_auth(request)
        return _page("index.html")

    # -- login (cookie) ------------------------------------------------------------------

    @app.get("/login", response_class=HTMLResponse)
    def login_page() -> HTMLResponse:
        return _page("login.html", **{"X-Frame-Options": "DENY"})

    @app.post("/login")
    async def login(body: LoginIn, request: Request) -> JSONResponse:
        who = request.client.host if request.client else "?"
        now = time.time()
        recent = [t for t in login_fails.get(who, []) if now - t < LOGIN_WINDOW_S]
        if len(recent) >= LOGIN_MAX_FAILS:
            raise HTTPException(status_code=429, detail="too many wrong tokens; try again in a few minutes")
        if not hmac.compare_digest(body.token.strip().encode(), auth_token.encode()):
            login_fails[who] = [*recent, now]
            await asyncio.sleep(LOGIN_FAIL_DELAY_S)  # slows down guessing
            raise HTTPException(status_code=401, detail="that is not the access token")
        login_fails.pop(who, None)
        resp = JSONResponse({"ok": True, "next": safe_next(body.next)})
        https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"
        resp.set_cookie(SESSION_COOKIE, make_session(auth_token), max_age=SESSION_DAYS * 86400, path="/",
                        httponly=True, samesite="strict", secure=https)
        return resp

    @app.post("/logout")
    def logout() -> JSONResponse:
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(SESSION_COOKIE, path="/")
        return resp

    @app.post("/api/sessions/revoke", dependencies=auth)
    def revoke_sessions() -> JSONResponse:
        """Sign out on every device: login cookies issued until now stop working."""
        sessions["revoked_before"] = int(time.time())
        db.set_meta("session.revoked_before", str(sessions["revoked_before"]))
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(SESSION_COOKIE, path="/")
        return resp

    # -- phone app (PWA): no data in these, so no login --------------------------------

    @app.get("/manifest.webmanifest")
    def web_manifest() -> FileResponse:
        return FileResponse(STATIC_DIR / "pwa" / "manifest.webmanifest", media_type="application/manifest+json",
                            headers={"Cache-Control": "no-cache"})

    @app.get("/sw.js")
    def service_worker() -> Response:
        # The version is part of the cache name: a new version clears the old cache.
        js = (STATIC_DIR / "pwa" / "sw.js").read_text(encoding="utf-8").replace("__PLSYNC_VERSION__", __version__)
        return Response(js, media_type="text/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

    # -- vision 9: sharing, stats, kept/wrong songs, app tokens, the apps' API --------------------
    from plsync.web import client_api

    client_api.register(app, manager, signed_in=signed_in, slskd_shares=slskd_shares,
                        slskd_uploads=slskd_uploads, mascot=c90)
    return app
