"""Vision 9 routes: sharing, Soulseek stats, wrong/kept songs, app tokens, and
the versioned client API the phone and desktop apps use.

Two kinds of routes:

* ``/api/...`` for the web UI (the usual login: token or cookie);
* ``/api/client/v1/...`` for the apps: an **app token** (``Authorization:
  Bearer pls_...``, made under Settings -> Apps) or the usual login.

The contract is documented in ``docs/client-api.md``. Keep it backwards
compatible inside v1: add fields, never rename or remove them.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, status
from pydantic import BaseModel, Field

from plsync import __version__
from plsync.stats import poll_uploads, soulseek_stats
from plsync.sync.errors import ManualError, NotFoundError
from plsync.sync.keep import SongIndex

log = logging.getLogger(__name__)

CLIENT_API_VERSION = 1
FEATURES = ("keep", "wrong", "wrong.another_song", "lookup", "stats", "mascot", "sharing", "search", "progress",
            "file_playlists", "playlist_edit")
UPLOAD_POLL_EVERY_S = 120


class SongRef(BaseModel):
    """A song as the app knows it (from Navidrome), or plsync's own id."""
    id: str | None = Field(None, description="plsync's song id, when the app already has it")
    navidrome_id: str | None = None
    artist: str = ""
    title: str = ""
    path: str = ""
    mbid: str = ""


class KeepIn(BaseModel):
    song: SongRef
    playlist_id: str | None = None  # a plsync playlist to add it to (optional)


class WrongIn(BaseModel):
    song: SongRef
    action: str = "another_file"  # another_file | another_song
    replacement: str | None = None
    playlist_id: str | None = None


class LookupIn(BaseModel):
    songs: list[SongRef] = Field(default_factory=list, max_length=500)


class EditSong(SongRef):
    """A song to add or remove. Everything in it is only compared or looked up."""
    id: str | None = Field(None, max_length=200)
    navidrome_id: str | None = Field(None, max_length=64)
    artist: str = Field("", max_length=2000)
    title: str = Field("", max_length=2000)
    path: str = Field("", max_length=4096)
    mbid: str = Field("", max_length=100)
    position: int | None = Field(None, ge=0, description="which copy to remove, counted from 0")


class EditedPlaylist(BaseModel):
    id: str = Field(min_length=1, max_length=4200, description="as editable-playlists gives it")


class PlaylistEditIn(BaseModel):
    playlist: EditedPlaylist
    action: Literal["add", "remove"]
    songs: list[EditSong] = Field(min_length=1, max_length=500)


class PickIn(BaseModel):
    song: SongRef
    username: str
    filename: str


class ShareIn(BaseModel):
    share: bool


class TrackKeepIn(BaseModel):
    playlist_id: str | None = None


class TrackWrongIn(BaseModel):
    action: str = "another_file"
    replacement: str | None = None
    playlist_id: str | None = None


class TokenIn(BaseModel):
    name: str = Field("app", max_length=60)


