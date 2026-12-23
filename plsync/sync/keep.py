"""Kept songs and Navidrome playlist signals (vision 9, items 1 and 5).

A song from a Discover, sister-mix or weekly playlist is **kept** when you
save it to one of your own playlists:

* from the phone or desktop app ("Save to playlist" -> ``keep_song``), or
* from any Subsonic client: every sync reads your own Navidrome playlists (not
  the ones plsync writes) and keeps the Discover songs it finds there.

A kept song is never deleted by Discover's rotation, joins the "Kept"
playlist, and its file moves from ``Discovery/...`` into the normal library
folders (the next relocate, or right away).

The same pass reads the Navidrome playlist **"plsync · wrong songs"**: songs
you add there are searched again (see ``wrong.py``) and taken out of it.

Mixed into :class:`plsync.sync.manager.SyncManager`.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from plsync.sync.db import StateDB
from plsync.sync.errors import ManualError
from plsync.sync.weekly import song_key

if TYPE_CHECKING:  # pragma: no cover
    from plsync.sync.manager import SyncManager  # noqa: F401

log = logging.getLogger(__name__)

KEPT_ID, KEPT_NAME = "kept", "Kept"
PLSYNC_PREFIX = "plsync · "  # plsync's own Navidrome playlists (smart, wrong songs)
SCAN_META = "navidrome.playlists_seen"  # {"fp": Discover songs, "changed": {id: changed}}
WRONG_PLAYLIST = PLSYNC_PREFIX + "wrong songs"
STEERED_SQL = "p.kind IN ('discovery', 'sister', 'weekly') OR p.rotation IS NOT NULL"


class SongIndex:
    """Find plsync's song for a Navidrome song: MusicBrainz recording id, then
    the file path (when Navidrome reports real paths), then artist + title."""

    def __init__(self, rows: list[Any]) -> None:
        self.by_mbid: dict[str, str] = {}
        self.by_path: dict[str, str] = {}
        self.by_key: dict[str, list[str]] = {}
        import json

        for r in rows:
            sid = r["spotify_id"]
            if r["mb_recording_id"]:
                self.by_mbid.setdefault(r["mb_recording_id"], sid)
            if r["file_path"]:
                self.by_path.setdefault(_path_key(r["file_path"]), sid)
            for key in song_names(json.loads(r["artists_json"] or "[]"), r["title"]):
                self.by_key.setdefault(key, []).append(sid)

    def find(self, song: dict[str, Any]) -> list[str]:
        if song.get("mbid") and song["mbid"] in self.by_mbid:
            return [self.by_mbid[song["mbid"]]]
        if song.get("path"):
            hit = self.by_path.get(_path_key(song["path"]))
            if hit:
                return [hit]
        return list(dict.fromkeys(self.by_key.get(song_key(song.get("artist") or "", song.get("title") or ""), [])))


def song_names(artists: list[str], title: str) -> list[str]:
    """What a song goes by: the title with each artist, and with all of them
    together (Navidrome shows several artists as "A • B")."""
    return [song_key(a, title) for a in dict.fromkeys([*artists[:3], " ".join(artists)])] if artists else []


def _path_key(path: str) -> str:
    """The last three path parts, case-folded: Navidrome's paths may start at
    another root than plsync's."""
    parts = [p for p in str(path).replace("\\", "/").split("/") if p]
    return "/".join(parts[-3:]).casefold()


def plsync_written_names(playlists: list[Any], extra: tuple[str, ...] = ()) -> set[str]:
    """Names of the Navidrome playlists that come from plsync's own files
    (.m3u8 and smart playlists): those are never read as *your* playlists."""
    names = {n.casefold() for n in extra}
    for p in playlists:
        if p["name"]:
            names.add(str(p["name"]).casefold())
        if p["m3u_relpath"]:
            names.add(PurePosixPath(p["m3u_relpath"]).stem.casefold())
    return names


