"""What you do to one song from the web UI or an app: pick a file, upload your own,
skip, retry, search again, delete, leave out, add or remove a local song.
Each action is checked at once (so you get an error straight away), then applied
under the sync lock. While a sync runs it waits in a queue (``_run_or_queue``) and
is applied when that sync ends; the UI says so.

Mixed into :class:`plsync.sync.manager.SyncManager`."""

from __future__ import annotations

import json
import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

from plsync.models import Track
from plsync.resolve.slskd_client import (
    CandidateFailed,
    audio_quality,
    flac_md5,
    inspect_audio,
)
from plsync.sync.base import (
    PLAYABLE,
    remove_song_file,
)
from plsync.sync.db import StateDB
from plsync.sync.errors import ManualError, SyncBusy
from plsync.tagging.normalize import (
    install,
)

log = logging.getLogger(__name__)


class ManualMixin:
    def owned_decision(self, spotify_id: str, action: str) -> bool:
        """``accept``: keep using the owned file. ``download``: fetch it from
        Soulseek anyway (the owned file is left untouched)."""
        row = self.db.track_row(spotify_id)
        if row is None or row["status"] != "owned":
            return False
        if action == "accept":
            self.db.update_track(spotify_id, owned_review=0)
        elif action == "download":
            self.db.update_track(spotify_id, status="pending", file_path=None, managed=1,
                                 owned_review=0, skip_owned=1, attempts=0, last_error=None,
                                 next_attempt_at=None)
        else:
            raise ValueError(f"unknown action {action!r}")
        self._rewrite_m3us(self.db.playlists_with_track(spotify_id))
        return True

    def accept_all_owned(self) -> int:
        n = self.db.accept_all_owned()
        if n:
            self._rewrite_m3us([p["id"] for p in self.db.playlists()])
        return n

    def manual_search(self, spotify_id: str, query: str | None = None) -> dict[str, Any]:
        """A live Soulseek search for one song: every file, with why the rules
        would reject it."""
        from plsync.resolve.scoring import build_queries
        from plsync.resolve.slskd_client import manual_results

        row = self._track_or_error(spotify_id)
        track = StateDB.row_to_track(row)
        q = (query or "").strip() or build_queries(track)[0]
        responses = self.resolver.search(q)
        results = manual_results(track, responses, self.settings.match)
        self._manual[spotify_id] = {(r["username"], r["filename"]): r for r in results}
        return {"query": q, "peers": len(responses), "files": len(results), "results": results[:400]}

    def manual_pick(self, spotify_id: str, username: str, filename: str, *, force: bool = False) -> dict[str, Any]:
        """Download that exact file (validated; ``force`` relaxes the format,
        quality and length rules) and use it for the song."""
        from plsync.resolve.scoring import Candidate

        row = self._track_or_error(spotify_id)
        r = (self._manual.get(spotify_id) or {}).get((username, filename))
        if r is None:
            raise ManualError("Search again first: that file isn't in the last results.")
        track = StateDB.row_to_track(row)
        cand = Candidate(username=username, filename=filename, size=r["size"], extension=r["ext"],
                         bitrate=r["bitrate"], is_vbr=False, length_s=r["length_s"], free_slot=r["free_slot"],
                         queue_length=r["queue"], upload_speed=r["speed"], title_score=0, artist_score=0,
                         bit_depth=r["bit_depth"], sample_rate=r["sample_rate"])
        match = self.settings.match
        if force:
            match = replace(match, allowed_formats=["flac", "mp3", "wav"], min_bit_depth=0, min_sample_rate=0,
                            min_mp3_bitrate_kbps=0, min_vbr_bitrate_kbps=0, duration_tolerance_s=36000.0)
        self.manual_state[spotify_id] = {"state": "downloading", "message": f"Downloading from {username}…"}

        def apply() -> str:
            try:
                resolved = self.resolver.download_and_validate(track, cand, match=match,
                                                               fake_mode="keep" if force else None)
            except Exception as exc:  # noqa: BLE001 - shown in the picker
                msg = f"That file didn't work: {exc}"
                self.manual_state[spotify_id] = {"state": "failed", "message": msg}
                return msg
            rel = self._install_file(spotify_id, resolved.path, resolved.audio, source="soulseek", who=username)
            self.db.update_track(spotify_id, src_user=username, src_file=filename, src_size=cand.size, attempts=0)
            self._log_manual(spotify_id, "downloaded", f"you picked {filename} from {username}"
                                                       + (" (rules relaxed)" if force else ""))
            msg = f"Downloaded and installed: {rel}"
            self.manual_state[spotify_id] = {"state": "done", "message": msg}
            return msg
        out = self._run_or_queue(f"Download {track.title} from {username}", apply)
        if not out["done"]:
            self.manual_state[spotify_id] = {"state": "queued", "message": out["message"]}
        return {**out, **self.manual_state[spotify_id]}

    def inbox_add(self, text: str) -> dict[str, Any]:
        from plsync.ingest.inbox import Inbox

        if self.deezer_factory is None:
            raise ManualError("The Inbox needs Deezer to find songs")
        dz = self.deezer_factory()
        box = Inbox(dz, self.scraper if hasattr(self.scraper, "track") else None)
        try:
            res = box.read(text)
        finally:
            box.close()
            dz.close()
        self.db.add_local_playlist(self.INBOX_ID, self.INBOX_NAME, "inbox")
        have = [StateDB.row_to_track(r, i) for i, r in enumerate(self.db.playlist_entries(self.INBOX_ID))]
        known = {t.spotify_id for t in have}
        new = [t for t in res.tracks if not (t.spotify_id in known or known.add(t.spotify_id))]
        if new:
            self.db.set_membership(self.INBOX_ID, [replace(t, position=i) for i, t in enumerate(have + new)])
        msg = (f"Added {len(new)} song(s) to the Inbox" if new else "Nothing new for the Inbox")
        if res.problems:
            msg += f"; {len(res.problems)} not added"
        return {"added": len(new), "playlist_id": self.INBOX_ID, "problems": res.problems, "message": msg,
                "songs": [{"id": t.spotify_id, "artist": t.artist_display, "title": t.title} for t in new[:50]]}

    def _run_or_queue(self, label: str, apply: Callable[[], str], *, wait_s: float = 0.0) -> dict[str, Any]:
        """Do it now, or when the running sync ends. ``wait_s``: how long another
        action (not a sync) may take to finish first."""
        if self._lock.acquire(timeout=0 if self.progress.get("running") else wait_s):
            try:
                return {"done": True, "message": apply()}
            finally:
                self._unlock()
        with self._queued_lock:
            self._queued.append((label, apply))
        return {"done": False, "message": f"{label}: a sync is running, so this is applied "
                                          "as soon as it finishes"}

    def _unlock(self) -> None:
        """Let go of the sync lock, after doing what was asked for meanwhile."""
        try:
            self._apply_queued()
        finally:
            self._lock.release()

    def _apply_queued(self) -> None:
        with self._queued_lock:
            queued, self._queued = self._queued, []
        for label, apply in queued:
            try:
                self._say(f"{label}: {apply()}", step=False)
            except Exception as exc:  # noqa: BLE001 - one bad action must not stop the rest
                log.exception("queued action %s failed", label)
                self._say(f"{label} failed: {exc}", step=False)

    def _track_or_error(self, spotify_id: str) -> Any:
        row = self.db.track_row(spotify_id)
        if row is None or not self.db.playlists_with_track(spotify_id):
            raise ManualError("no such track in any playlist")
        return row

    def _log_manual(self, spotify_id: str, outcome: str, reason: str) -> None:
        """Manual decisions appear in Logs as a small "manual" run."""
        row = self.db.track_row(spotify_id)
        if row is None:
            return
        track = StateDB.row_to_track(row)
        run_id = self.db.start_run("manual", None)
        self.db.add_run_events(run_id, [
            {"playlist_id": pid, "spotify_id": spotify_id, "position": None,
             "artist": track.artist_display, "title": track.title, "outcome": outcome,
             "reason": reason[:500]}
            for pid in self.db.playlists_with_track(spotify_id)])
        self.db.finish_run(run_id, "ok", {"manual": outcome})

    def _drop_held(self, spotify_id: str) -> None:
        held = self.db.held_file(spotify_id)
        if held is not None:
            Path(held["path"]).unlink(missing_ok=True)
            self.db.delete_held_file(spotify_id)

    def _install_file(self, spotify_id: str, src: Path, info: Any, *, source: str,
                      who: str = "") -> str:
        """Tag + install a file the user chose (upload or held), replacing the
        track's earlier managed file. Returns the library path."""
        row = self.db.track_row(spotify_id)
        track = StateDB.row_to_track(row)
        old = row["file_path"] if row["managed"] and row["status"] == "done" else None
        cover = self._cover(row)
        layout, playlist = self._layout_for(spotify_id)
        rel = install(src, track, self.library_root, self._taken_library_paths(spotify_id),
                      may_overwrite=lambda r: old is not None and self._music_rel(r) == old,
                      cover=cover, layout=layout, playlist=playlist)
        music_rel = self._music_rel(rel)
        if old and old != music_rel and self._inside_library(self._abs(old)):
            remove_song_file(self._abs(old))
            self._prune_empty_dirs(self._abs(old).parent)
            self._file_moved(old, music_rel)
        self.db.update_track(spotify_id, status="done", file_path=music_rel, managed=1,
                             owned_review=0, attempts=0, last_error=None, next_attempt_at=None,
                             art_embedded=1 if cover else 0, quality=audio_quality(info),
                             quality_tier=None, upgrade_at=None, source=source,
                             src_user=None, src_file=None, src_size=None,
                             lyrics_by=None, tags_clean=self.today().isoformat())
        self._rewrite_playlists_of(spotify_id)
        self._emit_installed(spotify_id)
        return music_rel

    def _rewrite_playlists_of(self, spotify_id: str) -> None:
        for pid in self.db.playlists_with_track(spotify_id):
            try:
                self._write_m3u(pid)
            except OSError as exc:
                log.error("could not write the playlist file for %s: %s", pid, exc)
        self._follow_moves()

    def check_upload(self, spotify_id: str, path: Path, *, force: bool = False) -> Any:
        """Validate an uploaded file. Raises ManualError with a message for the user."""
        row = self._track_or_error(spotify_id)
        try:
            info = inspect_audio(path)
        except CandidateFailed as exc:
            raise ManualError("Only FLAC, WAV and MP3 files can be used.") from exc
        expected = row["duration_ms"] / 1000
        delta = abs(info.length_s - expected)
        if delta > self.settings.match.duration_tolerance_s and not force:
            raise ManualError(
                f"This file is {info.length_s:.0f}s long but the Spotify track is {expected:.0f}s "
                f"({delta:.0f}s difference). Upload it again with \u201cuse anyway\u201d if it is "
                "the right recording.")
        return info

    def use_upload(self, spotify_id: str, path: Path, *, force: bool = False,
                   original_name: str = "") -> dict[str, Any]:
        info = self.check_upload(spotify_id, path, force=force)

        def apply() -> str:
            self._drop_held(spotify_id)
            rel = self._install_file(spotify_id, path, info, source="upload")
            reason = f"your file {original_name or path.name} ({audio_quality(info)}) -> {rel}"
            self._log_manual(spotify_id, "uploaded", reason)
            return f"installed {rel}"
        return self._run_or_queue("Upload", apply)

    def use_library_file(self, spotify_id: str, rel_path: str) -> dict[str, Any]:
        """Use a file that is already in the music folder (it stays where it is)."""
        self._track_or_error(spotify_id)
        rel = PurePosixPath(rel_path.replace("\\", "/").lstrip("/"))
        path = self._abs(str(rel))
        try:
            inside = path.resolve().is_relative_to(self.music_dir.resolve())
        except OSError:
            inside = False
        if ".." in rel.parts or not inside or not path.is_file():
            raise ManualError("That file is not in the music folder.")
        try:
            info = inspect_audio(path)
        except CandidateFailed as exc:
            raise ManualError("Only FLAC, WAV and MP3 files can be used.") from exc

        def apply() -> str:
            self._drop_held(spotify_id)
            self.db.update_track(spotify_id, status="owned", file_path=str(rel), managed=0,
                                 owned_review=0, attempts=0, last_error=None,
                                 next_attempt_at=None, quality=audio_quality(info),
                                 quality_tier=None, source="library")
            self._rewrite_playlists_of(spotify_id)
            self._log_manual(spotify_id, "owned", f"you chose {rel} from your library")
            return f"using {rel}"
        return self._run_or_queue("Use library file", apply)

    def skip_track(self, spotify_id: str, reason: str) -> dict[str, Any]:
        row = self._track_or_error(spotify_id)
        if row["status"] in ("done", "owned"):
            raise ManualError("This track already has a file.")
        reason = reason.strip() or "skipped by you"

        def apply() -> str:
            self._drop_held(spotify_id)
            self.db.update_track(spotify_id, status="skipped", last_error=reason[:500],
                                 next_attempt_at=None)
            self._log_manual(spotify_id, "skipped", reason)
            return "skipped"
        return self._run_or_queue("Skip", apply)

    def retry_track(self, spotify_id: str, *, lower_quality: bool = False) -> dict[str, Any]:
        row = self._track_or_error(spotify_id)
        if row["status"] not in ("failed", "skipped", "pending", "held"):
            raise ManualError("Only tracks without a file can be retried.")

        def apply() -> str:
            self._drop_held(spotify_id)
            self.db.update_track(spotify_id, status="pending", attempts=0, next_attempt_at=None,
                                 quality_tier="fallback_wanted" if lower_quality else None)
            return "will be searched on the next sync" + (
                " (lower quality allowed)" if lower_quality else "")
        return self._run_or_queue("Retry", apply)

    def retry_all_failed(self) -> dict[str, Any]:
        def apply() -> str:
            rows = self.db.query("SELECT spotify_id FROM tracks WHERE status='failed'")
            for r in rows:
                self.db.update_track(r["spotify_id"], status="pending", attempts=0,
                                     next_attempt_at=None)
            return f"{len(rows)} track(s) will be searched on the next sync"
        return self._run_or_queue("Retry all", apply)

    def upgrade_now(self, spotify_id: str) -> dict[str, Any]:
        row = self._track_or_error(spotify_id)
        if row["quality_tier"] != "fallback":
            raise ManualError("This track is not a lower-quality file.")
        self.db.update_track(spotify_id, upgrade_at=None)
        return {"done": True, "message": "will look for a better version on the next sync"}

    def _delete_managed(self, row: Any) -> None:
        path = self._abs(row["file_path"])
        if self._inside_library(path):
            remove_song_file(path)
            self._prune_empty_dirs(path.parent)

    def redownload(self, spotify_id: str) -> dict[str, Any]:
        """Search again for a different version. A downloaded file is deleted and
        never used again (peer + file, and for FLAC the audio fingerprint).
        Your own file is never deleted: plsync just stops using it."""
        row = self._track_or_error(spotify_id)
        owned = row["status"] == "owned" or (row["file_path"] and not row["managed"])
        if not owned and not (row["status"] == "done" and row["file_path"]):
            raise ManualError("This song has no file yet. Retry it, or search with your own names.")

        def apply() -> str:
            note = self._forget_file(spotify_id)
            self._log_manual(spotify_id, "deleted", f"different version wanted: {note}")
            return note
        out = self._run_or_queue("Different version", apply)
        if out.get("done"):
            out["search"] = self.search_now(spotify_id)["message"]
        return out

    def _forget_file(self, spotify_id: str) -> str:
        """Drop a song's file so it is searched again: a downloaded file is
        deleted and rejected for good; your own file just stops being used.
        Call with the sync lock held (inside a run or through _run_or_queue)."""
        fresh = self.db.track_row(spotify_id)
        if fresh is None:
            raise ManualError("no such song")
        owned = fresh["status"] == "owned" or (fresh["file_path"] and not fresh["managed"])
        if owned:
            self.db.update_track(spotify_id, status="pending", file_path=None, managed=1, owned_review=0,
                                 skip_owned=1, attempts=0, last_error=None, next_attempt_at=None,
                                 quality=None, quality_tier=None, source=None)
            note = "your own file stays where it is; plsync downloads another copy"
        else:
            path = self._abs(fresh["file_path"]) if fresh["file_path"] else None
            md5 = flac_md5(path) if path is not None and path.is_file() else None
            if fresh["src_user"] and fresh["src_file"]:
                self.db.reject_file(spotify_id, fresh["src_user"], fresh["src_file"])
            if md5:
                self.db.reject_file(spotify_id, "*", f"md5:{md5}")
            if fresh["file_path"]:
                self._delete_managed(fresh)
            self.db.update_track(spotify_id, status="pending", file_path=None, attempts=0, last_error=None,
                                 next_attempt_at=None, quality=None, quality_tier=None, upgrade_at=None,
                                 source=None, src_user=None, src_file=None, src_size=None)
            known = bool(fresh["src_user"] or md5)
            note = ("the old file was deleted and won't be used again" if known else
                    "the old file was deleted (plsync doesn't know which peer it came from, so the "
                    "same file could be found again)")
        self._rewrite_playlists_of(spotify_id)
        return note

    def delete_file(self, spotify_id: str) -> dict[str, Any]:
        """Delete the downloaded file; the song waits under Review -> Not found
        ("deleted by you") until you retry, upload or search with your own names."""
        row = self._track_or_error(spotify_id)
        if row["status"] == "owned" or (row["file_path"] and not row["managed"]):
            raise ManualError("This is your own file, and plsync never deletes your files. Use "
                              "“Never include” to leave it out of this playlist.")
        if row["status"] != "done" or not row["file_path"]:
            raise ManualError("This song has no downloaded file to delete.")

        def apply() -> str:
            fresh = self.db.track_row(spotify_id)
            if fresh["file_path"] and fresh["managed"]:
                self._delete_managed(fresh)
            self.db.update_track(spotify_id, status="failed", attempts=self.cfg.max_attempts,
                                 last_error="deleted by you", next_attempt_at=None, file_path=None,
                                 quality=None, quality_tier=None, upgrade_at=None, source=None)
            self._rewrite_playlists_of(spotify_id)
            self._log_manual(spotify_id, "deleted", "you deleted the file; it waits under Review → Not found")
            return "deleted"
        return self._run_or_queue("Delete file", apply)

    def set_excluded(self, playlist_id: str, spotify_id: str, excluded: bool) -> dict[str, Any]:
        """"Never include" for one playlist: left out of its .m3u8 and not
        downloaded for it. A song left out everywhere counts as removed."""
        if spotify_id not in self.db.membership(playlist_id):
            raise ManualError("That song isn't in this playlist.")
        self.db.set_excluded(playlist_id, spotify_id, excluded)
        self._rewrite_m3us([playlist_id])
        if not excluded:
            row = self.db.track_row(spotify_id)
            if row is not None and row["status"] == "removed":  # wanted again
                self.db.update_track(spotify_id, status="pending", attempts=0, file_path=None,
                                     next_attempt_at=None)
        return {"done": True, "message": "Left out of this playlist from now on" if excluded
                else "Included again; downloaded on the next sync if needed"}

    def set_custom_queries(self, spotify_id: str, names: list[str], *, search: bool = False) -> dict[str, Any]:
        """Your own names for a song, tried first when searching ("Artist - Title" or a title)."""
        row = self._track_or_error(spotify_id)
        clean = list(dict.fromkeys(" ".join(str(n).split())[:200] for n in names if str(n).strip()))[:10]
        self.db.update_track(spotify_id, custom_queries=json.dumps(clean, ensure_ascii=False) if clean else None)
        msg = f"{len(clean)} name(s) saved" if clean else "Your names were removed"
        if row["status"] in ("failed", "skipped", "held", "pending"):
            self._drop_held(spotify_id)
            self.db.update_track(spotify_id, status="pending", attempts=0, next_attempt_at=None)
            if search:
                msg += f"; {self.search_now(spotify_id)['message']}"
            else:
                msg += "; searched on the next sync"
        return {"done": True, "message": msg, "names": clean}

    def search_now(self, spotify_id: str) -> dict[str, Any]:
        """Search Soulseek for this one song right away (no Spotify read)."""
        row = self._track_or_error(spotify_id)
        if row["status"] not in ("pending", "failed"):
            return {"done": False, "message": "it already has a file"}
        self.db.update_track(spotify_id, status="pending", attempts=min(int(row["attempts"]), 0),
                             next_attempt_at=None)
        if self.busy:
            return {"done": False, "message": "a sync is running: searched on the next sync"}

        def run() -> None:
            try:
                self.sync(tracks=[spotify_id], blocking=False, trigger="manual")
            except SyncBusy:
                pass
            except Exception:
                log.exception("one-song search for %s crashed", spotify_id)
        threading.Thread(target=run, name=f"search-{spotify_id}", daemon=True).start()
        return {"done": True, "message": "searching now (the bar at the top shows it)"}

    def add_local_song(self, playlist_id: str, path: Path, *, artist: str, title: str,
                       album: str | None = None, after_id: str | None = None, upload: bool = True,
                       force: bool = False, original_name: str = "") -> dict[str, Any]:
        """Add a song that isn't on Spotify to a playlist, from an uploaded file
        (installed into the library) or a file already in the music folder."""
        pl = self.db.playlist(playlist_id)
        if pl is None:
            raise ManualError("no such playlist")
        artist, title = " ".join(artist.split()), " ".join(title.split())
        if not artist or not title:
            raise ManualError("Give the song an artist and a title.")
        if after_id and after_id not in self.db.membership(playlist_id):
            after_id = None
        rel: PurePosixPath | None = None
        if not upload:
            rel = PurePosixPath(str(path).replace("\\", "/").lstrip("/"))
            path = self._abs(str(rel))
            try:
                inside = path.resolve().is_relative_to(self.music_dir.resolve())
            except OSError:
                inside = False
            if ".." in rel.parts or not inside or not path.is_file():
                raise ManualError("That file is not in the music folder.")
        try:
            info = inspect_audio(path)
        except CandidateFailed as exc:
            raise ManualError("Only FLAC, WAV and MP3 files can be used.") from exc
        sid = f"up:{uuid.uuid4().hex[:16]}"
        track = Track(sid, (artist,), title, (album or "").strip() or None, int(info.length_s * 1000), 0)

        def apply() -> str:
            self.db.upsert_local_track(track)
            self.db.add_extra(playlist_id, sid, after_id)
            if upload:
                done = self._install_file(sid, path, info, source="upload")
                where = done
            else:
                self.db.update_track(sid, status="owned", file_path=str(rel), managed=0, owned_review=0,
                                     quality=audio_quality(info), source="library")
                where = str(rel)
            self._rewrite_playlists_of(sid)
            self._log_manual(sid, "uploaded", f"added to “{pl['name'] or playlist_id}” "
                                              f"(not on Spotify): {original_name or Path(where).name}")
            return f"added {artist} – {title}"
        out = self._run_or_queue("Add a song", apply)
        out["id"] = sid
        return out

    def remove_local_song(self, playlist_id: str, spotify_id: str) -> dict[str, Any]:
        if not self.db.remove_extra(playlist_id, spotify_id):
            raise ManualError("That isn't a song you added to this playlist.")
        self._rewrite_m3us([playlist_id])
        return {"done": True, "message": "Removed from this playlist; its file follows the usual removal rules"}

    def held_decision(self, spotify_id: str, action: str) -> dict[str, Any]:
        self._track_or_error(spotify_id)
        held = self.db.held_file(spotify_id)
        if held is None or not Path(held["path"]).is_file():
            raise ManualError("There is no held file for this track any more.")
        if action not in ("accept", "reject"):
            raise ManualError("action must be accept or reject")

        def apply() -> str:
            path = Path(held["path"])
            if action == "accept":
                info = inspect_audio(path)
                rel = self._install_file(spotify_id, path, info, source="soulseek")
                self.db.delete_held_file(spotify_id)
                self._log_manual(spotify_id, "downloaded",
                                 f"you accepted the near match from {held['username']} "
                                 f"({held['reason']}) -> {rel}")
                return f"installed {rel}"
            path.unlink(missing_ok=True)
            self.db.delete_held_file(spotify_id)
            if held["username"] and held["filename"]:
                self.db.reject_file(spotify_id, held["username"], held["filename"])
            self.db.update_track(spotify_id, status="pending", next_attempt_at=None)
            self._log_manual(spotify_id, "mismatch", f"you rejected {held['filename']} "
                                                     f"from {held['username']}")
            return "rejected; it will be searched again without that file"
        return self._run_or_queue("Held file", apply)

    def audio_path(self, spotify_id: str, which: str) -> Path | None:
        """A file the UI may play: the track's file, or its held near match."""
        row = self.db.track_row(spotify_id)
        if row is None:
            return None
        if which == "held":
            held = self.db.held_file(spotify_id)
            path = Path(held["path"]) if held else None
            return path if path and path.is_file() and path.parent == self.hold_dir else None
        if row["status"] in PLAYABLE and row["file_path"]:
            path = self._abs(row["file_path"])
            try:
                ok = path.resolve().is_relative_to(self.music_dir.resolve())
            except OSError:
                ok = False
            return path if ok and path.is_file() else None
        return None