def register(app: FastAPI, manager: Any, *, signed_in: Callable[[Request], bool],
             slskd_shares: Callable[[], dict[str, int]] | None = None,
             slskd_uploads: Callable[[], Any] | None = None,
             mascot: Any | None = None) -> None:
    db = manager.db
    polled = {"at": 0.0}

    def require_user(request: Request) -> None:
        if not signed_in(request):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized")

    def require_app(request: Request) -> None:
        header = request.headers.get("authorization") or ""
        if header.lower().startswith("bearer "):
            if db.client_token_id(header[7:].strip()):
                return
        if signed_in(request):
            return
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="unauthorized",
                            headers={"WWW-Authenticate": 'Bearer realm="plsync"'})

    user = [Depends(require_user)]
    client = [Depends(require_app)]

    def manual(call: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        try:
            return call()
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ManualError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def shares() -> dict[str, int] | None:
        if slskd_shares is None:
            return None
        try:
            return slskd_shares()
        except Exception as exc:  # noqa: BLE001 - stats work without it
            log.info("could not read slskd shares: %s", exc)
            return None

    def stats() -> dict[str, Any]:
        if slskd_uploads is not None and time.monotonic() - polled["at"] > UPLOAD_POLL_EVERY_S:
            polled["at"] = time.monotonic()
            poll_uploads(slskd_uploads, db)
        out = soulseek_stats(db, shares())
        if mascot is not None:
            out["mascot"] = mascot.stats_line(out)
        return out

    def resolve(song: SongRef) -> str:
        if song.id:
            if db.track_row(song.id) is None:
                raise HTTPException(status_code=404, detail="no such song in plsync")
            return song.id
        rows = db.query("SELECT spotify_id, mb_recording_id, file_path, artists_json, title FROM tracks "
                        "WHERE file_path IS NOT NULL")
        hits = SongIndex(rows).find(song.model_dump())
        if not hits:
            raise HTTPException(status_code=404, detail="plsync doesn't know this song")
        if len(hits) > 1:
            # prefer the one in a Discover playlist (what keep/wrong are about), then any
            steered = [h for h in hits if manager.is_steered(h)]
            hits = steered or hits
        return hits[0]

    def describe(sid: str) -> dict[str, Any]:
        row = db.track_row(sid)
        lists = []
        for pid in db.playlists_with_track(sid):
            p = db.playlist(pid)
            if p is not None:
                lists.append({"id": pid, "name": p["name"] or pid, "kind": p["kind"]})
        return {"id": sid, "title": row["title"], "status": row["status"], "quality": row["quality"],
                "file": row["file_path"], "kept": bool(row["kept_at"]), "discover": manager.is_steered(sid),
                "suspect": row["suspect"], "playlists": lists}

    # -- web UI: sharing ----------------------------------------------------------------------

    @app.get("/api/sharing", dependencies=user)
    def sharing_view() -> dict[str, Any]:
        out = manager.sharing_view()
        out["slskd"] = shares()
        return out

    @app.post("/api/sharing/refresh", dependencies=user)
    def sharing_refresh() -> dict[str, Any]:
        return manager.refresh_share()

    @app.post("/api/playlists/{playlist_id}/share", dependencies=user)
    def playlist_share(playlist_id: str, body: ShareIn) -> dict[str, Any]:
        return manual(lambda: manager.set_playlist_share(playlist_id, body.share))

    # -- web UI: stats, suspects, keep, wrong ---------------------------------------------------

    @app.get("/api/stats/soulseek", dependencies=user)
    def soulseek() -> dict[str, Any]:
        return stats()

    @app.get("/api/review/suspects", dependencies=user)
    def suspects() -> list[dict[str, Any]]:
        return manager.suspects_view()

    @app.post("/api/tracks/{spotify_id}/suspect/clear", dependencies=user)
    def suspect_clear(spotify_id: str) -> dict[str, Any]:
        return manual(lambda: manager.clear_suspect(spotify_id))

    @app.post("/api/tracks/{spotify_id}/keep", dependencies=user)
    def track_keep(spotify_id: str, body: TrackKeepIn) -> dict[str, Any]:
        return manual(lambda: manager.keep_song(spotify_id, via="the web UI", playlist_id=body.playlist_id))

    @app.post("/api/tracks/{spotify_id}/wrong", dependencies=user)
    def track_wrong(spotify_id: str, body: TrackWrongIn) -> dict[str, Any]:
        return manual(lambda: manager.wrong_song(spotify_id, body.action, replacement=body.replacement,
                                                 playlist_id=body.playlist_id))

    # -- web UI: app tokens ---------------------------------------------------------------------

    @app.get("/api/apps/tokens", dependencies=user)
    def tokens() -> list[dict[str, Any]]:
        return db.client_tokens()

    @app.post("/api/apps/tokens", status_code=201, dependencies=user)
    def token_new(body: TokenIn) -> dict[str, Any]:
        tid, token = db.add_client_token(body.name)
        return {"id": tid, "name": body.name, "token": token,
                "message": "Copy it now: plsync stores only a fingerprint of it."}

    @app.delete("/api/apps/tokens/{token_id}", dependencies=user)
    def token_revoke(token_id: str) -> dict[str, Any]:
        if not db.revoke_client_token(token_id):
            raise HTTPException(status_code=404, detail="no such token")
        return {"revoked": token_id}

    # -- the apps: /api/client/v1 ------------------------------------------------------------------

    @app.get("/api/client/v1/info", dependencies=client)
    def info() -> dict[str, Any]:
        nd = manager.settings.navidrome
        return {"plsync": __version__, "api": CLIENT_API_VERSION, "schema": db.schema_version,
                "features": list(FEATURES), "navidrome_url": nd.base_url if nd.enabled else None,
                "sync_running": manager.busy, "wrong_playlist": manager.WRONG_PLAYLIST,
                "kept_playlist": manager.KEPT_NAME}

    @app.get("/api/client/v1/playlists", dependencies=client)
    def playlists() -> list[dict[str, Any]]:
        out = []
        for p in db.playlists():
            n = db.query("SELECT COUNT(*) AS n FROM playlist_tracks WHERE playlist_id=?", (p["id"],))[0]["n"]
            out.append({"id": p["id"], "name": p["name"] or p["id"], "kind": p["kind"], "songs": n,
                        "share": bool(p["share"]), "m3u": p["m3u_relpath"],
                        "discover": p["kind"] in ("discovery", "sister", "weekly") or bool(p["rotation"])})
        return out

    @app.get("/api/client/v1/file-playlists", dependencies=client)
    def file_playlists() -> dict[str, Any]:
        """Playlists Navidrome imports from .m3u/.m3u8/.nsp files in the music
        folder: it rewrites their songs from the file on each scan. (Apps that
        know ``editable-playlists`` use that instead.)"""
        return {"names": manager.playlist_files.names()}

    @app.get("/api/client/v1/editable-playlists", dependencies=client)
    def editable_playlists() -> dict[str, Any]:
        """How the playlists that Navidrome fills from a file can be changed."""
        return {"playlists": manager.editable_playlists()}

    @app.post("/api/client/v1/playlist-edit", dependencies=client)
    def playlist_edit(body: PlaylistEditIn) -> dict[str, Any]:
        """Add songs to one of those playlists, or take songs out."""
        return manual(lambda: manager.edit_playlist(body.playlist.id, body.action,
                                                    [song.model_dump() for song in body.songs]))

    @app.post("/api/client/v1/lookup", dependencies=client)
    def lookup(body: LookupIn) -> list[dict[str, Any] | None]:
        rows = db.query("SELECT spotify_id, mb_recording_id, file_path, artists_json, title FROM tracks "
                        "WHERE file_path IS NOT NULL")
        index = SongIndex(rows)
        out: list[dict[str, Any] | None] = []
        for song in body.songs:
            hits = [song.id] if song.id and db.track_row(song.id) is not None else index.find(song.model_dump())
            out.append(describe(hits[0]) if hits else None)
        return out

    @app.post("/api/client/v1/keep", dependencies=client)
    def keep(body: KeepIn) -> dict[str, Any]:
        sid = resolve(body.song)
        out = manual(lambda: manager.keep_song(sid, via="an app", playlist_id=body.playlist_id))
        return {**out, "song": describe(sid)}

    @app.post("/api/client/v1/wrong", dependencies=client)
    def wrong(body: WrongIn) -> dict[str, Any]:
        sid = resolve(body.song)
        return manual(lambda: manager.wrong_song(sid, body.action, replacement=body.replacement,
                                                 playlist_id=body.playlist_id))

    @app.post("/api/client/v1/search", dependencies=client)
    def search(body: SongRef) -> dict[str, Any]:
        sid = resolve(body)
        return {"id": sid, **manual(lambda: manager.manual_search(sid))}

    @app.post("/api/client/v1/pick", dependencies=client)
    def pick(body: PickIn) -> dict[str, Any]:
        sid = resolve(body.song)
        return manual(lambda: manager.manual_pick(sid, body.username, body.filename))

    @app.get("/api/client/v1/stats", dependencies=client)
    def client_stats() -> dict[str, Any]:
        return stats()

    @app.post("/api/client/v1/mascot/event", dependencies=client)
    def mascot_event(body: dict[str, Any]) -> dict[str, Any]:
        """The apps show C-90's leech protest too: they report it was shown, or
        "Don't show again". Nothing else of C-90's state is open to app tokens."""
        kind = str(body.get("kind", ""))
        if mascot is None or kind not in ("leech_seen", "leech_off"):
            raise HTTPException(status_code=422, detail="kind must be leech_seen or leech_off")
        st = mascot.event(kind)["state"]
        return {"leech_shown": st["leech_shown"], "leech_off": st["leech_off"]}

    @app.get("/api/client/v1/progress", dependencies=client)
    def progress() -> dict[str, Any]:
        p = manager.progress
        return {"running": manager.busy, "phase": p.get("phase"), "step": p.get("step"),
                "done": p.get("done"), "total": p.get("total")}
