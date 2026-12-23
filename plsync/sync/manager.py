"""Playlist sync: scrape -> diff -> owned-check -> download -> tag/install ->
prune -> m3u8, with a per-run log of every track's outcome.

Safety rules (enforced here, covered by tests):

* A scrape that failed, did not validate, or is not provably complete never
  changes playlist membership (unless ALLOW_PARTIAL_PLAYLIST, in which case
  new tracks are *added* but nothing is removed).
* If a complete scrape would remove more than MAX_REMOVAL_FRACTION of a
  playlist's tracks, the playlist is not updated at all (``force=True``
  overrides this once, e.g. from ``POST /sync?force=true``).
* Files are deleted only when DELETE_REMOVED=true, only for tracks that are in
  no playlist, only if the path lies inside the library root, and only if the
  worker installed the file (``managed=1``).
* Owned files (already in the music folder before plsync looked for them) are
  never moved, retagged, overwritten or deleted.
* Rotating playlists (Discover Weekly, see ``plsync.sync.weekly``) skip the
  removal stop; in "replace" mode last week's managed files are deleted when
  they are in no other playlist and not starred in Navidrome (if the stars
  can't be read, nothing is deleted).
"""

from __future__ import annotations

import inspect
import json
import logging
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

import httpx

from plsync.config import Settings
from plsync.ingest.deezer import (
    deezer_playlist_url,
    is_deezer_link,
    normalize_deezer_playlist,
    read_playlist,
)
from plsync.ingest.spotify import ScrapeError, normalize_playlist_id, playlist_url
from plsync.library.navidrome_files import NavidromeFiles
from plsync.library.playlist_files import PlaylistFiles
from plsync.metadata.musicbrainz import MusicBrainz
from plsync.models import ScrapeResult, Track
from plsync.resolve.scoring import alias_track, fallback_match, fast_match
from plsync.resolve.slskd_client import (
    HeldFile,
    ResolvedFile,
    ResolveError,
    audio_quality,
)
from plsync.sync import smart
from plsync.sync.base import (
    ACTIVITY_LINES,
    PLAYABLE,
    READ_KINDS,
    RESOLVE_OUTCOME,
    SERVICE,
    STEPS,
    OwnedSource,
    Scraper,
    SyncReport,
    TrackResolver,
    _now_iso,
    check_removals,
    derive_outcome,
    m3u_filename,
    move_song_file,  # noqa: F401 - re-exported
    remove_song_file,
    retry_at,
)
from plsync.sync.db import StateDB, utcnow
from plsync.sync.enrich import EnrichMixin
from plsync.sync.errors import (  # noqa: F401 - SyncBusy is re-exported
    ManualError,
    SyncBusy,
)
from plsync.sync.housekeeping import HousekeepingMixin
from plsync.sync.keep import KeepMixin
from plsync.sync.m3u import M3UEntry, render_m3u, write_atomic
from plsync.sync.manual import ManualMixin
from plsync.sync.playlist_edits import PlaylistEditMixin
from plsync.sync.share_mixin import ShareMixin
from plsync.sync.weekly import ROTATIONS, copy_id, copy_name, is_new_week, week_monday
from plsync.sync.wrong import WrongMixin
from plsync.tagging.artwork import CoverCache
from plsync.tagging.normalize import (
    install,
)

log = logging.getLogger(__name__)


