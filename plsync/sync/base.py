"""Shared pieces of the sync: constants, protocols, small pure helpers and the
run report. Used by :mod:`plsync.sync.manager` and its mixins (re-exported there)."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from plsync.library.match import LibraryItem
from plsync.models import ScrapeResult, Track
from plsync.resolve.slskd_client import (
    ResolvedFile,
    StatusCallback,
)
from plsync.sync.db import utcnow
from plsync.tagging.normalize import (
    sanitize_component,
)

log = logging.getLogger(__name__)

READ_KINDS = ("spotify", "deezer")  # playlists read from a service (the others are made by plsync)
SERVICE = {"spotify": "Spotify", "deezer": "Deezer"}

PLAYABLE = ("done", "owned")
ARTWORK_BACKFILL_PER_RUN = 150  # adding a cover rewrites the whole file; spread it out
STAGING_SWEEP_MIN_AGE_S = 600
ACTIVITY_LINES = 40

# The steps of a run, in order, as shown in the UI.
STEPS = (
    ("scraping", "Read playlists from Spotify"),
    ("enriching", "Look up albums and covers"),
    ("library", "Check your music folder"),
    ("connecting", "Connect to Soulseek"),
    ("downloading", "Search and download"),
    ("upgrading", "Look for better versions"),
    ("artwork", "Add album covers"),
    ("playlists", "Write playlist files"),
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Scraper(Protocol):
    def scrape(self, playlist: str) -> ScrapeResult: ...
    def enrich_track(self, track: Track) -> Track: ...


class TrackResolver(Protocol):
    def resolve(self, track: Track, on_status: StatusCallback | None = None) -> ResolvedFile: ...


class OwnedSource(Protocol):
    def candidates(self, track: Track) -> list[LibraryItem]: ...


SIDECAR_EXTS = (".lrc",)  # files next to a song (lyrics) that move and go with it


def remove_song_file(path: Path) -> None:
    """Delete a song file and its sidecar files (.lrc)."""
    path.unlink(missing_ok=True)
    for ext in SIDECAR_EXTS:
        path.with_suffix(ext).unlink(missing_ok=True)


def move_song_file(src: Path, dest: Path) -> None:
    """Move a song file; its sidecar files follow with the new name."""
    sidecars = [(src.with_suffix(e), dest.with_suffix(e)) for e in SIDECAR_EXTS if src.with_suffix(e).exists()]
    os.replace(src, dest)
    for a, b in sidecars:
        try:
            os.replace(a, b)
        except OSError as exc:
            log.warning("could not move %s with its song: %s", a.name, exc)




# --------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class RemovalCheck:
    removed: list[str]
    added: list[str]
    fraction: float
    allowed: bool


def check_removals(old_ids: list[str], new_ids: list[str], max_fraction: float) -> RemovalCheck:
    """Diff two membership lists and decide whether the removal share is
    within the safety threshold."""
    old_set, new_set = set(old_ids), set(new_ids)
    removed = [s for s in old_ids if s not in new_set]
    added = [s for s in new_ids if s not in old_set]
    unique_old = len(old_set)
    fraction = len(set(removed)) / unique_old if unique_old else 0.0
    return RemovalCheck(removed, added, fraction, fraction <= max_fraction)


def retry_at(attempts: int, base_minutes: float, now: datetime) -> str:
    """Next retry time: base * 2^(attempts-1), capped at 7 days."""
    minutes = min(base_minutes * (2 ** max(attempts - 1, 0)), 7 * 24 * 60)
    return (now + timedelta(minutes=minutes)).isoformat(timespec="seconds")


def m3u_filename(name: str, playlist_id: str, taken: set[str]) -> str:
    base = sanitize_component(name or playlist_id, playlist_id)
    candidate = f"{base}.m3u8"
    if candidate in taken:
        candidate = f"{base} [{playlist_id[:8]}].m3u8"
    return candidate


def derive_outcome(row: Any, max_attempts: int) -> tuple[str, str]:
    """Outcome for a track nothing happened to in this run (pure)."""
    status = row["status"]
    if status == "done":
        if "quality_tier" in row.keys() and row["quality_tier"] == "fallback":
            return "unchanged", f"lower-quality file ({row['quality'] or '?'}); looking for a better one"
        return "unchanged", "already in the library"
    if status == "held":
        return "held", "a near match is waiting for your decision under Review"
    if status == "skipped":
        return "skipped", f"skipped by you: {row['last_error'] or 'no reason given'}"
    if status == "owned":
        return "owned", f"using your file {row['file_path']}"
    if status == "failed":
        if int(row["attempts"]) >= max_attempts:
            return "failed", f"gave up after {row['attempts']} attempts: {row['last_error'] or ''}".strip()
        when = (row["next_attempt_at"] or "")[:16].replace("T", " ")
        when = f"after {when} UTC" if when else "soon"
        return "deferred", f"next attempt {when}: {row['last_error'] or ''}".strip()
    return "deferred", "not attempted in this run"


RESOLVE_OUTCOME = {"not_found": "not_found", "mismatch": "mismatch", "transfer": "failed"}


# --------------------------------------------------------------------------
# Manager
# --------------------------------------------------------------------------


@dataclass
class SyncReport:
    started_at: str = field(default_factory=utcnow)
    finished_at: str | None = None
    run_id: int | None = None
    trigger: str = "manual"
    playlists: dict[str, str] = field(default_factory=dict)
    downloaded: int = 0
    owned: int = 0
    failed: int = 0
    removed_files: int = 0
    relocated: int = 0
    artwork: int = 0
    fallback: int = 0
    upgraded: int = 0
    held: int = 0
    slskd_error: str | None = None
    disk_low: str | None = None
    cancelled: bool = False
    scan_triggered: bool = False
    # Folders where one cover image would be shown for many albums.
    folder_art: list[dict[str, Any]] = field(default_factory=list)
