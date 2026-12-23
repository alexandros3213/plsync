"""The music folder: what is on disk, owned files, tags, covers, staging and
moving songs when their album changes.

Mixed into :class:`plsync.sync.manager.SyncManager`."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from plsync.library import index as library_index
from plsync.library.folder_art import scan_music_folder
from plsync.library.match import OwnedMatch, build_title_index, find_owned
from plsync.library.playlist_edit import path_key
from plsync.models import Track
from plsync.sync.base import (
    ARTWORK_BACKFILL_PER_RUN,
    PLAYABLE,
    STAGING_SWEEP_MIN_AGE_S,
    SyncReport,
    move_song_file,
    remove_song_file,
)
from plsync.sync.db import StateDB
from plsync.sync.errors import ManualError
from plsync.sync.weekly import copy_base, is_starred
from plsync.tagging.normalize import (
    disambiguate,
    library_relpath,
    retag_in_place,
    write_tags,
)

log = logging.getLogger(__name__)


class HousekeepingMixin:
    @property
    def trash_dir(self) -> Path:
        return self.cfg.db_path.parent / "trash"

    def library_health(self) -> dict[str, Any]:
        from plsync.library import health

        return {**health.report(self.db, self.music_dir, self.cfg.library_subdir),
                "trash_days": health.TRASH_DAYS}

    def clean_tags_status(self) -> dict[str, Any]:
        todo = self.db.query(
            """SELECT COUNT(*) AS n FROM tracks WHERE managed=1 AND status='done' AND file_path IS NOT NULL
               AND tags_clean IS NULL""")[0]["n"]
        return {**self._clean_job, "todo": todo}

    def start_clean_tags(self) -> dict[str, Any]:
        """Rewrite the tags of every file plsync downloaded before v4.1, so they
        carry only the song's metadata (no comments, encoder notes, the
        uploader's lyrics or pictures). Runs in the background, under the sync
        lock; your own files are never touched."""
        if self._clean_job.get("running"):
            return {"started": False, "message": "Already cleaning"}
        if not self._lock.acquire(blocking=False):
            return {"started": False, "message": "A sync is running. Try again when it has finished."}
        rows = self.db.query(
            """SELECT * FROM tracks WHERE managed=1 AND status='done' AND file_path IS NOT NULL
               AND tags_clean IS NULL""")
        self._clean_job = {"running": True, "done": 0, "total": len(rows), "failed": 0, "message": None}

        def work() -> None:
            try:
                self._clean_tags(rows)
            finally:
                self._clean_job["running"] = False
                self._unlock()

        threading.Thread(target=work, name="clean-tags", daemon=True).start()
        return {"started": True, "message": f"Cleaning the tags of {len(rows)} file{'s' if len(rows) != 1 else ''}"}

    def _clean_tags(self, rows: list[Any]) -> None:
        from plsync.tagging.normalize import upgrade_note

        today = self.today().isoformat()
        mb_ids = self.settings.sources.write_musicbrainz_ids
        for row in rows:
            sid, path = row["spotify_id"], self._abs(row["file_path"])
            try:
                if not path.is_file() or not self._inside_library(path):
                    raise OSError("file missing")
                fields: dict[str, Any] = {}
                note = upgrade_note(path)
                if note and not row["upgraded_at"]:
                    fields["upgraded_at"] = note
                lyrics_by = row["lyrics_by"] or self._plugin_lyrics(sid)
                if lyrics_by and not row["lyrics_by"]:
                    fields["lyrics_by"] = lyrics_by
                # the album cover plsync knows (cached), else the file's own front cover is kept
                cover = self._cover(row) if self.cover_cache is not None else None
                retag_in_place(path, StateDB.row_to_track(row), cover, mb_ids=mb_ids, keep_lyrics=bool(lyrics_by))
                if cover:
                    fields["art_embedded"] = 1
                self.db.mark_tags_clean(sid, today, **fields)
            except (OSError, RuntimeError, ValueError) as exc:
                self._clean_job["failed"] += 1
                log.warning("could not clean the tags of %s: %s", row["file_path"], exc)
            self._clean_job["done"] += 1
        n, bad = self._clean_job["done"] - self._clean_job["failed"], self._clean_job["failed"]
        self._clean_job["message"] = f"Cleaned {n} file{'s' if n != 1 else ''}" + (
            f"; {bad} could not be changed (see the worker log)" if bad else "")
        log.info("clean tags: %s", self._clean_job["message"])

    def _plugin_lyrics(self, spotify_id: str) -> str | None:
        """Lyrics a plugin wrote before v4.1 recorded it: the lyrics plugin
        keeps what it wrote per song."""
        raw = self.db.plugin_get("lyrics", f"song:{spotify_id}")
        try:
            return "lyrics" if raw and "tag" in (json.loads(raw).get("written") or []) else None
        except (ValueError, AttributeError):
            return None

    def library_cleanup(self, kind: str, paths: list[str]) -> dict[str, Any]:
        """Move leftovers (``orphans``) or downloaded copies of songs you have
        yourself (``duplicates``) to the trash. Only paths the health report
        lists are accepted."""
        from plsync.library import health

        def apply() -> str:
            rep = health.report(self.db, self.music_dir, self.cfg.library_subdir)
            moved = 0
            if kind == "orphans":
                allowed = {o["path"] for o in rep["orphans"]}
                for rel in paths:
                    if rel in allowed:
                        health.to_trash(self.music_dir, rel, self.trash_dir, self.today())
                        moved += 1
            elif kind == "duplicates":
                dupes = {d["path"]: d for d in rep["duplicates"]}
                for rel in paths:
                    d = dupes.get(rel)
                    if d is None:
                        continue
                    health.to_trash(self.music_dir, rel, self.trash_dir, self.today())
                    self.db.update_track(d["id"], status="owned", file_path=d["own_path"], managed=0,
                                         owned_review=0, last_error=None)
                    self._file_moved(rel, d["own_path"])
                    self._rewrite_playlists_of(d["id"])
                    moved += 1
            else:
                raise ManualError("kind must be orphans or duplicates")
            return f"Moved {moved} file(s) to the trash; they are deleted after {health.TRASH_DAYS} days"
        return self._run_or_queue("Library cleanup", apply)

    def _reconcile_disk(self, report: SyncReport) -> None:
        # done/owned but the file vanished -> look for it again
        for row in self.db.member_tracks_with_statuses(PLAYABLE):
            if not row["file_path"] or not self._abs(row["file_path"]).is_file():
                log.warning("file for %s missing on disk; re-queueing", row["spotify_id"])
                self.db.update_track(row["spotify_id"], status="pending", file_path=None,
                                     attempts=0, managed=1, owned_review=0)
        # removed earlier but back in a playlist
        for row in self.db.member_tracks_with_status("removed"):
            self._back_in_a_playlist(row)

    def _back_in_a_playlist(self, row: Any) -> None:
        """A removed song is wanted again: use its file if that is still there."""
        if row["file_path"] and self._abs(row["file_path"]).is_file():
            self.db.update_track(row["spotify_id"], status="done" if row["managed"] else "owned")
        else:
            self.db.update_track(row["spotify_id"], status="pending", file_path=None,
                                 attempts=0, managed=1)

    def _prune_orphans(self, report: SyncReport) -> None:
        starred: set[str] | None | bool = False  # False = not loaded yet
        orphans = self.db.orphan_tracks()
        yours = self._files_to_keep() if orphans else set()
        for row in orphans:
            sid, rel = row["spotify_id"], row["file_path"]
            if rel and path_key(rel) in yours:
                self._removed_reason[sid] = "file kept: you kept the song, or added it to a playlist file"
                self.db.update_track(sid, status="removed")
                continue
            if sid in self._rotated_out:  # last week's song of a "replace" playlist
                if starred is False:
                    starred = self._starred_keys()
                track = StateDB.row_to_track(row)
                if not rel or not row["managed"]:
                    why = "file kept: it is your own file" if rel else "it had no file"
                elif starred is None:
                    why = "file kept: Navidrome's stars could not be read"
                elif is_starred(track.artists, track.title, starred):  # type: ignore[arg-type]
                    why = "file kept: you starred it in Navidrome"
                else:
                    path = self._abs(rel)
                    if self._inside_library(path):
                        remove_song_file(path)
                        self._prune_empty_dirs(path.parent)
                        report.removed_files += 1
                        log.info("deleted %s (last week's song of %s)", rel, self._rotated_out[sid])
                        self._removed_reason[sid] = "last week's song; file deleted"
                        self.db.update_track(sid, status="removed", file_path=None)
                        continue
                    why = "file kept: it is outside the library folder"
                self._removed_reason[sid] = f"last week's song; {why}"
                self.db.update_track(sid, status="removed")
                continue
            if self.cfg.delete_removed and rel and row["managed"]:
                path = self._abs(rel)
                if self._inside_library(path):
                    remove_song_file(path)
                    self._prune_empty_dirs(path.parent)
                    report.removed_files += 1
                    log.info("deleted %s (no longer in any playlist)", rel)
                    self.db.update_track(sid, status="removed", file_path=None)
                    continue
                log.error("refusing to delete %s: outside library root", path)
            self.db.update_track(sid, status="removed")

    def _prune_empty_dirs(self, directory: Path) -> None:
        root = self.library_root.resolve()
        current = directory.resolve()
        while current != root and current.is_relative_to(root):
            try:
                current.rmdir()  # only succeeds when empty
            except OSError:
                return
            current = current.parent

    def _owned_candidates(self) -> list[Any]:
        rows = self.db.member_tracks_with_statuses(("pending", "failed"))
        return [r for r in rows if not r["skip_owned"]]

    def _match_owned(self, report: SyncReport) -> None:
        lib = self.settings.library
        if not lib.owned_check or lib.owned_action == "always_download":
            return
        rows = self._owned_candidates()
        tolerance = self.settings.match.duration_tolerance_s
        managed = self.db.managed_paths()

        lookup: Callable[[Track], OwnedMatch | None]
        source = lib.owned_source
        if source == "navidrome" and self.owned_source_factory is not None:
            nd = self.owned_source_factory(self.settings)

            def lookup(track: Track) -> OwnedMatch | None:
                items = [i for i in nd.candidates(track) if i.path not in managed]
                return find_owned(track, items, mode=lib.owned_match, duration_tolerance_s=tolerance)
        else:
            if source == "navidrome":
                log.warning("Navidrome owned-check is not available; scanning the folder instead")
            library_index.scan(self.db, self.music_dir)
            index = build_title_index(library_index.load_items(self.db, exclude=managed))

            def lookup(track: Track) -> OwnedMatch | None:
                return find_owned(track, index, mode=lib.owned_match, duration_tolerance_s=tolerance)

        self._phase("library", len(rows),
                    f"Checking your music folder for {len(rows)} track(s) you may already have"
                    if rows else None)
        for row in rows:
            track = StateDB.row_to_track(row)
            self.progress.update(current=f"{track.artist_display} - {track.title}")
            try:
                match = lookup(track)
            except Exception as exc:  # a broken source must not stop downloads
                log.warning("owned-check failed for %s: %s", track.spotify_id, exc)
                match = None
            self._tick()
            if match is None:
                continue
            path = self._abs(match.item.path)
            if not path.is_file():
                continue
            self.db.update_track(
                track.spotify_id, status="owned", file_path=match.item.path, managed=0,
                owned_review=1 if lib.owned_action == "use_and_review" else 0,
                attempts=0, last_error=None, next_attempt_at=None,
            )
            self._outcomes[track.spotify_id] = ("owned", f"found {match.item.path} ({match.reason})")
            report.owned += 1
            self._say(f"Already have {track.artist_display} – {track.title} ({match.item.path})",
                      step=False)
            log.info("owned: %s - %s -> %s (%s)", track.artist_display, track.title,
                     match.item.path, match.reason)

    def _backfill_artwork(self, report: SyncReport) -> None:
        """Embed the Spotify cover into files installed before covers were kept."""
        if self.cover_cache is None:
            return
        rows = self.db.tracks_needing_artwork(ARTWORK_BACKFILL_PER_RUN)
        self._phase("artwork", len(rows),
                    f"Adding album covers to {len(rows)} earlier download(s)" if rows else None)
        for row in rows:
            track = StateDB.row_to_track(row)
            self.progress.update(current=f"{track.artist_display} - {track.title}")
            path = self._abs(row["file_path"])
            cover = self._cover(row)
            if cover and path.is_file() and self._inside_library(path):
                try:
                    retag_in_place(path, track, cover, mb_ids=self.settings.sources.write_musicbrainz_ids,
                                   keep_lyrics=bool(row["lyrics_by"]))
                except (OSError, RuntimeError) as exc:
                    log.warning("could not add the cover to %s: %s", row["file_path"], exc)
                else:
                    self.db.update_track(track.spotify_id, art_embedded=1)
                    report.artwork += 1
            self._tick()
        if report.artwork:
            log.info("embedded album covers into %d file(s)", report.artwork)

    def _check_folder_art(self, report: SyncReport) -> None:
        """Warn about cover/folder/front images in folders that mix albums.
        Never deletes anything: the images may be the user's."""
        files: dict[str, str | None] = {r["path"]: r["album"] for r in self.db.library_files()}
        for r in self.db.query(
                "SELECT file_path, album FROM tracks WHERE file_path IS NOT NULL"):
            files.setdefault(r["file_path"], r["album"])
        try:
            issues = scan_music_folder(self.music_dir, files.items())
        except OSError as exc:
            log.warning("could not check folder cover images: %s", exc)
            return
        for issue in issues:
            log.warning("shared folder cover: %s", issue.message())
            self._say(f"Cover warning: {issue.message()}", step=False)
            report.folder_art.append({"folder": issue.folder, "images": issue.images,
                                      "albums": issue.albums})

    @property
    def hold_dir(self) -> Path:
        return self.cfg.db_path.parent / "held"

    @property
    def staging_dir(self) -> Path:
        return self.settings.slskd.staging_dir

    def _remove_empty_staging_dirs(self, directory: Path) -> None:
        """slskd makes one folder per remote album; drop it once it is empty."""
        try:
            root = self.staging_dir.resolve()
            current = directory.resolve()
        except OSError:
            return
        while current != root and current.is_relative_to(root):
            try:
                current.rmdir()  # only succeeds when empty
            except OSError:
                return
            current = current.parent

    def _sweep_staging(self) -> None:
        """Remove empty folders left in the staging dir by earlier runs. Only
        folders untouched for 10 minutes, so one slskd just created is kept."""
        root = self.staging_dir
        if not root.is_dir():
            return
        cutoff = time.time() - STAGING_SWEEP_MIN_AGE_S
        removed = 0
        for dirpath, _dirnames, _files in sorted(os.walk(root), key=lambda w: -len(w[0])):
            d = Path(dirpath)
            if d == root:
                continue
            try:
                if d.stat().st_mtime < cutoff and not any(d.iterdir()):
                    d.rmdir()
                    removed += 1
            except OSError:
                continue
        if removed:
            log.info("removed %d empty folder(s) from %s", removed, root)

    def _taken_library_paths(self, spotify_id: str) -> set[str]:
        """Library-relative paths owned by other tracks."""
        prefix = f"{self.cfg.library_subdir.strip('/')}/" if self.cfg.library_subdir else ""
        return {p[len(prefix):] for p in self.db.file_paths_except(spotify_id) if p.startswith(prefix)}

    def _relocate_changed(self, report: SyncReport) -> None:
        """If metadata changed (e.g. album learned by enrichment, or a title
        fixed on Spotify), retag the file and move it to its new path. Only
        files the worker installed are touched. Kept Discover songs move from
        Discovery/ into the library this way too."""
        for row in self.db.member_tracks_with_status("done"):
            if self._relocate_one(row):
                report.relocated += 1

    def _relocate_one(self, row: Any) -> str | None:
        """Retag and move one managed file to where it belongs now; returns
        the new music path when it moved."""
        current_rel = row["file_path"]
        if not current_rel or not row["managed"]:
            return None
        current = self._abs(current_rel)
        if not current.is_file():
            return None
        track = StateDB.row_to_track(row)
        mb_ids = self.settings.sources.write_musicbrainz_ids
        keep_lyrics = bool(row["lyrics_by"])
        if row["retag"]:  # metadata changed (e.g. MusicBrainz): rewrite tags in place
            try:
                write_tags(current, track, mb_ids=mb_ids, keep_lyrics=keep_lyrics)
                self.db.update_track(track.spotify_id, retag=0)
            except (OSError, RuntimeError) as exc:
                log.warning("could not retag %s: %s", current_rel, exc)
        want = library_relpath(track, current.suffix, *self._layout_for(track.spotify_id))
        if str(want) in self._taken_library_paths(track.spotify_id):
            want = disambiguate(want, track.spotify_id)
        want_music_rel = self._music_rel(want)
        if want_music_rel == current_rel:
            return None
        dest = self._abs(want_music_rel)
        if dest.exists():
            want = disambiguate(want, track.spotify_id)
            want_music_rel = self._music_rel(want)
            dest = self._abs(want_music_rel)
            if want_music_rel == current_rel or dest.exists():
                return None
        try:
            write_tags(current, track, mb_ids=mb_ids, keep_lyrics=keep_lyrics)  # tag-only change; keeps the cover
            dest.parent.mkdir(parents=True, exist_ok=True)
            move_song_file(current, dest)
        except (OSError, RuntimeError) as exc:
            log.warning("could not relocate %s: %s", current_rel, exc)
            return None
        self._prune_empty_dirs(current.parent)
        self.db.update_track(track.spotify_id, file_path=want_music_rel)
        self._file_moved(current_rel, want_music_rel)
        log.info("relocated %s -> %s", current_rel, want_music_rel)
        return want_music_rel

    def _layout_for(self, spotify_id: str) -> tuple[str, str | None]:
        first = self.db.first_playlist(spotify_id)
        if first is not None and (first["kind"] in ("discovery", "sister") or first["rotation"]
                                  or first["kind"] == "weekly") and self.db.is_kept(spotify_id):
            return self._layout_kept()  # kept: into the normal library folders (vision 9)
        if first is not None and first["kind"] in ("discovery", "sister"):
            return "discovery", first["name"]  # Discovery/<batch or sister mix>/Artist - Title
        if first is not None and (first["rotation"] or first["kind"] == "weekly"):
            # Discover Weekly/<year>/Artist - Title (a copy keeps its playlist's folder)
            base = copy_base(first["name"] or "") if first["kind"] == "weekly" else first["name"]
            year = (first["week_of"] or self.today().isoformat())[:4]
            return "weekly", f"{base or 'Weekly'}/{year}"
        layout = self.settings.library.layout
        playlist = first["name"] if layout == "playlist" and first is not None else None
        return layout, playlist

    def _cover(self, row: Any) -> bytes | None:
        """Cover bytes in the preferred order (MusicBrainz's Cover Art Archive
        or Spotify), the other one as the fallback."""
        if self.cover_cache is None or row is None:
            return None
        urls = [row["mb_cover_url"], row["cover_url"]]
        if self.settings.sources.cover_source == "spotify":
            urls.reverse()
        for url in urls:
            data = self.cover_cache.get(url) if url else None
            if data:
                return data
        return None