class SyncManager(ManualMixin, HousekeepingMixin, EnrichMixin, KeepMixin, WrongMixin, ShareMixin,
                  PlaylistEditMixin):
    def __init__(
        self,
        settings: Settings,
        db: StateDB,
        scraper: Scraper,
        resolver: TrackResolver,
        trigger_scan: Callable[[], bool] = lambda: False,
        *,
        settings_provider: Callable[[], Settings] | None = None,
        resolver_factory: Callable[[Settings], TrackResolver] | None = None,
        owned_source_factory: Callable[[Settings], OwnedSource] | None = None,
        slskd_ready: Callable[[], tuple[bool, str]] | None = None,
        cover_cache: CoverCache | None = None,
        metadata_factory: Callable[[Settings], MusicBrainz] | None = None,
        starred: Callable[[], set[str]] | None = None,
        today: Callable[[], date] = lambda: datetime.now(UTC).date(),
        notify: Callable[[str, str, str], Any] | None = None,
        acoustid_key: Callable[[], str | None] | None = None,
        deezer_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.settings = settings
        self.cfg = settings.sync
        self.db = db
        self.scraper = scraper
        self.resolver = resolver
        self.trigger_scan = trigger_scan
        self.settings_provider = settings_provider
        self.resolver_factory = resolver_factory
        self.owned_source_factory = owned_source_factory
        self.slskd_ready = slskd_ready
        self.cover_cache = cover_cache
        self.metadata_factory = metadata_factory
        self.starred = starred  # Navidrome's starred songs as weekly.song_key()s
        self.today = today
        self.notify = notify  # (event, title, message): phone notifications
        self.acoustid_key = acoustid_key
        self.deezer_factory = deezer_factory
        # (event, data) for plugins: sync_started, track_installed, sync_finished
        self.on_event: Callable[[str, dict[str, Any]], None] | None = None
        # Phase 8, from Navidrome: rated/starred songs and its playlists (id, name)
        self.ratings: Callable[[], list[dict[str, Any]]] | None = None
        self._manual: dict[str, dict[tuple[str, str], dict[str, Any]]] = {}  # last manual search per song
        self.manual_state: dict[str, dict[str, str]] = {}
        self.navidrome_playlists: Callable[[], list[dict[str, str]]] | None = None
        # vision 9: a Navidrome client (NavidromeSignals) for reading your playlists
        self.navidrome_factory: Callable[[], Any] | None = None
        self.share_status: dict[str, Any] | None = None
        # vision 10: changing playlists from an app
        self.playlist_files = PlaylistFiles(lambda: self.music_dir)
        self.navidrome_files: NavidromeFiles | None = None
        self._files_lock = threading.Lock()    # one change to a playlist file at a time
        self._scan_asked = threading.Event()   # a scan request is on its way to Navidrome
        self._moved: dict[str, str] = {}       # song files that got a new path: old -> new
        self._lock = threading.Lock()
        self._cancel = threading.Event()  # stop after the current song
        self._hard = threading.Event()    # stop now (shutdown ran out of time)
        # Manual actions sent while a sync runs; applied when it ends.
        self._queued: list[tuple[str, Callable[[], str]]] = []
        self._queued_lock = threading.Lock()
        self._clean_job: dict[str, Any] = {"running": False}
        self.last_report: SyncReport | None = None
        self.progress: dict[str, Any] = {"running": False}
        # Every song the current run downloads/upgrades, in order, with its live state.
        self.queue: list[dict[str, Any]] = []
        self._outcomes: dict[str, tuple[str, str]] = {}
        self._removed: dict[str, list[str]] = {}
        self._removed_reason: dict[str, str] = {}   # run log text for songs that left a playlist
        self._only_tracks: set[str] | None = None   # a one-song run ("Search now")
        self._rotated_out: dict[str, str] = {}      # last week's songs of "replace" playlists

    # -- paths ----------------------------------------------------------------

    @property
    def music_dir(self) -> Path:
        return self.cfg.music_dir

    @property
    def library_root(self) -> Path:
        return self.music_dir / self.cfg.library_subdir if self.cfg.library_subdir else self.music_dir

    @property
    def playlists_dir(self) -> Path:
        return self.music_dir / self.cfg.playlists_subdir if self.cfg.playlists_subdir else self.music_dir

    def _music_rel(self, library_rel: PurePosixPath) -> str:
        prefix = PurePosixPath(self.cfg.library_subdir) if self.cfg.library_subdir else PurePosixPath()
        return str(prefix / library_rel)

    def _abs(self, music_rel: str) -> Path:
        return self.music_dir.joinpath(*PurePosixPath(music_rel).parts)

    def _inside_library(self, path: Path) -> bool:
        try:
            return path.resolve().is_relative_to(self.library_root.resolve())
        except OSError:
            return False

    # -- playlist admin -------------------------------------------------------

    def add_playlist(self, url_or_id: str, rotation: str | None = None) -> str:
        if is_deezer_link(url_or_id):
            if rotation is not None:
                raise ValueError("weekly rotation is only for Spotify playlists")
            pid = normalize_deezer_playlist(url_or_id)
            self.db.add_playlist(pid, deezer_playlist_url(pid), kind="deezer")
            return pid
        try:
            pid = normalize_playlist_id(url_or_id)
        except ValueError:
            raise ValueError("not a Spotify or Deezer playlist link") from None
        if rotation is not None and rotation not in ROTATIONS:
            raise ValueError(f"rotation must be one of {', '.join(ROTATIONS)}")
        self.db.add_playlist(pid, playlist_url(pid))
        if rotation is not None:
            self.set_rotation(pid, rotation)
            self.db.set_playlist_fast(pid, True)  # weekly playlists download fast by default
        return pid

    def set_rotation(self, playlist_id: str, rotation: str | None) -> bool:
        """Mark a playlist as changing completely every week (``keep`` weekly
        copies or ``replace`` last week), or as a normal playlist (None)."""
        if rotation is not None and rotation not in ROTATIONS:
            raise ValueError(f"rotation must be one of {', '.join(ROTATIONS)}")
        return self.db.set_playlist_rotation(playlist_id, rotation)

    def set_discover_use(self, playlist_id: str, use: bool) -> bool:
        return self.db.set_discover_use(playlist_id, use)

    def remove_playlist(self, playlist_id: str) -> bool:
        """Detach a playlist. Its tracks become orphans and are handled by the
        next sync (files deleted only if DELETE_REMOVED=true)."""
        with self._lock:
            row = self.db.remove_playlist(playlist_id)
            if row is None:
                return False
            if row["m3u_relpath"]:
                self._abs(row["m3u_relpath"]).unlink(missing_ok=True)
            return True

    # -- owned review ---------------------------------------------------------

    def _rewrite_m3us(self, playlist_ids: list[str]) -> None:
        """Rewrite playlist files after a review decision. If a sync is running
        it writes them at its end anyway, so this is skipped then."""
        if not self._lock.acquire(blocking=False):
            return
        try:
            for pid in playlist_ids:
                try:
                    self._write_m3u(pid)
                except OSError as exc:
                    log.error("could not write the playlist file for %s: %s", pid, exc)
        finally:
            self._lock.release()

    # -- sync -----------------------------------------------------------------

    def sync(self, *, force: bool = False, playlist_id: str | None = None, blocking: bool = True,
             trigger: str = "manual", tracks: list[str] | None = None) -> SyncReport:
        """``tracks``: only search these songs now (no Spotify read, no upgrades)."""
        if not self._lock.acquire(blocking=blocking):
            raise SyncBusy("a sync is already running")
        self._only_tracks = set(tracks) if tracks else None
        self._cancel.clear()
        self._hard.clear()
        try:
            return self._sync_locked(force=force, only=playlist_id, trigger=trigger)
        finally:
            self._only_tracks = None
            self._cancel.clear()
            self._hard.clear()
            self._close_steps()
            self.progress = {**self.progress, "running": False, "phase": "idle", "current": None,
                             "detail": None, "finished_at": _now_iso()}
            self._unlock()

    @property
    def busy(self) -> bool:
        return self._lock.locked()

    # -- stopping (POST /sync/cancel, and SIGTERM when the container stops) ---------------

    def _stop_level(self) -> int:
        return 2 if self._hard.is_set() else 1 if self._cancel.is_set() else 0

    def request_cancel(self, *, hard: bool = False) -> bool:
        """Stop the running sync after the current song (``hard``: right away).
        Playlist files are still written. False when nothing is running."""
        if not self.busy:
            return False
        if not self._cancel.is_set():
            self._say("Stopping after this song…")
        self._cancel.set()
        if hard:
            self._hard.set()
        self.progress["stopping"] = True
        return True

    def drain(self, timeout: float = 90.0) -> bool:
        """For a clean shutdown: stop after the current song and wait; if that
        takes too long, stop the transfer too. True when the sync has ended."""
        if not self.request_cancel():
            return True
        deadline = time.monotonic() + timeout * 0.8
        while self.busy and time.monotonic() < deadline:
            time.sleep(0.5)
        if self.busy:
            log.warning("sync still running after %.0fs; cancelling the transfer", timeout * 0.8)
            self._hard.set()
            end = time.monotonic() + timeout * 0.2
            while self.busy and time.monotonic() < end:
                time.sleep(0.5)
        return not self.busy

    # -- free disk space ---------------------------------------------------------------

    @staticmethod
    def _free_gb(path: Path) -> tuple[float, float] | None:
        p = Path(path)
        while not p.exists() and p != p.parent:
            p = p.parent
        try:
            usage = shutil.disk_usage(p)
        except OSError:
            return None
        return usage.free / 1e9, usage.total / 1e9

    def disk_status(self) -> dict[str, Any]:
        out: dict[str, Any] = {"floor_gb": self.cfg.min_free_gb}
        for key, path in (("music", self.music_dir), ("staging", self.settings.slskd.staging_dir)):
            got = self._free_gb(path)
            out[key] = {"free_gb": round(got[0], 1), "total_gb": round(got[1], 1)} if got else None
        low = [k for k in ("music", "staging") if out[k] and self.cfg.min_free_gb > 0
               and out[k]["free_gb"] < self.cfg.min_free_gb]
        out["low"] = low
        return out

    def _disk_problem(self) -> str | None:
        status = self.disk_status()
        if not status["low"]:
            return None
        where = " and ".join({"music": "music folder", "staging": "download folder"}[k] for k in status["low"])
        free = min(status[k]["free_gb"] for k in status["low"])
        return f"only {free:.1f} GB free on the {where} (minimum {self.cfg.min_free_gb:g} GB)"

    def _alert(self, event: str, title: str, message: str) -> None:
        if self.notify is None:
            return
        try:
            self.notify(event, title, message)
        except Exception:  # noqa: BLE001 - a notification must never break a sync
            log.warning("could not send the %s notification", event, exc_info=True)

    def _refresh_settings(self) -> None:
        if self.settings_provider is not None:
            self.settings = self.settings_provider()
            self.cfg = self.settings.sync
            if self.resolver_factory is not None:
                self.resolver = self.resolver_factory(self.settings)

    # -- progress reporting (read by GET /api/sync/progress) -----------------

    def _phase(self, phase: str, total: int = 0, step: str | None = None) -> None:
        """Enter a step; earlier active steps are marked done."""
        steps = self.progress.get("steps") or []
        for st in steps:
            if st["state"] == "active" and st["id"] != phase:
                st["state"] = "done"
            if st["id"] == phase:
                st.update(state="active", total=total, done=0)
        self.progress.update(phase=phase, done=0, total=total, current=None, detail=None,
                             phase_started_at=_now_iso())
        if step:
            self._say(step)

    def _emit(self, event: str, **data: Any) -> None:
        if self.on_event is None:
            return
        try:
            self.on_event(event, data)
        except Exception:  # noqa: BLE001 - plugins never break a sync
            log.exception("plugin event %s failed", event)

    def _emit_installed(self, spotify_id: str) -> None:
        if self.on_event is not None:
            self._emit("track_installed", song_id=spotify_id)

    def _say(self, message: str, *, step: bool = True) -> None:
        """A human sentence for the UI: the current step and the activity log."""
        if step:
            self.progress["step"] = message
        activity = self.progress.setdefault("activity", [])
        activity.append({"at": _now_iso(), "msg": message})
        del activity[:-ACTIVITY_LINES]

    def _tick(self, current: str | None = None) -> None:
        self.progress["done"] = self.progress.get("done", 0) + 1
        for st in self.progress.get("steps") or []:
            if st["id"] == self.progress.get("phase"):
                st["done"] = self.progress["done"]
        if current is not None:
            self.progress["current"] = current

    def _close_steps(self) -> None:
        for st in self.progress.get("steps") or []:
            if st["state"] == "active":
                st["state"] = "done"
            elif st["state"] == "pending":
                st["state"] = "skipped"

    def _scrape(self, playlist_id: str) -> ScrapeResult:
        """Call the scraper, passing a progress callback when it takes one.
        Deezer playlists are read through Deezer's public API."""
        if playlist_id.startswith("dz-"):
            if self.deezer_factory is None:
                raise ScrapeError("Deezer is not available")
            dz = self.deezer_factory()
            try:
                return read_playlist(dz, playlist_id)
            finally:
                dz.close()
        def on_progress(msg: str) -> None:
            self._say(msg)
        try:
            takes = "on_progress" in inspect.signature(self.scraper.scrape).parameters
        except (TypeError, ValueError):
            takes = False
        if takes:
            return self.scraper.scrape(playlist_id, on_progress=on_progress)  # type: ignore[call-arg]
        return self.scraper.scrape(playlist_id)

    def _sync_locked(self, *, force: bool, only: str | None, trigger: str) -> SyncReport:
        self._refresh_settings()
        report = SyncReport(trigger=trigger)
        self._outcomes, self._removed = {}, {}
        self._removed_reason, self._rotated_out = {}, {}
        run_id = self.db.start_run(trigger, only)
        report.run_id = run_id
        playlists = [p for p in self.db.playlists() if only is None or p["id"] == only]
        if self._only_tracks:
            mine = {pid for sid in self._only_tracks for pid in self.db.playlists_with_track(sid)}
            playlists = [p for p in playlists if p["id"] in mine]
        self.progress = {"running": True, "run_id": run_id, "trigger": trigger, "phase": "starting",
                         "done": 0, "total": 0, "current": None, "detail": None,
                         "started_at": report.started_at, "finished_at": None,
                         "step": "Starting", "activity": [], "summary": None,
                         "steps": [{"id": i, "label": label, "state": "pending", "done": 0, "total": 0}
                                   for i, label in STEPS]}
        what = (f"“{playlists[0]['name'] or playlists[0]['id']}”" if only and playlists
                else f"{len(playlists)} playlist(s)")
        if self._only_tracks:
            what = f"{len(self._only_tracks)} song(s) you asked for"
        self._say(f"Sync started ({trigger}) for {what}")
        self._emit("sync_started", run_id=run_id, trigger=trigger)
        status = "ok"
        try:
            self.db.reset_in_flight()
            self._phase("scraping", len(playlists))
            before = {p["id"]: p["last_status"] for p in playlists}
            for p in playlists:
                self.progress["playlist"] = {"id": p["id"], "name": p["name"]}
                if self._cancel.is_set():
                    report.playlists[p["id"]] = "not read (sync stopped)"
                elif self._only_tracks:
                    report.playlists[p["id"]] = "not read (one-song search)"
                elif p["kind"] not in READ_KINDS:
                    report.playlists[p["id"]] = "local"  # Discovery: no Spotify page to read
                elif p["paused"] and only is None:
                    report.playlists[p["id"]] = "paused"
                    self._say(f"\u201c{p['name'] or p['id']}\u201d is paused; not read from {SERVICE[p['kind']]}")
                else:
                    report.playlists[p["id"]] = self._sync_membership(p["id"], force=force)
                self._tick()
            self.progress["playlist"] = None
            broken = [p for p in playlists if report.playlists.get(p["id"]) in ("scrape_failed", "incomplete")
                      and before.get(p["id"]) in ("scrape_failed", "incomplete")]
            if broken and self.settings.notify.scrape_broken:
                names = ", ".join(f"“{p['name'] or p['id']}”" for p in broken)
                self._alert("scrape_broken", "plsync can't read a playlist",
                            f"{names} couldn't be read twice in a row. Spotify may have changed its pages; "
                            "nothing was changed. See Logs.")

            self._enrich()
            self._reconcile_disk(report)
            self._apply_ratings()
            if not self._only_tracks:
                self._scan_navidrome_playlists()  # kept songs + "plsync · wrong songs" (vision 9)
            self._prune_orphans(report)
            self._phase("library")
            self._match_owned(report)
            self._download(report)
            if not self._only_tracks and not self._cancel.is_set():
                self._upgrade_fallbacks(report)
                self._relocate_changed(report)
                self._backfill_artwork(report)
                self._check_folder_art(report)
        except Exception as exc:
            status = "error"
            log.exception("sync run %s crashed", run_id)
            self._say(f"Sync stopped by an error: {exc}")
            if self.settings.notify.sync_crashed:
                self._alert("sync_crashed", "A plsync sync stopped with an error", str(exc)[:300])
            raise
        finally:
            self._apply_queued()
            # Playlist files reflect whatever is playable now, even after a crash.
            self._phase("playlists", step="Writing playlist files for Navidrome")
            for p in self.db.playlists():
                try:
                    self._write_m3u(p["id"])
                except OSError as exc:
                    log.error("could not write the playlist file for %s: %s", p["id"], exc)
            self._write_smart_playlists()
            self._follow_moves()  # in the playlist files you changed from an app
            if self.settings.sharing.enabled:
                try:
                    self.refresh_share()  # the Soulseek share folder (vision 9)
                except Exception:  # noqa: BLE001 - sharing must never break a sync
                    log.exception("share folder refresh failed")
            self._sweep_staging()
            try:
                from plsync.library.health import prune_trash
                prune_trash(self.trash_dir, self.today())
            except OSError as exc:
                log.warning("could not empty old trash: %s", exc)
            try:
                report.scan_triggered = bool(self.trigger_scan())
            except Exception as exc:  # noqa: BLE001 - a scan request must not mask the real error
                log.warning("could not ask Navidrome to rescan: %s", exc)
            report.finished_at = utcnow()
            if self._cancel.is_set() and status == "ok":
                status, report.cancelled = "cancelled", True
            self._record_events(run_id, [p["id"] for p in playlists])
            self.db.finish_run(run_id, status, {
                k: v for k, v in report.__dict__.items() if k not in {"started_at", "finished_at"}})
            self.db.prune_runs(self.cfg.log_retention_runs)
            self.last_report = report
            summary = (f"{report.downloaded} downloaded, {report.owned} found in your library, "
                       f"{report.failed} failed")
            extra = [f"{n} {label}" for n, label in (
                (report.fallback, "at lower quality"), (report.upgraded, "upgraded"),
                (report.held, "held for review")) if n]
            if extra:
                summary += ", " + ", ".join(extra)
            if report.slskd_error:
                summary += f"; downloads waited: {report.slskd_error}"
            if report.disk_low:
                summary += f"; downloads paused: {report.disk_low}"
            if report.folder_art:
                summary += (f"; {len(report.folder_art)} folder(s) have a shared cover image "
                            "(see the log)")
            self.progress["summary"] = summary
            self.progress["stopped"] = report.cancelled
            self._say(("Finished: " if status == "ok" else "Stopped by you: " if report.cancelled
                       else "Stopped: ") + summary)
            self._emit("sync_finished", run_id=run_id, status=status, summary=summary,
                       report={k: v for k, v in report.__dict__.items() if isinstance(v, (int, str, bool, type(None)))})
        log.info("sync finished: %s", report)
        return report

    def _record_events(self, run_id: int, playlist_ids: list[str]) -> None:
        events: list[dict[str, Any]] = []
        for pid in playlist_ids:
            for row in self.db.playlist_entries(pid):
                track = StateDB.row_to_track(row)
                if self._only_tracks and track.spotify_id not in self._only_tracks:
                    continue
                if row["excluded"]:
                    outcome, reason = "excluded", "left out of this playlist by you (Never include)"
                else:
                    outcome, reason = self._outcomes.get(track.spotify_id) or derive_outcome(
                        row, self.cfg.max_attempts)
                events.append({"playlist_id": pid, "spotify_id": track.spotify_id,
                               "position": row["position"], "artist": track.artist_display,
                               "title": track.title, "outcome": outcome, "reason": reason[:500]})
            for sid in self._removed.get(pid, []):
                row = self.db.track_row(sid)
                if row is None:
                    continue
                track = StateDB.row_to_track(row)
                kept = "file kept" if not (self.cfg.delete_removed and row["managed"]) else "file deleted"
                reason = self._removed_reason.get(sid) or f"no longer in the playlist ({kept})"
                events.append({"playlist_id": pid, "spotify_id": sid, "position": None,
                               "artist": track.artist_display, "title": track.title,
                               "outcome": "removed", "reason": reason})
        self.db.add_run_events(run_id, events)

    def _sync_membership(self, playlist_id: str, *, force: bool) -> str:
        """Scrape one playlist and update its membership if it is safe.
        Returns a short status string."""
        known = self.db.playlist(playlist_id)
        label = f"“{known['name']}”" if known and known["name"] else f"playlist {playlist_id}"
        self._say(f"Reading {label} from {SERVICE.get(known['kind'] if known else 'spotify', 'Spotify')}")
        try:
            result = self._scrape(playlist_id)
        except (ScrapeError, ValueError, OSError) as exc:
            log.error("scrape failed for %s: %s", playlist_id, exc)
            self.db.record_playlist_result(playlist_id, status="scrape_failed", error=str(exc))
            self._say(f"Could not read {label}: {exc}")
            return "scrape_failed"
        except Exception as exc:  # httpx errors etc.; never let one playlist kill the run
            log.exception("unexpected scrape error for %s", playlist_id)
            self.db.record_playlist_result(playlist_id, status="scrape_failed", error=repr(exc))
            self._say(f"Could not read {label}: {exc!r}")
            return "scrape_failed"
        label = f"“{result.name}”"
        self.progress["playlist"] = {"id": playlist_id, "name": result.name}

        self._save_scrape_json(result)
        warn = "; ".join(result.warnings) or None

        if not result.complete:
            if not self.settings.spotify.allow_partial:
                msg = f"incomplete scrape, not applied: {warn}"
                log.error("playlist %s: %s", playlist_id, msg)
                self.db.record_playlist_result(playlist_id, status="incomplete", error=msg,
                                               name=result.name)
                self._say(f"{label}: only part of the list could be read, so nothing was changed "
                          f"({warn})")
                return "incomplete"
            before = set(self.db.membership(playlist_id, include_extras=False))
            self.db.apply_scrape(playlist_id, result.tracks, keep_missing=True)
            self._record_change(playlist_id, [t.spotify_id for t in result.tracks if t.spotify_id not in before],
                                [], first=not before)
            self.db.record_playlist_result(
                playlist_id, status="partial", error=f"partial list applied (adds only): {warn}",
                name=result.name, track_count=len(self.db.membership(playlist_id)),
                image_url=result.image_url,
            )
            self._say(f"{label}: partial list ({len(result.tracks)} tracks) added; nothing removed")
            return "partial"

        old = self.db.membership(playlist_id, include_extras=False)
        new_ids = [t.spotify_id for t in result.tracks]
        check = check_removals(old, new_ids, self.cfg.max_removal_fraction)
        rotating = known is not None and bool(known["rotation"])
        if not check.allowed and not force and not rotating:
            msg = (f"would remove {len(check.removed)}/{len(set(old))} tracks "
                   f"({check.fraction:.0%} > {self.cfg.max_removal_fraction:.0%}); "
                   "not applied. Re-run with force to accept.")
            log.error("playlist %s: %s", playlist_id, msg)
            self.db.record_playlist_result(playlist_id, status="aborted_threshold", error=msg,
                                           name=result.name)
            self._say(f"{label}: {msg}")
            return "aborted_threshold"

        new_week = rotating and is_new_week(old, new_ids)
        if new_week:
            self._close_week(known, result.name or known["name"] or "Weekly",
                             list(dict.fromkeys(s for s in old if s in set(check.removed))))
        self.db.drop_extras(playlist_id, new_ids)
        self.db.apply_scrape(playlist_id, result.tracks, keep_missing=False)
        self._record_change(playlist_id, list(dict.fromkeys(check.added)), list(dict.fromkeys(check.removed)),
                            first=not old)
        if rotating and (new_week or not known["week_of"]):
            self.db.set_week_of(playlist_id, week_monday(self.today()).isoformat())
        if rotating and known["rotation"] == "keep":
            self._prune_weekly_copies(playlist_id)
        self._removed[playlist_id] = list(dict.fromkeys(check.removed))
        log.info("playlist %s (%s): %d tracks, +%d -%d",
                 playlist_id, result.name, len(result.tracks), len(check.added), len(check.removed))
        self.db.record_playlist_result(playlist_id, status="ok", error=warn,
                                       name=result.name, track_count=len(result.tracks),
                                       image_url=result.image_url)
        change = (f"{len(check.added)} new, {len(check.removed)} removed"
                  if old else "new playlist")
        self._say(f"{label}: {len(result.tracks)} tracks ({change})")
        return "ok"

    # -- changelog and Never forget (Phase 7) -----------------------------------------------

    def _record_change(self, playlist_id: str, added: list[str], removed: list[str], *, first: bool) -> None:
        if not added and not removed:
            return
        try:
            self.db.add_playlist_change(playlist_id, self.progress.get("run_id"), added, removed, first=first)
            self._remember(playlist_id)
        except Exception:  # noqa: BLE001 - bookkeeping must not stop a sync
            log.exception("could not record the changes of %s", playlist_id)

    def _remember(self, playlist_id: str, extra: list[str] | None = None) -> int:
        """Never forget: the shadow playlist gains every song the playlist holds
        now (and ``extra`` ids). Returns how many songs it gained."""
        shadow = self.db.never_forget_of(playlist_id)
        if shadow is None:
            return 0
        have = [StateDB.row_to_track(r, i) for i, r in enumerate(self.db.playlist_entries(shadow["id"]))]
        known = {t.spotify_id for t in have}
        rows = [self.db.track_row(sid) for sid in (extra or [])]
        rows += list(self.db.playlist_entries(playlist_id))
        new: list[Track] = []
        for r in rows:
            if r is not None and r["spotify_id"] not in known:
                known.add(r["spotify_id"])
                new.append(StateDB.row_to_track(r, 0))
        if new:
            self.db.set_membership(shadow["id"], [replace(t, position=i) for i, t in enumerate(have + new)])
        return len(new)

    def set_never_forget(self, playlist_id: str, on: bool) -> dict[str, Any]:
        """Keep a "<name> · never forget" playlist with every song this playlist
        has ever held. Its songs count as in a playlist, so their files stay."""
        p = self.db.playlist(playlist_id)
        if p is None:
            raise ManualError("There is no such playlist.")
        if p["kind"] not in READ_KINDS:
            raise ManualError("Only playlists read from Spotify or Deezer change over time.")
        shadow = self.db.never_forget_of(playlist_id)
        if not on:
            if shadow is None:
                return {"on": False, "message": "Never forget was off"}
            self.remove_playlist(shadow["id"])
            return {"on": False, "message": f"Removed “{shadow['name']}”. Songs that are in no other playlist "
                                            "follow the usual removal rules."}
        if shadow is None:
            sid = f"nf-{playlist_id}"
            self.db.add_local_playlist(sid, f"{p['name'] or playlist_id} · never forget", "never_forget",
                                       parent_id=playlist_id)
        gained = self._remember(playlist_id, extra=self.db.ever_in(playlist_id))
        shadow = self.db.never_forget_of(playlist_id)
        self._rewrite_m3us([shadow["id"]])
        return {"on": True, "playlist_id": shadow["id"], "name": shadow["name"],
                "songs": len(self.db.membership(shadow["id"])),
                "message": f"“{shadow['name']}” keeps every song this playlist has held"
                           + (f" ({gained} so far)" if gained else "")}

    # -- Navidrome: stars, ratings and smart playlists (Phase 8) -----------------------------

    STEERED_KINDS = ("discovery", "sister", "weekly")

    def _steered(self) -> dict[str, list[str]]:
        """Songs in Discover, sister-mix and weekly playlists (and rotating
        ones), by song key: what stars and ratings steer."""
        from plsync.sync.weekly import song_key

        out: dict[str, list[str]] = {}
        for r in self.db.query(
                """SELECT pt.playlist_id, t.spotify_id, t.artists_json, t.title FROM playlist_tracks pt
                   JOIN playlists p ON p.id = pt.playlist_id JOIN tracks t ON t.spotify_id = pt.spotify_id
                   WHERE p.kind IN ('discovery', 'sister', 'weekly') OR p.rotation IS NOT NULL"""):
            artists = json.loads(r["artists_json"] or "[]")
            out.setdefault(song_key(artists[0] if artists else "", r["title"]), []).append(
                f"{r['playlist_id']}\t{r['spotify_id']}")
        return out

    def _apply_ratings(self) -> None:
        """Keep what you love (5★ / starred -> "Kept"); 1★ drops a song from
        its Discover/weekly playlist (and optionally blocks the artist)."""
        nd = self.settings.navidrome
        if self.ratings is None or not (nd.keep_loved or nd.one_star_drop):
            return
        try:
            rated = self.ratings()
        except Exception as exc:  # noqa: BLE001 - Navidrome may be down: nothing changes
            log.warning("could not read ratings from Navidrome: %s", exc)
            return
        if not rated:
            return
        from plsync.resolve.scoring import fold
        from plsync.sync.weekly import song_key

        steered = self._steered()
        loved, dropped = [], []
        for s in rated:
            hits = steered.get(song_key(s["artist"], s["title"]), [])
            if not hits:
                continue
            if nd.keep_loved and (s["rating"] >= 5 or (s["starred"] and s["rating"] != 1)):
                loved += [h.split("\t")[1] for h in hits]
            elif nd.one_star_drop and s["rating"] == 1 and not any(
                    self.db.is_kept(h.split("\t")[1]) for h in hits):
                dropped += hits
                if nd.one_star_block:
                    self.db.block_artist(fold(s["artist"]), s["artist"])
        if loved:
            new = self._keep(list(dict.fromkeys(loved)), "a Navidrome star or 5★ rating")
            if new:
                self._say(f"Kept {len(new)} song(s) you love (Navidrome stars and ratings)", step=False)
        for hit in dict.fromkeys(dropped):
            pid, sid = hit.split("\t")
            if self.db.track_row(sid) is not None and not self.db.is_excluded(pid, sid):
                self.db.set_excluded(pid, sid, True)
                self.db.set_candidate_state(sid, "dismissed")
                self._removed.setdefault(pid, []).append(sid)
                self._removed_reason[sid] = "you rated it 1★ in Navidrome"
                log.info("1★ in Navidrome: %s left out of %s", sid, pid)

    def _write_smart_playlists(self) -> None:
        nd = self.settings.navidrome
        folder = self.music_dir / self.cfg.playlists_subdir.strip("/") if self.cfg.playlists_subdir.strip("/") \
            else self.music_dir
        ids = None
        if "heavy_rotation" in nd.smart_playlists and self.navidrome_playlists is not None:
            try:
                ids = [p["id"] for p in self.navidrome_playlists() if not p["name"].startswith(smart.PREFIX)]
            except Exception as exc:  # noqa: BLE001 - keep the file as it was
                log.warning("could not read Navidrome's playlists: %s", exc)
        discovery = self._music_rel(PurePosixPath("Discovery"))
        for key in smart.SMART_PLAYLISTS:
            path = folder / smart.filename(key)
            try:
                if key in smart.PLAIN_PLAYLISTS:
                    # Written by plsync from its database (the files no longer
                    # carry a "plsync:upgraded" note Navidrome could filter on).
                    path.unlink(missing_ok=True)  # the old .nsp
                    plain = folder / smart.plain_filename(key)
                    if key not in nd.smart_playlists:
                        plain.unlink(missing_ok=True)
                    else:
                        self._write_upgraded_m3u(plain)
                    continue
                if key not in nd.smart_playlists:
                    path.unlink(missing_ok=True)
                    continue
                content = smart.rules(key, discovery_prefix=discovery, heavy_plays=nd.heavy_plays,
                                      playlist_ids=ids)
                if content is not None:
                    write_atomic(path, smart.render(content))
            except OSError as exc:
                log.error("could not write the smart playlist %s: %s", path.name, exc)

    def _write_upgraded_m3u(self, path: Path, limit: int = 500) -> None:
        """'plsync · Upgraded to lossless': songs plsync replaced with a better
        file, newest first."""
        playlists_rel = self.cfg.playlists_subdir.strip("/")
        entries = []
        for row in self.db.query(
                """SELECT * FROM tracks WHERE upgraded_at IS NOT NULL AND status='done' AND file_path IS NOT NULL
                   ORDER BY upgraded_at DESC LIMIT ?""", (limit,)):
            if not self._abs(row["file_path"]).is_file():
                continue
            track = StateDB.row_to_track(row)
            entries.append(M3UEntry(duration_s=round(track.duration_ms / 1000),
                                    display=f"{track.artist_display} - {track.title}",
                                    music_relpath=row["file_path"]))
        write_atomic(path, render_m3u(entries, playlists_rel))

    # -- whole-album matching (Phase 9) ---------------------------------------------------

    MAX_ALBUM_SEARCHES = 15  # per sync

    # -- quick-drop Inbox (Phase 9) ----------------------------------------------------------

    INBOX_ID, INBOX_NAME = "inbox", "Inbox"

    # -- weekly rotation (Discover Weekly and friends) ---------------------------------------

    def _close_week(self, p: Any, name: str, gone: list[str]) -> None:
        """A rotating playlist has a new week. ``keep``: last week's songs
        become a local copy playlist. ``replace``: they are marked so that
        _prune_orphans deletes their files (with the star / other-playlist
        protection)."""
        monday = (date.fromisoformat(p["week_of"]) if p["week_of"]
                  else week_monday(self.today()) - timedelta(days=7))
        if p["rotation"] == "keep":
            cid, cname = copy_id(p["id"], monday), copy_name(name, monday)
            existing = self.db.membership(cid) if self.db.playlist(cid) is not None else []
            gone = [sid for sid in gone if not self.db.is_excluded(p["id"], sid)]  # you took it out: it stays out
            self.db.add_local_playlist(cid, cname, "weekly", parent_id=p["id"])
            self.db.set_week_of(cid, monday.isoformat())
            ids = list(dict.fromkeys(existing + gone))
            rows = [self.db.track_row(sid) for sid in ids]
            self.db.set_membership(cid, [StateDB.row_to_track(r) for r in rows if r is not None])
            for sid in gone:
                self._removed_reason[sid] = f"last week's song, kept in “{cname}”"
            self._say(f"“{name}” has a new week: last week's {len(gone)} songs are kept "
                      f"as “{cname}”")
            return
        for sid in gone:
            self._rotated_out[sid] = name
            self._removed_reason[sid] = "last week's song; file kept: it is in another playlist"
        self._say(f"“{name}” has a new week: last week's {len(gone)} songs are replaced")

    def _prune_weekly_copies(self, playlist_id: str) -> None:
        """Keep only the newest ``weekly_keep`` copies (0 = all). The songs of
        a removed copy are handled like last week's songs in "replace" mode:
        files go unless starred, still in a playlist, or your own."""
        keep = self.cfg.weekly_keep
        copies = self.db.weekly_copies(playlist_id)
        if keep <= 0 or len(copies) <= keep:
            return
        for old in copies[keep:]:
            members = self.db.membership(old["id"])
            row = self.db.remove_playlist(old["id"])
            if row is not None and row["m3u_relpath"]:
                self._abs(row["m3u_relpath"]).unlink(missing_ok=True)
            for sid in members:
                self._rotated_out.setdefault(sid, old["name"])
            self._say(f"“{old['name']}” removed: only the last {keep} weekly copies are kept")

    def _starred_keys(self) -> set[str] | None:
        """Navidrome's starred songs, or None when they can't be read (then
        nothing is deleted)."""
        if self.starred is None:
            return None
        try:
            return self.starred()
        except Exception as exc:  # noqa: BLE001
            log.warning("could not read starred songs from Navidrome: %s", exc)
            return None

    def _save_scrape_json(self, result: ScrapeResult) -> None:
        try:
            out = self.cfg.db_path.parent / "scrapes" / f"{result.playlist_id}.json"
            write_atomic(out, result.to_json())
        except OSError as exc:
            log.debug("could not save scrape json: %s", exc)

    def set_paused(self, playlist_id: str, paused: bool) -> bool:
        return self.db.set_playlist_paused(playlist_id, paused)

    # -- download ------------------------------------------------------------

    def _download(self, report: SyncReport) -> None:
        now = datetime.now(UTC)
        rows = self.db.wanted_tracks(now.isoformat(timespec="seconds"), self.cfg.max_attempts)
        if self._only_tracks:
            rows = [r for r in rows if r["spotify_id"] in self._only_tracks]
        problem = self._disk_problem() if rows else None
        if problem:
            for row in rows:
                self._outcomes[row["spotify_id"]] = ("deferred", f"not downloaded: {problem}")
            report.disk_low = problem
            log.error("skipping %d download(s): %s", len(rows), problem)
            self._say(f"Downloads paused: {problem}")
            if self.settings.notify.disk_low:
                self._alert("disk_low", "plsync paused downloads: disk nearly full",
                            f"{problem.capitalize()}. Free some space or lower the minimum in Settings → Sync.")
            return
        if rows and self.slskd_ready is not None:
            self._phase("connecting", step="Checking that slskd is logged in to Soulseek")
            try:
                ready, why = self.slskd_ready()
            except Exception as exc:  # noqa: BLE001
                ready, why = False, f"could not check slskd: {exc}"
            if not ready:
                # Not the tracks' fault: don't spend their attempts, retry next run.
                log.error("skipping %d download(s): %s", len(rows), why)
                for row in rows:
                    self._outcomes[row["spotify_id"]] = ("deferred", f"not searched: {why}")
                report.slskd_error = why
                self._say(f"Downloads postponed to the next run: {why}")
                return
        self._phase("downloading", len(rows),
                    f"Searching Soulseek for {len(rows)} track(s)" if rows else None)
        self.queue = [self._queue_entry(r, "waiting") for r in rows]
        by_id = {e["id"]: e for e in self.queue}
        self._wire_events()
        hints = self._album_hints(rows)
        for n, row in enumerate(rows):
            if self._cancel.is_set():
                for rest in rows[n:]:
                    self._outcomes[rest["spotify_id"]] = ("deferred", "not searched: the sync was stopped")
                self._say(f"Stopped: {len(rows) - n} song(s) left for the next sync")
                break
            entry = by_id[row["spotify_id"]]
            entry.update(state="searching", started_at=_now_iso())
            self.progress["entry"] = row["spotify_id"]
            track = StateDB.row_to_track(row)
            sid = track.spotify_id
            name = f"{track.artist_display} – {track.title}"
            self.progress.update(current=name, detail="Searching Soulseek")

            def on_status(status: str, detail: str | None, sid: str = sid) -> None:
                self.db.update_track(sid, status=status, last_error=detail)
                if status == "searching":
                    self.progress["detail"] = "Searching Soulseek"
                elif status == "downloading":
                    self.progress["detail"] = f"Downloading {detail or ''}".strip()

            def may_overwrite(rel: PurePosixPath, own: str | None = row["file_path"] if row["managed"] else None) -> bool:
                return own is not None and self._music_rel(rel) == own

            cover = self._cover(row)
            q = self.settings.quality
            attempts_so_far = int(row["attempts"])
            variants = q.search_variants and attempts_so_far >= 1
            wants_fallback = row["quality_tier"] == "fallback_wanted" or (
                q.fallback == "last_resort" and attempts_so_far + 1 >= q.fallback_after_attempts)
            exclude = self.db.rejected_files(sid)
            aliases = self._aliases(row, track)
            used_fallback = False
            # Fast playlists (v4.1): MP3 320 first, no slow checks; a lower-
            # quality file is replaced later like any last-resort download.
            fast = row["quality_tier"] != "fallback_wanted" and self.db.wants_fast(sid)
            held = None
            try:
                try:
                    resolved = self.resolver.resolve(
                        track, on_status, variants=variants, hold_dir=self.hold_dir, exclude=exclude,
                        **({"match": fast_match(self.settings.match)} if fast else {}),
                        **({"aliases": aliases} if aliases else {}),
                        **({"prefer": [hints[sid]]} if sid in hints and not fast else {}))
                except ResolveError as first:
                    held = first.held
                    if not wants_fallback:
                        raise
                    # Last resort: relaxed quality rules (and every query variant).
                    self.progress["detail"] = "Nothing at full quality; trying lower quality"
                    self._say(f"No full-quality file for {name}; trying lower quality as a last resort",
                              step=False)
                    try:
                        resolved = self.resolver.resolve(
                            track, on_status, match=fallback_match(self.settings.match, q),
                            variants=q.search_variants,
                            hold_dir=self.hold_dir if held is None else None, exclude=exclude,
                            **({"aliases": aliases} if aliases else {}))
                    except ResolveError as second:
                        second.held = held or second.held
                        raise second from first
                    used_fallback = True
                if not fast and self._acoustid_hold(track, resolved, report):
                    now_held = self.db.held_file(sid)
                    if held is not None and now_held and Path(held.path).resolve() != Path(now_held["path"]).resolve():
                        Path(held.path).unlink(missing_ok=True)  # the earlier near miss: replaced by this one
                    entry.update(state="held", reason="AcoustID: a different recording", detail=None, percent=None)
                    self._tick()
                    continue
                layout, playlist = self._layout_for(sid)
                rel = install(resolved.path, track, self.library_root,
                              self._taken_library_paths(sid), may_overwrite=may_overwrite,
                              cover=cover, layout=layout, playlist=playlist)
                self._remove_empty_staging_dirs(resolved.path.parent)
            except ResolveError as exc:
                if exc.kind == "cancelled":  # stopped by you: not the song's fault
                    self.db.update_track(sid, status=row["status"] if row["status"] != "searching" else "pending",
                                         last_error=row["last_error"])
                    self._outcomes[sid] = ("deferred", "the sync was stopped while searching")
                    entry.update(state="waiting", detail="stopped", percent=None)
                    self.progress["download"] = None
                    self._tick()
                    continue
                if exc.held is not None:
                    self._hold(track, exc.held, report)
                    entry.update(state="held", reason=exc.held.reason, detail=None, percent=None)
                    self._tick()
                    continue
                self._fail(row, track, exc, report)
                entry.update(state="failed", attempts=int(row["attempts"]) + 1, reason=str(exc)[:300],
                             detail=None, percent=None)
            except (OSError, RuntimeError, httpx.HTTPError) as exc:
                self._fail(row, track, exc, report)
                entry.update(state="failed", attempts=int(row["attempts"]) + 1, reason=str(exc)[:300],
                             detail=None, percent=None)
            else:
                if held is not None:  # found something better than the near miss
                    Path(held.path).unlink(missing_ok=True)
                spectrum = getattr(resolved, "spectrum", None)
                # A fast MP3 counts as lower quality: replaced when a lossless copy turns up.
                used_fallback = used_fallback or (fast and resolved.audio.fmt not in ("flac", "wav"))
                lower = used_fallback or (spectrum is not None and spectrum.verdict == "lossy")
                self._installed(track, resolved, rel, cover, report,
                                tier="fallback" if used_fallback else None)
                entry.update(state="fallback" if lower else "done", percent=100.0,
                             quality=audio_quality(resolved.audio) + (f", {spectrum.label}" if spectrum and spectrum.label else ""),
                             reason=None,
                             detail=f"from {resolved.candidate.username}" if resolved.candidate else None)
            entry["ended_at"] = _now_iso()
            self.progress["download"] = None
            self._tick()

    def _acoustid_hold(self, track: Track, resolved: ResolvedFile, report: SyncReport) -> bool:
        """AcoustID says the file is another recording: hold it for review.
        Records "verified" when the fingerprint matches. True when held."""
        if not self.settings.match.acoustid_check or self.acoustid_key is None or not track.mb_recording_id:
            return False
        try:
            key = self.acoustid_key()
        except Exception:  # noqa: BLE001
            key = None
        if not key:
            return False
        from plsync.audio.verify import check_acoustid

        verdict, detail = check_acoustid(resolved.path, track.mb_recording_id, key)
        self.db.update_track(track.spotify_id, acoustid=verdict)
        if verdict != "different":
            return False
        self.hold_dir.mkdir(parents=True, exist_ok=True)
        kept = self.hold_dir / f"{track.spotify_id}{resolved.path.suffix.lower()}"
        shutil.move(str(resolved.path), kept)
        self._hold(track, HeldFile(kept, resolved.candidate, resolved.audio, f"{detail} (AcoustID)"), report)
        return True

    @staticmethod
    def _aliases(row: Any, track: Track) -> list[Track]:
        try:
            names = json.loads(row["custom_queries"] or "[]")
        except (ValueError, TypeError, IndexError, KeyError):
            return []
        return [a for a in (alias_track(track, n) for n in names) if a is not None]

    # -- live queue / transfer details for the UI --------------------------------------

    def _queue_entry(self, row: Any, state: str) -> dict[str, Any]:
        artists = json.loads(row["artists_json"] or "[]")
        return {"id": row["spotify_id"], "title": row["title"], "artist": ", ".join(artists),
                "state": state, "attempts": int(row["attempts"]), "max_attempts": self.cfg.max_attempts,
                "percent": None, "detail": None, "reason": row["last_error"], "quality": None,
                "started_at": None, "ended_at": None}

    def _current_entry(self) -> dict[str, Any] | None:
        sid = self.progress.get("entry")
        return next((e for e in self.queue if e["id"] == sid), None)

    def _wire_events(self) -> None:
        if hasattr(self.resolver, "on_event"):
            self.resolver.on_event = self._on_resolver_event
        if hasattr(self.resolver, "stop_level"):
            self.resolver.stop_level = self._stop_level
        if hasattr(self.resolver, "peer_info"):
            self.resolver.peer_info = self.db.peer_map
            self.resolver.on_peer = self.db.record_peer

    def _on_resolver_event(self, ev: dict[str, Any]) -> None:
        """Resolver progress -> the live queue and the popup's download details."""
        entry = self._current_entry()
        kind = ev.get("type")
        dl = dict(self.progress.get("download") or {})
        if kind == "search":
            dl.update(phase="searching", query=ev["query"], query_index=ev["index"], queries=ev["of"],
                      peers=None, files=None, passed=None)
            if entry is not None:
                entry.update(state="searching", percent=None,
                             detail=f"query {ev['index']} of {ev['of']}: {ev['query']}")
        elif kind == "search_result":
            dl.update(peers=ev["peers"], files=ev["files"], passed=ev["passed"])
            if entry is not None:
                entry["detail"] = (f"query {ev['index']} of {ev['of']}: {ev['files']} files from "
                                   f"{ev['peers']} peers, {ev['passed']} passed the filters")
        elif kind == "pacing":
            dl.update(phase="pacing", wait_s=ev["seconds"])
            if entry is not None:
                entry.update(state="searching", percent=None,
                             detail=f"waiting {ev['seconds']} s before the next search, to be kind to the "
                                    "Soulseek network")
        elif kind == "candidate":
            dl.update(phase="downloading", peer=ev["peer"], file=ev["file"], size=ev["size"],
                      quality=ev["quality"], attempt=ev["attempt"], attempts=ev["of"], percent=0.0,
                      speed=None, eta_s=None, queue=None, state="Requested")
            if entry is not None:
                entry.update(state="downloading", percent=0.0,
                             detail=f"file {ev['attempt']} of {ev['of']} from {ev['peer']} ({ev['quality']})")
        elif kind == "transfer":
            dl.update(phase="queued" if str(ev["state"]).startswith(("Queued", "Requested")) else "downloading",
                      state=ev["state"], percent=ev["percent"], speed=ev["speed"], eta_s=ev["eta_s"],
                      queue=ev["queue"], bytes=ev["bytes"], size=ev["size"])
            if entry is not None:
                entry["percent"] = ev["percent"]
                if dl["phase"] == "queued":
                    entry["detail"] = (f"waiting in {ev['peer']}'s queue"
                                       + (f" (place {ev['queue']})" if ev.get("queue") else ""))
        self.progress["download"] = dl

    def queue_view(self) -> dict[str, Any]:
        """The current run's songs, or (when idle) what the next run will try."""
        if self.busy and self.queue:
            return {"running": True, "trigger": self.progress.get("trigger"),
                    "items": [dict(e) for e in self.queue]}
        now = datetime.now(UTC).isoformat(timespec="seconds")
        upcoming = []
        for r in self.db.query(
                """SELECT t.*, MIN(p.added_at) AS p_added, MIN(pt.position) AS pos FROM tracks t
                   JOIN playlist_tracks pt ON pt.spotify_id = t.spotify_id
                   JOIN playlists p ON p.id = pt.playlist_id
                   WHERE t.status IN ('pending', 'failed') AND NOT EXISTS (SELECT 1 FROM playlist_exclusions x
                         WHERE x.playlist_id = pt.playlist_id AND x.spotify_id = pt.spotify_id)
                   GROUP BY t.spotify_id ORDER BY p_added, pos"""):
            e = self._queue_entry(r, "waiting")
            gave_up = r["status"] == "failed" and int(r["attempts"]) >= self.cfg.max_attempts
            due = r["next_attempt_at"] is None or r["next_attempt_at"] <= now
            e.update(state="gave_up" if gave_up else ("waiting" if due else "later"),
                     next_attempt_at=r["next_attempt_at"])
            upcoming.append(e)
        return {"running": False, "items": upcoming, "last_run": [dict(e) for e in self.queue]}

    def _fail(self, row: Any, track: Track, exc: Exception, report: SyncReport) -> None:
        sid = track.spotify_id
        name = f"{track.artist_display} – {track.title}"
        attempts = int(row["attempts"]) + 1
        self.db.update_track(
            sid, status="failed", attempts=attempts, last_error=str(exc)[:500],
            next_attempt_at=retry_at(attempts, self.cfg.retry_base_minutes, datetime.now(UTC)),
            quality_tier=None if row["quality_tier"] == "fallback_wanted" else row["quality_tier"],
        )
        kind = exc.kind if isinstance(exc, ResolveError) else "transfer"
        self._outcomes[sid] = (RESOLVE_OUTCOME.get(kind, "failed"),
                               f"attempt {attempts}/{self.cfg.max_attempts}: {exc}")
        report.failed += 1
        log.warning("track %s (%s - %s) failed [%d/%d]: %s", sid, track.artist_display,
                    track.title, attempts, self.cfg.max_attempts, exc)
        self._say(f"✗ {name}: {str(exc)[:160]}", step=False)

    def _installed(self, track: Track, resolved: ResolvedFile, rel: PurePosixPath,
                   cover: bytes | None, report: SyncReport, *, tier: str | None,
                   source: str = "soulseek") -> None:
        sid = track.spotify_id
        music_rel = self._music_rel(rel)
        quality = audio_quality(resolved.audio)
        spectrum = getattr(resolved, "spectrum", None)
        if spectrum is not None and spectrum.label:
            quality = f"{quality}, {spectrum.label}"
            if spectrum.verdict == "lossy":
                tier = "fallback"  # kept as lower quality: replaced when a real one turns up
        upgrade_at = None
        if tier == "fallback":
            upgrade_at = (datetime.now(UTC) + timedelta(
                hours=self.settings.quality.upgrade_interval_hours)).isoformat(timespec="seconds")
        cand = resolved.candidate
        self.db.update_track(sid, status="done", file_path=music_rel, managed=1,
                             owned_review=0, last_error=None, next_attempt_at=None,
                             art_embedded=1 if cover else 0, quality=quality,
                             quality_tier=tier, upgrade_at=upgrade_at, source=source,
                             src_user=cand.username if cand else None,
                             src_file=cand.filename if cand else None,
                             src_size=cand.size if cand else None,
                             verdict=spectrum.verdict if spectrum is not None else None,
                             cutoff_hz=spectrum.cutoff_hz if spectrum is not None else None,
                             lyrics_by=None, tags_clean=self.today().isoformat())
        self.db.delete_held_file(sid)
        length = getattr(resolved.audio, "length_s", 0) or 0
        self._check_suspect(sid, track.duration_ms, float(length), cand.filename if cand else None,
                            track.primary_artist, track.title)
        name = f"{track.artist_display} – {track.title}"
        who = f" from {resolved.candidate.username}" if resolved.candidate else ""
        if tier == "fallback":
            self._outcomes[sid] = ("fallback", f"{music_rel} ({quality}){who}; lower quality, "
                                               "will be replaced when a better file is found")
            report.fallback += 1
            self._say(f"✓ {name} ({quality}, lower quality; will look for better)", step=False)
        else:
            self._outcomes[sid] = ("downloaded", f"{music_rel} ({quality}){who}")
            report.downloaded += 1
            self._say(f"✓ {name} ({quality})", step=False)
        self._emit_installed(sid)

    def _hold(self, track: Track, held: Any, report: SyncReport) -> None:
        """Keep a near-miss file for the user to listen to and judge."""
        sid = track.spotify_id
        quality = audio_quality(held.audio)
        self.db.set_held_file(sid, path=str(held.path), username=held.candidate.username,
                              filename=held.candidate.filename, reason=held.reason,
                              quality=quality, length_s=held.audio.length_s)
        self.db.update_track(sid, status="held", last_error=held.reason, next_attempt_at=None)
        self._outcomes[sid] = ("held", f"near match kept for review: {held.reason}")
        report.held += 1
        self._say(f"? {track.artist_display} – {track.title}: near match kept for you to "
                  f"review ({held.reason})", step=False)

    # -- last resort: upgrade lower-quality files ------------------------------------

    def _upgrade_fallbacks(self, report: SyncReport) -> None:
        """Search again, with the normal rules, for tracks that only have a
        lower-quality file; replace it when something better is found."""
        if report.slskd_error:
            return
        q = self.settings.quality
        now = datetime.now(UTC)
        rows = self.db.upgrade_candidates(now.isoformat(timespec="seconds"), q.upgrades_per_run)
        self._phase("upgrading", len(rows),
                    f"Looking for better versions of {len(rows)} lower-quality file(s)" if rows else None)
        upgrade_entries = [self._queue_entry(r, "waiting") for r in rows]
        for e in upgrade_entries:
            e["upgrade"] = True
        self.queue += upgrade_entries
        self._wire_events()
        for row in rows:
            track = StateDB.row_to_track(row)
            sid = track.spotify_id
            name = f"{track.artist_display} – {track.title}"
            self.progress.update(current=name, detail="Searching Soulseek at full quality", entry=sid)
            entry = next(e for e in upgrade_entries if e["id"] == sid)
            entry.update(state="searching")
            old_rel = row["file_path"]
            try:
                resolved = self.resolver.resolve(track, None, variants=q.search_variants,
                                                 exclude=self.db.rejected_files(sid))
                cover = self._cover(row)
                layout, playlist = self._layout_for(sid)
                rel = install(resolved.path, track, self.library_root,
                              self._taken_library_paths(sid),
                              may_overwrite=lambda r, own=old_rel: self._music_rel(r) == own,
                              cover=cover, layout=layout, playlist=playlist)
                self._remove_empty_staging_dirs(resolved.path.parent)
            except (ResolveError, OSError, RuntimeError, httpx.HTTPError) as exc:
                later = now + timedelta(hours=q.upgrade_interval_hours)
                self.db.update_track(sid, upgrade_at=later.isoformat(timespec="seconds"))
                log.info("no upgrade yet for %s: %s", name, exc)
                entry.update(state="no_upgrade", reason=str(exc)[:300], detail=None, percent=None)
            else:
                new_rel = self._music_rel(rel)
                # Remembered here, not in the file (v4.1: files carry song metadata only).
                self.db.update_track(sid, upgraded_at=self.today().isoformat(), lyrics_by=None,
                                     tags_clean=self.today().isoformat())
                if old_rel and old_rel != new_rel:
                    old = self._abs(old_rel)
                    if self._inside_library(old):
                        remove_song_file(old)
                        self._prune_empty_dirs(old.parent)
                    self._file_moved(old_rel, new_rel)
                quality = audio_quality(resolved.audio)
                self.db.update_track(sid, file_path=new_rel, quality=quality, quality_tier=None,
                                     upgrade_at=None, art_embedded=1 if cover else 0,
                                     source="soulseek")
                self._outcomes[sid] = ("upgraded", f"replaced the {row['quality'] or 'lower-quality'} "
                                                   f"file with {quality}: {new_rel}")
                report.upgraded += 1
                entry.update(state="upgraded", quality=quality, percent=100.0, detail=None)
                self._say(f"↑ {name}: upgraded to {quality}", step=False)
                self._emit_installed(sid)
            self._tick()

    # -- playlist files -------------------------------------------------------------

    def _in_m3u(self, row: Any) -> bool:
        """Whether a playlist entry is in the playlist's file: there to play, and not left out."""
        return (row["status"] in PLAYABLE and bool(row["file_path"]) and not row["excluded"]
                and self._abs(row["file_path"]).is_file())

    def _write_m3u(self, playlist_id: str) -> None:
        p = self.db.playlist(playlist_id)
        if p is None or not p["name"]:
            return
        taken = {
            PurePosixPath(r["m3u_relpath"]).name
            for r in self.db.playlists()
            if r["m3u_relpath"] and r["id"] != playlist_id
        }
        filename = m3u_filename(p["name"], playlist_id, taken)
        playlists_rel = self.cfg.playlists_subdir.strip("/")
        m3u_rel = f"{playlists_rel}/{filename}" if playlists_rel else filename

        entries = []
        for row in self.db.playlist_entries(playlist_id):
            if not self._in_m3u(row):
                continue
            track = StateDB.row_to_track(row)
            entries.append(M3UEntry(
                duration_s=round(track.duration_ms / 1000),
                display=f"{track.artist_display} - {track.title}",
                music_relpath=row["file_path"],
            ))
        write_atomic(self._abs(m3u_rel), render_m3u(entries, playlists_rel))
        if p["m3u_relpath"] and p["m3u_relpath"] != m3u_rel:
            self._abs(p["m3u_relpath"]).unlink(missing_ok=True)  # playlist was renamed
        if p["m3u_relpath"] != m3u_rel:
            self.db.set_m3u_path(playlist_id, m3u_rel)