class KeepMixin:
    """Needs the SyncManager's db, settings, _run_or_queue, _track_or_error,
    _rewrite_playlists_of, _log_manual, _say and file helpers."""

    KEPT_ID, KEPT_NAME = KEPT_ID, KEPT_NAME
    WRONG_PLAYLIST = WRONG_PLAYLIST

    # -- keeping -------------------------------------------------------------------------

    def is_steered(self: Any, spotify_id: str) -> bool:
        """In a Discover, sister-mix or weekly playlist (what rotation may delete)."""
        return bool(self.db.query(
            f"""SELECT 1 FROM playlist_tracks pt JOIN playlists p ON p.id = pt.playlist_id
                WHERE pt.spotify_id=? AND ({STEERED_SQL}) LIMIT 1""", (spotify_id,)))

    def only_in_discover(self: Any, spotify_id: str) -> bool:
        """Not kept, and in no playlist but Discover, sister-mix and weekly
        ones: its file goes when those change."""
        rows = self.db.query(
            f"""SELECT ({STEERED_SQL}) AS steered FROM playlist_tracks pt JOIN playlists p ON p.id = pt.playlist_id
                WHERE pt.spotify_id=? AND NOT EXISTS (SELECT 1 FROM playlist_exclusions x
                      WHERE x.playlist_id = pt.playlist_id AND x.spotify_id = pt.spotify_id)""", (spotify_id,))
        return bool(rows) and all(r["steered"] for r in rows) and not self.db.is_kept(spotify_id)

    def _add_to_kept(self: Any, sids: list[str]) -> int:
        """Append songs to the "Kept" playlist; returns how many were new there."""
        self.db.add_local_playlist(KEPT_ID, KEPT_NAME, "kept")
        have = [StateDB.row_to_track(r, i) for i, r in enumerate(self.db.playlist_entries(KEPT_ID))]
        known = {t.spotify_id for t in have}
        new = []
        for sid in dict.fromkeys(sids):
            row = self.db.track_row(sid)
            if row is not None and sid not in known:
                new.append(StateDB.row_to_track(row, 0))
                known.add(sid)
        if new:
            self.db.set_membership(KEPT_ID, [replace(t, position=i) for i, t in enumerate(have + new)])
        return len(new)

    def _keep(self: Any, sids: list[str], via: str) -> list[str]:
        """Mark songs kept, add them to "Kept", move their files into the
        library now. Returns the songs that were not kept before."""
        newly = [sid for sid in dict.fromkeys(sids) if self.db.mark_kept(sid, via)]
        self._add_to_kept(list(dict.fromkeys(sids)))
        for sid in newly:
            row = self.db.track_row(sid)
            if row is not None and row["status"] == "done" and row["managed"] and row["file_path"]:
                try:
                    self._relocate_one(row)
                except Exception as exc:  # noqa: BLE001 - the next sync's relocate tries again
                    log.warning("could not move kept song %s into the library: %s", sid, exc)
            self._rewrite_playlists_of(sid)
        return newly

    def keep_song(self: Any, spotify_id: str, *, via: str = "app", playlist_id: str | None = None) -> dict[str, Any]:
        """Keep a song (vision 9 item 1). With ``playlist_id`` it is also added
        to that plsync playlist as one of your own songs (survives syncs)."""
        row = self._track_or_error(spotify_id)
        target = None
        if playlist_id:
            target = self.db.playlist(playlist_id)
            if target is None:
                raise ManualError("no such playlist")

        def apply() -> str:
            parts = []
            if target is not None and spotify_id not in self.db.membership(playlist_id):
                self.db.add_extra(playlist_id, spotify_id, None)
                parts.append(f"added to “{target['name'] or playlist_id}”")
            newly = self._keep([spotify_id], via)
            if newly:
                parts.append("kept: it stays and moves into your library")
            elif self.db.is_excluded(KEPT_ID, spotify_id):  # you took it off the list before
                self.db.set_excluded(KEPT_ID, spotify_id, False)
                self._rewrite_playlists_of(spotify_id)
                parts.append(f"back in “{KEPT_NAME}”")
            elif row["kept_at"]:
                parts.append("already kept")
            self._log_manual(spotify_id, "kept", f"kept ({via})")
            return "; ".join(parts) or "kept"
        return self._run_or_queue("Keep a song", apply)

    def _layout_kept(self: Any) -> tuple[str, str | None]:
        layout = self.settings.library.layout
        return layout, (KEPT_NAME if layout == "playlist" else None)

    # -- Navidrome playlists: kept songs and the "wrong songs" playlist ------------------------

    def _scan_navidrome_playlists(self: Any) -> None:
        """Once per sync: your own Navidrome playlists keep Discover songs;
        the "plsync · wrong songs" playlist sends songs back to be searched again."""
        factory = getattr(self, "navidrome_factory", None)
        if factory is None or not self.settings.navidrome.enabled:
            return
        try:
            nd = factory()
        except Exception as exc:  # noqa: BLE001 - Navidrome may be down: nothing changes
            log.warning("could not reach Navidrome for playlists: %s", exc)
            return
        try:
            self._scan_with(nd)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not read Navidrome's playlists: %s", exc)
        finally:
            try:
                nd.close()
            except Exception:  # noqa: BLE001
                pass

    def _scan_with(self: Any, nd: Any) -> None:
        lists = nd.playlists_full()
        ours = plsync_written_names(self.db.playlists())
        wrong = next((p for p in lists if p["name"] == WRONG_PLAYLIST), None)
        if wrong is None:
            try:
                nd.create_playlist(WRONG_PLAYLIST)
            except Exception as exc:  # noqa: BLE001 - not every account may create playlists
                log.info("could not create the %r playlist in Navidrome: %s", WRONG_PLAYLIST, exc)

        steered = self.db.query(
            f"""SELECT DISTINCT t.* FROM tracks t JOIN playlist_tracks pt ON pt.spotify_id = t.spotify_id
                JOIN playlists p ON p.id = pt.playlist_id WHERE ({STEERED_SQL}) AND t.kept_at IS NULL""")
        keep_index = SongIndex(steered) if steered else None
        # Only playlists that changed since the last look are read again, unless the
        # Discover songs changed (then a song may already be in an old playlist).
        fingerprint = hashlib.sha1(",".join(sorted(r["spotify_id"] for r in steered)).encode()).hexdigest()[:16]
        try:
            last = json.loads(self.db.meta(SCAN_META) or "{}")
        except ValueError:
            last = {}
        seen = last.get("changed", {}) if last.get("fp") == fingerprint else {}
        now_seen: dict[str, str] = {}
        to_keep: dict[str, str] = {}
        for p in lists:
            name = p["name"]
            if (p is wrong or name.casefold() in ours or name.startswith(PLSYNC_PREFIX) or not p["songs"]
                    or keep_index is None):
                continue
            now_seen[p["id"]] = p["changed"]
            if p["changed"] and seen.get(p["id"]) == p["changed"]:
                continue
            for song in nd.playlist_songs(p["id"]):
                for sid in keep_index.find(song):
                    to_keep.setdefault(sid, f"Navidrome playlist “{name}”")
        if to_keep:
            by_via: dict[str, list[str]] = {}
            for sid, via in to_keep.items():
                by_via.setdefault(via, []).append(sid)
            n = sum(len(self._keep(sids, via)) for via, sids in by_via.items())
            if n:
                self._say(f"Kept {n} Discover song(s) you saved to your own playlists in Navidrome", step=False)
        self.db.set_meta(SCAN_META, json.dumps({"fp": fingerprint, "changed": now_seen}))

        if wrong is not None and wrong["songs"]:
            self._wrong_from_navidrome(nd, wrong)
