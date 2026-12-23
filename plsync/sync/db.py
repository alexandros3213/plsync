"""SQLite state store. One connection guarded by a lock; WAL mode so the web
UI can read while the sync worker writes."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from plsync.models import Track

# held: a near-miss file is waiting in the review list; skipped: the user gave up on it.
STATUSES = ("pending", "searching", "downloading", "done", "owned", "failed", "removed",
            "held", "skipped")

# Run-log outcomes, one per playlist track per run.
OUTCOMES = ("downloaded", "owned", "not_found", "mismatch", "failed", "deferred",
            "unchanged", "removed", "skipped", "uploaded", "fallback", "upgraded", "held",
            "excluded", "deleted", "kept", "replaced")

SCHEMA_VERSION = 13  # 13 = kept songs, sharing, app tokens, upload log, 12 = clean tags + fast playlists, 11 = changelog + releases, 10 = plugins, 9 = audio checks + peer reputation, 8 = per-song control, 7 = settings profiles, 6 = weekly playlists + Discover switch, 5 = credential checks, 4 = MusicBrainz + Discovery, 3 = Phase 2, 2 = artwork, 1 = v2.1, 0 = v1/v2

SCHEMA = """
CREATE TABLE IF NOT EXISTS playlists (
    id            TEXT PRIMARY KEY,
    url           TEXT NOT NULL,
    name          TEXT,
    m3u_relpath   TEXT,
    added_at      TEXT NOT NULL,
    last_sync_at  TEXT,
    last_status   TEXT,
    last_error    TEXT,
    track_count   INTEGER
);
CREATE TABLE IF NOT EXISTS tracks (
    spotify_id       TEXT PRIMARY KEY,
    artists_json     TEXT NOT NULL,
    title            TEXT NOT NULL,
    album            TEXT,
    duration_ms      INTEGER NOT NULL,
    track_number     INTEGER,
    disc_number      INTEGER,
    enriched         INTEGER NOT NULL DEFAULT 0,
    status           TEXT NOT NULL DEFAULT 'pending',
    file_path        TEXT,
    attempts         INTEGER NOT NULL DEFAULT 0,
    last_error       TEXT,
    next_attempt_at  TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS playlist_tracks (
    playlist_id  TEXT NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    position     INTEGER NOT NULL,
    spotify_id   TEXT NOT NULL REFERENCES tracks(spotify_id),
    PRIMARY KEY (playlist_id, position)
);
CREATE INDEX IF NOT EXISTS idx_pt_track ON playlist_tracks(spotify_id);
CREATE INDEX IF NOT EXISTS idx_tracks_status ON tracks(status);
"""

# Added in schema version 1 (v2.1). Tables are created idempotently; columns
# are added only if missing, so a v1/v2 database upgrades in place.
SCHEMA_V1_TABLES = """
CREATE TABLE IF NOT EXISTS library_files (
    path          TEXT PRIMARY KEY,      -- posix, relative to the music folder
    size          INTEGER NOT NULL,
    mtime_ns      INTEGER NOT NULL,
    fmt           TEXT,
    artists_json  TEXT NOT NULL DEFAULT '[]',
    title         TEXT,
    album         TEXT,
    duration_ms   INTEGER,
    spotify_id    TEXT,
    tag_source    TEXT NOT NULL DEFAULT 'tags',   -- tags | filename
    scanned_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lib_spotify ON library_files(spotify_id);
CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger      TEXT NOT NULL,              -- scheduled | manual
    playlist_id  TEXT,                       -- set when only one playlist was synced
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    status       TEXT NOT NULL DEFAULT 'running',  -- running | ok | error
    summary_json TEXT
);
CREATE TABLE IF NOT EXISTS run_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    playlist_id  TEXT NOT NULL,
    spotify_id   TEXT NOT NULL,
    position     INTEGER,
    artist       TEXT,
    title        TEXT,
    outcome      TEXT NOT NULL,
    reason       TEXT,
    at           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_run ON run_events(run_id, playlist_id);
CREATE INDEX IF NOT EXISTS idx_events_at ON run_events(at);
CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value_json  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS secrets (
    name        TEXT PRIMARY KEY,
    ciphertext  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
"""

# (column, DDL). managed=1 means the worker installed the file and may move or
# delete it; every track from before v2.1 was worker-installed.
TRACK_COLUMNS_V1 = (
    ("managed", "INTEGER NOT NULL DEFAULT 1"),
    ("owned_review", "INTEGER NOT NULL DEFAULT 0"),
    ("skip_owned", "INTEGER NOT NULL DEFAULT 0"),
)


# Added in schema version 2 (v2.2).
# cover_url: '' = looked up, none found; NULL = not looked up yet.
# art_embedded: 1 once the cover is embedded in a managed file.
TRACK_COLUMNS_V2 = (
    ("cover_url", "TEXT"),
    ("preview_url", "TEXT"),
    ("art_embedded", "INTEGER NOT NULL DEFAULT 0"),
)
PLAYLIST_COLUMNS_V2 = (
    ("image_url", "TEXT"),
)
# Added in schema version 3 (Phase 2).
# quality_tier: 'fallback' = last-resort file, upgraded when a better one appears.
# source: where a done track's file came from (soulseek | upload | library).
TRACK_COLUMNS_V3 = (
    ("quality_tier", "TEXT"),
    ("upgrade_at", "TEXT"),
    ("source", "TEXT"),
    ("quality", "TEXT"),
)
# Added in schema version 4: MusicBrainz metadata, playlist kinds, Discovery.
# mb_checked: when MusicBrainz was asked (NULL = not yet); retag: tags need
# rewriting on a managed file because metadata changed.
TRACK_COLUMNS_V4 = (
    ("year", "INTEGER"),
    ("album_artist", "TEXT"),
    ("mb_recording_id", "TEXT"),
    ("mb_release_id", "TEXT"),
    ("mb_release_group_id", "TEXT"),
    ("mb_artist_ids", "TEXT"),
    ("mb_cover_url", "TEXT"),
    ("mb_checked", "TEXT"),
    ("meta_source", "TEXT"),
    ("retag", "INTEGER NOT NULL DEFAULT 0"),
)
PLAYLIST_COLUMNS_V4 = (
    ("kind", "TEXT NOT NULL DEFAULT 'spotify'"),   # spotify | discovery
    ("paused", "INTEGER NOT NULL DEFAULT 0"),
)
SCHEMA_V4_TABLES = """
CREATE TABLE IF NOT EXISTS discovery_candidates (
    id            TEXT PRIMARY KEY,        -- "mb:<recording mbid>"
    artist        TEXT NOT NULL,
    artist_mbid   TEXT,
    title         TEXT NOT NULL,
    album         TEXT,
    release_mbid  TEXT,
    duration_ms   INTEGER,
    cover_url     TEXT,
    preview_ref   TEXT,                    -- "deezer:<id>"
    source        TEXT,                    -- deezer | listenbrainz | lastfm
    score         REAL NOT NULL DEFAULT 0,
    reason        TEXT,
    state         TEXT NOT NULL DEFAULT 'new',   -- new | picked | dismissed | delivered
    batch_id      TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_disc_state ON discovery_candidates(state, score);
CREATE TABLE IF NOT EXISTS discovery_blocked_artists (
    artist_key  TEXT PRIMARY KEY,    -- folded name
    name        TEXT NOT NULL,
    blocked_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS artist_mbids (
    name_key    TEXT PRIMARY KEY,    -- folded name
    mbid        TEXT,                -- NULL = looked up, not found
    name        TEXT,
    checked_at  TEXT NOT NULL
);
"""

# Added in schema version 6: rotating playlists (Discover Weekly), their weekly
# copies, and the per-playlist "use for Discover" switch.
PLAYLIST_COLUMNS_V6 = (
    ("rotation", "TEXT"),                          # NULL | keep | replace
    ("discover_use", "INTEGER NOT NULL DEFAULT 0"),
    ("parent_id", "TEXT"),                         # weekly copy -> its rotating playlist
    ("week_of", "TEXT"),                           # Monday the current songs appeared
)

# Added in schema version 9: audio checks and Soulseek peer reputation.
# verdict: spectrum check (ok | lossy | upsampled | unknown); acoustid:
# verified | different | unknown.
TRACK_COLUMNS_V9 = (
    ("verdict", "TEXT"),
    ("cutoff_hz", "INTEGER"),
    ("acoustid", "TEXT"),
    ("dz_checked", "TEXT"),  # when Deezer was asked (for songs MusicBrainz doesn't know)
)
SCHEMA_V9_TABLES = """
CREATE TABLE IF NOT EXISTS peer_stats (
    username        TEXT PRIMARY KEY,
    ok              INTEGER NOT NULL DEFAULT 0,
    transfer        INTEGER NOT NULL DEFAULT 0,   -- stalled, queued too long, failed transfer
    corrupt         INTEGER NOT NULL DEFAULT 0,   -- wrong size, unreadable
    mismatch        INTEGER NOT NULL DEFAULT 0,   -- wrong length or quality
    fake            INTEGER NOT NULL DEFAULT 0,   -- lossless made from MP3
    streak          INTEGER NOT NULL DEFAULT 0,   -- failures in a row
    last_at         TEXT,
    cooldown_until  TEXT
);
"""
# Added in schema version 10: plugins (state, their own storage, their log).
SCHEMA_V10_TABLES = """
CREATE TABLE IF NOT EXISTS plugin_state (
    id              TEXT PRIMARY KEY,
    enabled         INTEGER NOT NULL DEFAULT 0,
    settings        TEXT,              -- JSON: values changed on the Plugins page
    last_error      TEXT,
    disabled_reason TEXT,              -- why plsync switched it off
    updated_at      TEXT
);
CREATE TABLE IF NOT EXISTS plugin_data (
    plugin_id   TEXT NOT NULL,
    key         TEXT NOT NULL,
    value       TEXT NOT NULL,         -- JSON
    updated_at  TEXT,
    PRIMARY KEY (plugin_id, key)
);
CREATE TABLE IF NOT EXISTS plugin_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    plugin_id   TEXT NOT NULL,
    at          TEXT NOT NULL,
    level       TEXT NOT NULL,
    message     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS plugin_log_by_plugin ON plugin_log (plugin_id, id);
"""
PLUGIN_STATE_FIELDS = ("enabled", "settings", "last_error", "disabled_reason")

# Added in schema version 11: what changed at each read of a playlist, and
# new releases by artists you play (Release Radar).
SCHEMA_V11_TABLES = """
CREATE TABLE IF NOT EXISTS playlist_changes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id TEXT NOT NULL,
    at          TEXT NOT NULL,
    run_id      INTEGER,
    added       TEXT NOT NULL,          -- JSON list of song ids
    removed     TEXT NOT NULL,          -- JSON list of song ids
    first       INTEGER NOT NULL DEFAULT 0   -- the first read: everything is "added"
);
CREATE INDEX IF NOT EXISTS playlist_changes_by_playlist ON playlist_changes (playlist_id, id);
CREATE TABLE IF NOT EXISTS releases (
    id            TEXT PRIMARY KEY,      -- "dz:<deezer album id>"
    artist        TEXT NOT NULL,
    artist_ref    TEXT,
    title         TEXT NOT NULL,
    record_type   TEXT,                  -- album | ep | single | compile
    release_date  TEXT,
    cover_url     TEXT,
    link          TEXT,
    reason        TEXT,
    state         TEXT NOT NULL DEFAULT 'new',   -- new | dismissed | fetched
    playlist_id   TEXT,
    found_at      TEXT,
    updated_at    TEXT
);
"""

# Added in schema version 12 (v4.1): files carry only the song's own metadata.
# upgraded_at: when plsync replaced a lower-quality copy (was a "plsync:upgraded"
# comment in the file); lyrics_by: the plugin that wrote the file's lyrics (other
# lyrics, e.g. the uploader's, are removed); tags_clean: when the file's tags were
# last rewritten to song metadata only.
TRACK_COLUMNS_V12 = (
    ("upgraded_at", "TEXT"),
    ("lyrics_by", "TEXT"),
    ("tags_clean", "TEXT"),
)
# fast: download at lower quality first (MP3 320), upgrade later.
PLAYLIST_COLUMNS_V12 = (
    ("fast", "INTEGER NOT NULL DEFAULT 0"),
)
# Playlists that are fast by default: Discover's own and weekly ones.
FAST_KINDS = ("discovery", "sister", "weekly", "album")

# Added in schema version 13 (v4.3, vision 9).
# kept_at/kept_via: a Discover/weekly song you saved to one of your own
# playlists (never deleted, moved into the library, in "Kept"); suspect: why
# plsync thinks a downloaded file may be the wrong song (Review -> Maybe wrong).
TRACK_COLUMNS_V13 = (
    ("kept_at", "TEXT"),
    ("kept_via", "TEXT"),
    ("suspect", "TEXT"),
    ("suspect_at", "TEXT"),
)
# share: 1 = this playlist's songs are shared on Soulseek (the share folder).
PLAYLIST_COLUMNS_V13 = (
    ("share", "INTEGER NOT NULL DEFAULT 1"),
)
SCHEMA_V13_TABLES = """
CREATE TABLE IF NOT EXISTS client_tokens (      -- app tokens (the phone and desktop apps)
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    token_hash    TEXT NOT NULL UNIQUE,         -- sha256 of the token; the token is shown once
    created_at    TEXT NOT NULL,
    last_used_at  TEXT
);
CREATE TABLE IF NOT EXISTS upload_log (         -- what slskd uploaded (slskd forgets finished transfers)
    id            TEXT PRIMARY KEY,             -- slskd's transfer id
    username      TEXT NOT NULL,
    filename      TEXT NOT NULL,                -- as the peer saw it (share path)
    size          INTEGER,
    bytes         INTEGER,
    state         TEXT,
    music_rel     TEXT,                         -- the song file, when plsync knows it
    started_at    TEXT,
    ended_at      TEXT,
    seen_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_upload_rel ON upload_log(music_rel);
"""

PEER_OUTCOMES = ("ok", "transfer", "corrupt", "mismatch", "fake")
PEER_COOLDOWN_AFTER = 3
PEER_COOLDOWN_HOURS = 24

# Added in schema version 8: per-song control. custom_queries: the user's own
# search names (JSON list); src_*: the Soulseek file a download came from, so
# "search again for a different version" can skip it.
TRACK_COLUMNS_V8 = (
    ("custom_queries", "TEXT"),
    ("src_user", "TEXT"),
    ("src_file", "TEXT"),
    ("src_size", "INTEGER"),
)
SCHEMA_V8_TABLES = """
CREATE TABLE IF NOT EXISTS playlist_exclusions (   -- "Never include" (per playlist)
    playlist_id  TEXT NOT NULL,
    spotify_id   TEXT NOT NULL,
    excluded_at  TEXT NOT NULL,
    PRIMARY KEY (playlist_id, spotify_id)
);
CREATE TABLE IF NOT EXISTS playlist_extras (       -- songs you added that aren't on Spotify
    playlist_id  TEXT NOT NULL,
    spotify_id   TEXT NOT NULL,                     -- "up:<uuid>"
    after_id     TEXT,                              -- placed after this song (NULL = at the end)
    added_at     TEXT NOT NULL,
    PRIMARY KEY (playlist_id, spotify_id)
);
"""

# A track counts as wanted/kept only through a membership the user didn't exclude.
ACTIVE_MEMBER = ("EXISTS (SELECT 1 FROM playlist_tracks pt WHERE pt.spotify_id = t.spotify_id AND NOT EXISTS "
                 "(SELECT 1 FROM playlist_exclusions x WHERE x.playlist_id = pt.playlist_id "
                 "AND x.spotify_id = pt.spotify_id))")

# Added in schema version 7: named settings profiles and small app state.
SCHEMA_V7_TABLES = """
CREATE TABLE IF NOT EXISTS settings_profiles (
    name        TEXT PRIMARY KEY,
    values_json TEXT NOT NULL,      -- the UI settings (key -> value) when it was saved
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_meta (
    key         TEXT PRIMARY KEY,
    value       TEXT
);
"""

# Added in schema version 5: the last result of testing each stored login.
SCHEMA_V5_TABLES = """
CREATE TABLE IF NOT EXISTS credential_checks (
    service     TEXT PRIMARY KEY,   -- soulseek | navidrome | listenbrainz | lastfm
    ok          INTEGER NOT NULL,
    message     TEXT,
    checked_at  TEXT NOT NULL,
    last_ok_at  TEXT
);
"""

SCHEMA_V3_TABLES = """
CREATE TABLE IF NOT EXISTS held_files (
    spotify_id   TEXT PRIMARY KEY,
    path         TEXT NOT NULL,          -- absolute path in the hold folder
    username     TEXT,
    filename     TEXT,
    reason       TEXT NOT NULL,
    quality      TEXT,
    length_s     REAL,
    held_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rejected_files (
    spotify_id   TEXT NOT NULL,
    username     TEXT NOT NULL,
    filename     TEXT NOT NULL,
    rejected_at  TEXT NOT NULL,
    PRIMARY KEY (spotify_id, username, filename)
);
"""


def utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class StateDB:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA)
            self._migrate()

    def _migrate(self) -> None:
        version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        if version >= SCHEMA_VERSION:
            return
        self._conn.executescript(SCHEMA_V1_TABLES)
        self._conn.executescript(SCHEMA_V3_TABLES)
        self._conn.executescript(SCHEMA_V4_TABLES)
        self._conn.executescript(SCHEMA_V5_TABLES)
        self._conn.executescript(SCHEMA_V7_TABLES)
        self._conn.executescript(SCHEMA_V8_TABLES)
        self._conn.executescript(SCHEMA_V9_TABLES)
        self._conn.executescript(SCHEMA_V10_TABLES)
        self._conn.executescript(SCHEMA_V11_TABLES)
        self._conn.executescript(SCHEMA_V13_TABLES)
        self._add_columns("tracks", TRACK_COLUMNS_V1 + TRACK_COLUMNS_V2 + TRACK_COLUMNS_V3
                          + TRACK_COLUMNS_V4 + TRACK_COLUMNS_V8 + TRACK_COLUMNS_V9 + TRACK_COLUMNS_V12
                          + TRACK_COLUMNS_V13)
        pl_cols = {r[1] for r in self._conn.execute("PRAGMA table_info(playlists)")}
        had_discover_use, had_fast = "discover_use" in pl_cols, "fast" in pl_cols
        self._add_columns("playlists", PLAYLIST_COLUMNS_V2 + PLAYLIST_COLUMNS_V4 + PLAYLIST_COLUMNS_V6
                          + PLAYLIST_COLUMNS_V12 + PLAYLIST_COLUMNS_V13)
        if not had_discover_use:
            # Playlists that existed before the switch keep feeding Discover, so
            # its results don't change silently; new playlists start switched off.
            self._conn.execute("UPDATE playlists SET discover_use=1 WHERE kind='spotify'")
        if not had_fast:
            # Discover playlists (and Discover Weekly) download fast by default.
            marks = ",".join("?" for _ in FAST_KINDS)
            self._conn.execute(f"UPDATE playlists SET fast=1 WHERE kind IN ({marks}) OR rotation IS NOT NULL",
                               FAST_KINDS)
        self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _add_columns(self, table: str, columns: tuple[tuple[str, str], ...]) -> None:
        existing = {r[1] for r in self._conn.execute(f"PRAGMA table_info({table})")}
        for name, ddl in columns:
            if name not in existing:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")

    @property
    def schema_version(self) -> int:
        return int(self.query("PRAGMA user_version")[0][0])

    def close(self) -> None:
        self._conn.close()

    def backup_to(self, path: Path | str) -> None:
        """A consistent copy of the whole database (SQLite online backup)."""
        dst = sqlite3.connect(str(path))
        try:
            with self._lock:
                self._conn.backup(dst)
        finally:
            dst.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def query(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, params))

    # -- playlists ------------------------------------------------------------

    def add_playlist(self, playlist_id: str, url: str, kind: str = "spotify") -> bool:
        with self.tx() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO playlists (id, url, added_at, kind) VALUES (?, ?, ?, ?)",
                (playlist_id, url, utcnow(), kind),
            )
            return cur.rowcount > 0

    def remove_playlist(self, playlist_id: str) -> sqlite3.Row | None:
        with self.tx() as c:
            row = c.execute("SELECT * FROM playlists WHERE id=?", (playlist_id,)).fetchone()
            c.execute("DELETE FROM playlist_tracks WHERE playlist_id=?", (playlist_id,))
            c.execute("DELETE FROM playlists WHERE id=?", (playlist_id,))
            return row

    def playlists(self) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM playlists ORDER BY added_at")

    def playlist(self, playlist_id: str) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM playlists WHERE id=?", (playlist_id,))
        return rows[0] if rows else None

    def record_playlist_result(
        self,
        playlist_id: str,
        *,
        status: str,
        error: str | None,
        name: str | None = None,
        track_count: int | None = None,
        image_url: str | None = None,
    ) -> None:
        with self.tx() as c:
            c.execute(
                """UPDATE playlists SET last_sync_at=?, last_status=?, last_error=?,
                   name=COALESCE(?, name), track_count=COALESCE(?, track_count),
                   image_url=COALESCE(?, image_url)
                   WHERE id=?""",
                (utcnow(), status, error, name, track_count, image_url, playlist_id),
            )

    def set_m3u_path(self, playlist_id: str, relpath: str | None) -> None:
        with self.tx() as c:
            c.execute("UPDATE playlists SET m3u_relpath=? WHERE id=?", (relpath, playlist_id))

    def membership(self, playlist_id: str, *, include_extras: bool = True) -> list[str]:
        sql = "SELECT spotify_id FROM playlist_tracks WHERE playlist_id=?"
        if not include_extras:
            sql += (" AND spotify_id NOT IN (SELECT spotify_id FROM playlist_extras "
                    "WHERE playlist_id=playlist_tracks.playlist_id)")
        rows = self.query(
            sql + " ORDER BY position",
            (playlist_id,),
        )
        return [r["spotify_id"] for r in rows]

    # -- tracks ---------------------------------------------------------------

    @staticmethod
    def row_to_track(row: sqlite3.Row, position: int = 0) -> Track:
        return Track(
            spotify_id=row["spotify_id"],
            artists=tuple(json.loads(row["artists_json"])),
            title=row["title"],
            album=row["album"],
            duration_ms=row["duration_ms"],
            position=position,
            track_number=row["track_number"],
            disc_number=row["disc_number"],
            cover_url=row["cover_url"] or None,
            preview_url=row["preview_url"] or None,
            year=row["year"],
            album_artist=row["album_artist"],
            mb_recording_id=row["mb_recording_id"],
            mb_release_id=row["mb_release_id"],
            mb_release_group_id=row["mb_release_group_id"],
            mb_artist_ids=tuple(json.loads(row["mb_artist_ids"] or "[]")),
        )

    def track_row(self, spotify_id: str) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM tracks WHERE spotify_id=?", (spotify_id,))
        return rows[0] if rows else None

    def apply_scrape(
        self,
        playlist_id: str,
        tracks: list[Track],
        *,
        keep_missing: bool,
    ) -> None:
        """Upsert track metadata and replace the playlist's membership in one
        transaction. With ``keep_missing`` (partial scrape), previously known
        members absent from ``tracks`` are kept, appended after the new list."""
        now = utcnow()
        with self.tx() as c:
            for t in tracks:
                c.execute(
                    """INSERT INTO tracks (spotify_id, artists_json, title, album, duration_ms,
                           track_number, disc_number, cover_url, preview_url, status,
                           created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                       ON CONFLICT(spotify_id) DO UPDATE SET
                           artists_json=excluded.artists_json,
                           title=excluded.title,
                           duration_ms=excluded.duration_ms,
                           album=COALESCE(excluded.album, tracks.album),
                           track_number=COALESCE(excluded.track_number, tracks.track_number),
                           disc_number=COALESCE(excluded.disc_number, tracks.disc_number),
                           cover_url=COALESCE(excluded.cover_url, tracks.cover_url),
                           preview_url=COALESCE(excluded.preview_url, tracks.preview_url),
                           updated_at=CASE WHEN tracks.artists_json != excluded.artists_json
                                             OR tracks.title != excluded.title
                                           THEN excluded.updated_at ELSE tracks.updated_at END""",
                    (t.spotify_id, json.dumps(list(t.artists), ensure_ascii=False), t.title,
                     t.album, t.duration_ms, t.track_number, t.disc_number, t.cover_url,
                     t.preview_url, now, now),
                )
            new_ids = [t.spotify_id for t in tracks]
            if keep_missing:
                old = [r["spotify_id"] for r in c.execute(
                    "SELECT spotify_id FROM playlist_tracks WHERE playlist_id=? ORDER BY position",
                    (playlist_id,))]
                seen = set(new_ids)
                new_ids += [s for s in old if s not in seen]
            extras = c.execute("SELECT spotify_id, after_id FROM playlist_extras WHERE playlist_id=? "
                               "ORDER BY added_at, rowid", (playlist_id,)).fetchall()
            self._write_order(c, playlist_id, merge_extras(new_ids, [(e[0], e[1]) for e in extras]))

    @staticmethod
    def _write_order(c: sqlite3.Connection, playlist_id: str, ids: list[str]) -> None:
        c.execute("DELETE FROM playlist_tracks WHERE playlist_id=?", (playlist_id,))
        c.executemany(
            "INSERT INTO playlist_tracks (playlist_id, position, spotify_id) VALUES (?, ?, ?)",
            [(playlist_id, i, sid) for i, sid in enumerate(dict.fromkeys(ids))],
        )

    def upsert_local_track(self, t: Any, status: str = "pending") -> None:
        """A song that isn't on Spotify ("up:" id)."""
        now = utcnow()
        with self.tx() as c:
            c.execute(
                """INSERT INTO tracks (spotify_id, artists_json, title, album, duration_ms, track_number,
                       disc_number, status, enriched, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                   ON CONFLICT(spotify_id) DO UPDATE SET artists_json=excluded.artists_json,
                       title=excluded.title, album=excluded.album, duration_ms=excluded.duration_ms,
                       updated_at=excluded.updated_at""",
                (t.spotify_id, json.dumps(list(t.artists), ensure_ascii=False), t.title, t.album,
                 t.duration_ms, t.track_number, t.disc_number, status, now, now))

    def add_extra(self, playlist_id: str, spotify_id: str, after_id: str | None) -> None:
        self.add_extras(playlist_id, [(spotify_id, after_id)])

    def add_extras(self, playlist_id: str, songs: list[tuple[str, str | None]]) -> None:
        """Your own songs in a playlist: (song, the song it comes after; None = at the end)."""
        now = utcnow()
        with self.tx() as c:
            c.executemany("INSERT OR REPLACE INTO playlist_extras VALUES (?, ?, ?, ?)",
                          [(playlist_id, sid, after, now) for sid, after in songs])
            current = [r[0] for r in c.execute(
                "SELECT spotify_id FROM playlist_tracks WHERE playlist_id=? ORDER BY position", (playlist_id,))]
            self._write_order(c, playlist_id, merge_extras(current, songs))

    def drop_extras(self, playlist_id: str, spotify_ids: list[str]) -> None:
        """These songs are in the playlist on Spotify now, so they aren't *your* extra songs any more."""
        with self.tx() as c:
            c.executemany("DELETE FROM playlist_extras WHERE playlist_id=? AND spotify_id=?",
                          [(playlist_id, sid) for sid in spotify_ids])

    def remove_extra(self, playlist_id: str, spotify_id: str) -> bool:
        with self.tx() as c:
            gone = c.execute("DELETE FROM playlist_extras WHERE playlist_id=? AND spotify_id=?",
                             (playlist_id, spotify_id)).rowcount > 0
            c.execute("DELETE FROM playlist_tracks WHERE playlist_id=? AND spotify_id=?",
                      (playlist_id, spotify_id))
            return gone

    def is_extra(self, playlist_id: str, spotify_id: str) -> bool:
        return bool(self.query("SELECT 1 FROM playlist_extras WHERE playlist_id=? AND spotify_id=?",
                               (playlist_id, spotify_id)))

    def set_excluded(self, playlist_id: str, spotify_id: str, excluded: bool) -> None:
        with self.tx() as c:
            if excluded:
                c.execute("INSERT OR IGNORE INTO playlist_exclusions VALUES (?, ?, ?)",
                          (playlist_id, spotify_id, utcnow()))
            else:
                c.execute("DELETE FROM playlist_exclusions WHERE playlist_id=? AND spotify_id=?",
                          (playlist_id, spotify_id))

    def is_excluded(self, playlist_id: str, spotify_id: str) -> bool:
        return bool(self.query("SELECT 1 FROM playlist_exclusions WHERE playlist_id=? AND spotify_id=?",
                               (playlist_id, spotify_id)))

    def update_track(self, spotify_id: str, **fields: Any) -> None:
        if not fields:
            return
        allowed = {"album", "track_number", "disc_number", "enriched", "status", "file_path",
                   "attempts", "last_error", "next_attempt_at", "managed", "owned_review",
                   "skip_owned", "cover_url", "preview_url", "art_embedded", "quality_tier",
                   "upgrade_at", "source", "quality", "year", "album_artist", "mb_recording_id",
                   "mb_release_id", "mb_release_group_id", "mb_artist_ids", "mb_cover_url",
                   "mb_checked", "meta_source", "retag", "custom_queries", "src_user", "src_file",
                   "src_size", "verdict", "cutoff_hz", "acoustid", "dz_checked",
                   "upgraded_at", "lyrics_by", "tags_clean"}
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"cannot update {bad}")
        if "status" in fields and fields["status"] not in STATUSES:
            raise ValueError(f"bad status {fields['status']}")
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.tx() as c:
            c.execute(
                f"UPDATE tracks SET {cols}, updated_at=? WHERE spotify_id=?",
                (*fields.values(), utcnow(), spotify_id),
            )

    def set_quality(self, spotify_id: str, quality: str) -> None:
        """Remember a file's quality label without touching updated_at (it
        is read from the file, nothing about the song changed)."""
        with self.tx() as c:
            c.execute("UPDATE tracks SET quality=? WHERE spotify_id=?", (quality, spotify_id))

    def mark_tags_clean(self, spotify_id: str, day: str, **fields: Any) -> None:
        """The file's tags were rewritten to song metadata only (Clean tags).
        ``fields``: upgraded_at / lyrics_by learned from the old file. Leaves
        updated_at alone."""
        cols = {"tags_clean": day, **{k: v for k, v in fields.items() if k in ("upgraded_at", "lyrics_by", "art_embedded")}}
        with self.tx() as c:
            c.execute(f"UPDATE tracks SET {', '.join(f'{k}=?' for k in cols)} WHERE spotify_id=?",
                      (*cols.values(), spotify_id))

    def set_lyrics_by(self, spotify_id: str, plugin_id: str | None) -> None:
        """Which plugin wrote the file's lyrics (kept on retags; any other
        lyrics are removed). Leaves updated_at alone."""
        with self.tx() as c:
            c.execute("UPDATE tracks SET lyrics_by=? WHERE spotify_id=?", (plugin_id, spotify_id))

    def tracks_needing_enrichment(self) -> list[sqlite3.Row]:
        return self.query(
            f"""SELECT t.* FROM tracks t WHERE (t.enriched=0 OR t.cover_url IS NULL)
               AND t.status != 'removed' AND {ACTIVE_MEMBER}"""
        )

    def wanted_tracks(self, now_iso: str, max_attempts: int) -> list[sqlite3.Row]:
        """Tracks in some playlist that should be downloaded now, in a stable
        order (first playlist added, then playlist position)."""
        return self.query(
            """SELECT t.*, MIN(p.added_at) AS p_added, MIN(pt.position) AS pos
               FROM tracks t
               JOIN playlist_tracks pt ON pt.spotify_id = t.spotify_id
               JOIN playlists p ON p.id = pt.playlist_id
               WHERE (t.status = 'pending'
                  OR (t.status = 'failed' AND t.attempts < ?
                      AND (t.next_attempt_at IS NULL OR t.next_attempt_at <= ?)))
                 AND NOT EXISTS (SELECT 1 FROM playlist_exclusions x
                                 WHERE x.playlist_id = pt.playlist_id AND x.spotify_id = pt.spotify_id)
               GROUP BY t.spotify_id
               ORDER BY p_added, pos""",
            (max_attempts, now_iso),
        )

    def orphan_tracks(self) -> list[sqlite3.Row]:
        return self.query(
            f"""SELECT * FROM tracks t WHERE t.status != 'removed' AND NOT {ACTIVE_MEMBER}"""
        )

    def member_tracks_with_status(self, status: str) -> list[sqlite3.Row]:
        return self.query(
            f"""SELECT * FROM tracks t WHERE t.status=? AND {ACTIVE_MEMBER}""",
            (status,),
        )

    def file_paths_except(self, spotify_id: str) -> set[str]:
        rows = self.query(
            "SELECT file_path FROM tracks WHERE file_path IS NOT NULL AND spotify_id != ?",
            (spotify_id,),
        )
        return {r["file_path"] for r in rows}

    def playlist_entries(self, playlist_id: str) -> list[sqlite3.Row]:
        return self.query(
            """SELECT pt.position, t.*,
                   EXISTS (SELECT 1 FROM playlist_exclusions x WHERE x.playlist_id = pt.playlist_id
                           AND x.spotify_id = pt.spotify_id) AS excluded,
                   EXISTS (SELECT 1 FROM playlist_extras e WHERE e.playlist_id = pt.playlist_id
                           AND e.spotify_id = pt.spotify_id) AS extra
               FROM playlist_tracks pt
               JOIN tracks t ON t.spotify_id = pt.spotify_id
               WHERE pt.playlist_id=? ORDER BY pt.position""",
            (playlist_id,),
        )

    def reset_in_flight(self) -> int:
        """After a crash, anything mid-search/download goes back to pending."""
        with self.tx() as c:
            cur = c.execute(
                "UPDATE tracks SET status='pending', updated_at=? "
                "WHERE status IN ('searching', 'downloading')",
                (utcnow(),),
            )
            return cur.rowcount

    def status_counts(self) -> dict[str, int]:
        rows = self.query("SELECT status, COUNT(*) AS n FROM tracks GROUP BY status")
        return {r["status"]: r["n"] for r in rows}

    def member_tracks_with_statuses(self, statuses: tuple[str, ...]) -> list[sqlite3.Row]:
        marks = ",".join("?" for _ in statuses)
        return self.query(
            f"""SELECT * FROM tracks t WHERE t.status IN ({marks}) AND {ACTIVE_MEMBER}""",
            statuses,
        )

    def managed_paths(self) -> set[str]:
        rows = self.query(
            "SELECT file_path FROM tracks WHERE file_path IS NOT NULL AND managed=1")
        return {r["file_path"] for r in rows}

    # -- review queue (owned tracks) -------------------------------------------

    def review_queue(self) -> list[sqlite3.Row]:
        return self.query(
            """SELECT t.*, lf.album AS lib_album, lf.fmt AS lib_fmt, lf.duration_ms AS lib_duration_ms
               FROM tracks t LEFT JOIN library_files lf ON lf.path = t.file_path
               WHERE t.status='owned' AND t.owned_review=1
               ORDER BY t.updated_at DESC""")

    def playlists_with_track(self, spotify_id: str) -> list[str]:
        return [r["playlist_id"] for r in self.query(
            "SELECT DISTINCT playlist_id FROM playlist_tracks WHERE spotify_id=?", (spotify_id,))]

    def tracks_needing_artwork(self, limit: int) -> list[sqlite3.Row]:
        """Managed files whose cover is known but not embedded yet."""
        return self.query(
            """SELECT * FROM tracks WHERE status='done' AND managed=1 AND art_embedded=0
               AND file_path IS NOT NULL
               AND ((cover_url IS NOT NULL AND cover_url != '') OR mb_cover_url IS NOT NULL)
               ORDER BY updated_at LIMIT ?""", (limit,))

    # -- Phase 2: attention list, held files, upgrades -------------------------

    def attention(self, max_attempts: int) -> dict[str, list[sqlite3.Row]]:
        """Tracks that need a decision, grouped for the Review page."""
        member = ACTIVE_MEMBER
        q = lambda where, extra="": self.query(  # noqa: E731
            f"""SELECT t.*, {extra or "NULL AS held_reason"} FROM tracks t
                {"LEFT JOIN held_files h ON h.spotify_id=t.spotify_id" if extra else ""}
                WHERE {member} AND {where} ORDER BY t.updated_at DESC""")
        return {
            "held": q("t.status='held'", "h.reason AS held_reason, h.username AS held_user, "
                      "h.filename AS held_filename, h.quality AS held_quality, h.length_s AS held_length_s"),
            "failed": self.query(
                f"""SELECT t.*, (t.attempts >= ?) AS gave_up FROM tracks t
                    WHERE {member} AND t.status='failed' ORDER BY gave_up DESC, t.updated_at DESC""",
                (max_attempts,)),
            "fallback": q("t.status='done' AND t.quality_tier='fallback'"),
            "skipped": q("t.status='skipped'"),
        }

    def attention_counts(self) -> dict[str, int]:
        """How many songs each Review group holds (for the badge), without loading them."""
        r = self.query(
            f"""SELECT SUM(t.status='held') AS held, SUM(t.status='failed') AS failed,
                       SUM(t.status='done' AND t.quality_tier='fallback') AS fallback,
                       SUM(t.status='skipped') AS skipped
                FROM tracks t WHERE {ACTIVE_MEMBER}""")[0]
        owned = self.query("SELECT COUNT(*) AS n FROM tracks WHERE status='owned' AND owned_review=1")[0]["n"]
        suspect = self.query(f"SELECT COUNT(*) AS n FROM tracks t WHERE t.suspect IS NOT NULL AND t.status='done' "
                             f"AND {ACTIVE_MEMBER}")[0]["n"]
        return {**{k: int(r[k] or 0) for k in ("held", "failed", "fallback", "skipped")}, "owned": int(owned),
                "suspect": int(suspect)}

    # -- plugins (schema 10) -------------------------------------------------------------

    def plugin_state(self, plugin_id: str) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM plugin_state WHERE id=?", (plugin_id,))
        return rows[0] if rows else None

    def plugin_states(self) -> dict[str, sqlite3.Row]:
        return {r["id"]: r for r in self.query("SELECT * FROM plugin_state")}

    def set_plugin_state(self, plugin_id: str, **fields: Any) -> None:
        bad = set(fields) - set(PLUGIN_STATE_FIELDS)
        if bad:
            raise ValueError(f"unknown plugin_state fields: {sorted(bad)}")
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO plugin_state (id, updated_at) VALUES (?, ?)", (plugin_id, utcnow()))
            if fields:
                cols = ", ".join(f"{k}=?" for k in fields)
                c.execute(f"UPDATE plugin_state SET {cols}, updated_at=? WHERE id=?",
                          (*fields.values(), utcnow(), plugin_id))

    def plugin_get(self, plugin_id: str, key: str) -> str | None:
        rows = self.query("SELECT value FROM plugin_data WHERE plugin_id=? AND key=?", (plugin_id, key))
        return rows[0]["value"] if rows else None

    def plugin_put(self, plugin_id: str, key: str, value: str) -> None:
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO plugin_data (plugin_id, key, value, updated_at) VALUES (?, ?, ?, ?)",
                      (plugin_id, key, value, utcnow()))

    def plugin_delete(self, plugin_id: str, key: str) -> bool:
        with self.tx() as c:
            return c.execute("DELETE FROM plugin_data WHERE plugin_id=? AND key=?", (plugin_id, key)).rowcount > 0

    def plugin_items(self, plugin_id: str, prefix: str = "") -> list[tuple[str, str]]:
        like = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        return [(r["key"], r["value"]) for r in self.query(
            "SELECT key, value FROM plugin_data WHERE plugin_id=? AND key LIKE ? ESCAPE '\\' ORDER BY key",
            (plugin_id, like))]

    def add_plugin_log(self, plugin_id: str, level: str, message: str) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO plugin_log (plugin_id, at, level, message) VALUES (?, ?, ?, ?)",
                      (plugin_id, utcnow(), level, message))

    def plugin_log(self, plugin_id: str, limit: int = 200) -> list[sqlite3.Row]:
        return self.query("SELECT at, level, message FROM plugin_log WHERE plugin_id=? ORDER BY id DESC LIMIT ?",
                          (plugin_id, limit))

    def clear_plugin_log(self, plugin_id: str) -> int:
        with self.tx() as c:
            return c.execute("DELETE FROM plugin_log WHERE plugin_id=?", (plugin_id,)).rowcount

    def prune_plugin_log(self, keep: int) -> None:
        with self.tx() as c:
            c.execute("""DELETE FROM plugin_log WHERE id IN (
                           SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY plugin_id ORDER BY id DESC) AS n
                                           FROM plugin_log) WHERE n > ?)""", (keep,))

    # -- playlist changelog and Never forget (schema 11) -------------------------------------

    def add_playlist_change(self, playlist_id: str, run_id: int | None, added: list[str], removed: list[str],
                            *, first: bool = False) -> None:
        with self.tx() as c:
            c.execute("""INSERT INTO playlist_changes (playlist_id, at, run_id, added, removed, first)
                         VALUES (?, ?, ?, ?, ?, ?)""",
                      (playlist_id, utcnow(), run_id, json.dumps(added), json.dumps(removed), int(first)))

    def playlist_changes(self, playlist_id: str, limit: int = 50) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM playlist_changes WHERE playlist_id=? ORDER BY id DESC LIMIT ?",
                          (playlist_id, limit))

    def ever_in(self, playlist_id: str) -> list[str]:
        """Every song the changelog has seen in this playlist, oldest first."""
        seen: dict[str, None] = {}
        for r in self.query("SELECT added, removed FROM playlist_changes WHERE playlist_id=? ORDER BY id",
                            (playlist_id,)):
            for sid in json.loads(r["added"]) + json.loads(r["removed"]):
                seen.setdefault(sid, None)
        return list(seen)

    def never_forget_of(self, playlist_id: str) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM playlists WHERE kind='never_forget' AND parent_id=?", (playlist_id,))
        return rows[0] if rows else None

    # -- Release Radar (schema 11) ----------------------------------------------------------

    def add_release(self, r: dict[str, Any]) -> bool:
        """True when it is new (a known release keeps its state)."""
        now = utcnow()
        with self.tx() as c:
            return c.execute(
                """INSERT OR IGNORE INTO releases (id, artist, artist_ref, title, record_type, release_date,
                       cover_url, link, reason, state, found_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)""",
                (r["id"], r["artist"], r.get("artist_ref"), r["title"], r.get("record_type"), r.get("release_date"),
                 r.get("cover_url"), r.get("link"), r.get("reason"), now, now)).rowcount > 0

    def releases(self, states: tuple[str, ...] = ("new",), limit: int = 200) -> list[sqlite3.Row]:
        marks = ",".join("?" * len(states))
        return self.query(f"""SELECT * FROM releases WHERE state IN ({marks})
                              ORDER BY release_date DESC, artist LIMIT ?""", (*states, limit))

    def release(self, release_id: str) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM releases WHERE id=?", (release_id,))
        return rows[0] if rows else None

    def set_release_state(self, release_id: str, state: str, playlist_id: str | None = None) -> bool:
        with self.tx() as c:
            return c.execute("""UPDATE releases SET state=?, playlist_id=COALESCE(?, playlist_id), updated_at=?
                                WHERE id=?""", (state, playlist_id, utcnow(), release_id)).rowcount > 0

    def prune_releases(self, before: str) -> int:
        with self.tx() as c:
            return c.execute("DELETE FROM releases WHERE state != 'fetched' AND release_date < ?", (before,)).rowcount

    def songs_with_files(self, *, limit: int = 500, offset: int = 0) -> list[sqlite3.Row]:
        return self.query("""SELECT * FROM tracks WHERE file_path IS NOT NULL AND status IN ('done', 'owned')
                             ORDER BY updated_at DESC, spotify_id LIMIT ? OFFSET ?""", (limit, offset))

    def held_file(self, spotify_id: str) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM held_files WHERE spotify_id=?", (spotify_id,))
        return rows[0] if rows else None

    def set_held_file(self, spotify_id: str, **f: Any) -> None:
        with self.tx() as c:
            c.execute(
                """INSERT OR REPLACE INTO held_files (spotify_id, path, username, filename, reason,
                       quality, length_s, held_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (spotify_id, f["path"], f.get("username"), f.get("filename"), f["reason"],
                 f.get("quality"), f.get("length_s"), utcnow()))

    def delete_held_file(self, spotify_id: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM held_files WHERE spotify_id=?", (spotify_id,))

    def reject_file(self, spotify_id: str, username: str, filename: str) -> None:
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO rejected_files VALUES (?, ?, ?, ?)",
                      (spotify_id, username, filename, utcnow()))

    def rejected_files(self, spotify_id: str) -> set[tuple[str, str]]:
        return {(r["username"], r["filename"]) for r in self.query(
            "SELECT username, filename FROM rejected_files WHERE spotify_id=?", (spotify_id,))}

    def upgrade_candidates(self, now_iso: str, limit: int) -> list[sqlite3.Row]:
        return self.query(
            f"""SELECT t.* FROM tracks t WHERE t.status='done' AND t.quality_tier='fallback'
               AND t.managed=1 AND (t.upgrade_at IS NULL OR t.upgrade_at <= ?)
               AND {ACTIVE_MEMBER}
               ORDER BY t.upgrade_at LIMIT ?""", (now_iso, limit))

    def first_playlist(self, spotify_id: str) -> sqlite3.Row | None:
        rows = self.query(
            """SELECT p.* FROM playlist_tracks pt JOIN playlists p ON p.id=pt.playlist_id
               WHERE pt.spotify_id=? ORDER BY CASE WHEN p.kind IN ('spotify', 'deezer') THEN 0 ELSE 1 END,
               p.added_at, pt.position LIMIT 1""", (spotify_id,))
        return rows[0] if rows else None

    def reset_metadata(self) -> int:
        """Ask MusicBrainz / Spotify again for every track (e.g. after
        switching the metadata source)."""
        with self.tx() as c:
            return c.execute("UPDATE tracks SET mb_checked=NULL, enriched=0, meta_source=NULL "
                             "WHERE status != 'removed'").rowcount

    def first_playlist_name(self, spotify_id: str) -> str | None:
        rows = self.query(
            """SELECT p.name FROM playlist_tracks pt JOIN playlists p ON p.id=pt.playlist_id
               WHERE pt.spotify_id=? ORDER BY p.added_at, pt.position LIMIT 1""", (spotify_id,))
        return rows[0]["name"] if rows and rows[0]["name"] else None

    # -- Soulseek peer reputation --------------------------------------------------------

    def record_peer(self, username: str, outcome: str) -> None:
        if outcome not in PEER_OUTCOMES or not username:
            return
        now = datetime.now(UTC)
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO peer_stats (username) VALUES (?)", (username,))
            if outcome == "ok":
                c.execute("UPDATE peer_stats SET ok=ok+1, streak=0, last_at=?, cooldown_until=NULL WHERE username=?",
                          (now.isoformat(timespec="seconds"), username))
                return
            c.execute(f"UPDATE peer_stats SET {outcome}={outcome}+1, streak=streak+1, last_at=? WHERE username=?",
                      (now.isoformat(timespec="seconds"), username))
            streak = c.execute("SELECT streak FROM peer_stats WHERE username=?", (username,)).fetchone()[0]
            if streak >= PEER_COOLDOWN_AFTER:
                until = (now + timedelta(hours=PEER_COOLDOWN_HOURS)).isoformat(timespec="seconds")
                c.execute("UPDATE peer_stats SET cooldown_until=?, streak=0 WHERE username=?", (until, username))

    def peer_map(self) -> dict[str, dict[str, Any]]:
        return {r["username"]: dict(r) for r in self.query("SELECT * FROM peer_stats")}

    def worst_peers(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.query(
            """SELECT *, (transfer + corrupt + mismatch + fake) AS bad FROM peer_stats
               WHERE transfer + corrupt + mismatch + fake > 0
               ORDER BY (cooldown_until IS NOT NULL AND cooldown_until > ?) DESC,
                        bad * 1.0 / (ok + bad + 3) DESC, bad DESC LIMIT ?""",
            (datetime.now(UTC).isoformat(timespec="seconds"), limit))

    def reset_peers(self) -> int:
        with self.tx() as c:
            return c.execute("DELETE FROM peer_stats").rowcount

    # -- settings profiles and app state ------------------------------------------------

    def profiles(self) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM settings_profiles ORDER BY name COLLATE NOCASE")

    def profile(self, name: str) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM settings_profiles WHERE name=?", (name,))
        return rows[0] if rows else None

    def save_profile(self, name: str, values: dict[str, Any]) -> None:
        now = utcnow()
        with self.tx() as c:
            c.execute(
                """INSERT INTO settings_profiles (name, values_json, created_at, updated_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(name) DO UPDATE SET values_json=excluded.values_json,
                       updated_at=excluded.updated_at""",
                (name, json.dumps(values, sort_keys=True), now, now))

    def delete_profile(self, name: str) -> bool:
        with self.tx() as c:
            return c.execute("DELETE FROM settings_profiles WHERE name=?", (name,)).rowcount > 0

    def meta(self, key: str) -> str | None:
        rows = self.query("SELECT value FROM app_meta WHERE key=?", (key,))
        return rows[0]["value"] if rows else None

    def set_meta(self, key: str, value: str | None) -> None:
        with self.tx() as c:
            if value is None:
                c.execute("DELETE FROM app_meta WHERE key=?", (key,))
            else:
                c.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)", (key, value))

    # -- credential checks --------------------------------------------------------

    def set_credential_check(self, service: str, ok: bool, message: str) -> None:
        now = utcnow()
        with self.tx() as c:
            c.execute(
                """INSERT INTO credential_checks (service, ok, message, checked_at, last_ok_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(service) DO UPDATE SET ok=excluded.ok, message=excluded.message,
                       checked_at=excluded.checked_at,
                       last_ok_at=COALESCE(excluded.last_ok_at, credential_checks.last_ok_at)""",
                (service, 1 if ok else 0, message[:300], now, now if ok else None))

    def credential_checks(self) -> dict[str, dict[str, Any]]:
        return {r["service"]: {"ok": bool(r["ok"]), "message": r["message"], "checked_at": r["checked_at"],
                               "last_ok_at": r["last_ok_at"]}
                for r in self.query("SELECT * FROM credential_checks")}

    def delete_credential_check(self, service: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM credential_checks WHERE service=?", (service,))

    # -- MusicBrainz -----------------------------------------------------------

    def tracks_needing_musicbrainz(self, limit: int) -> list[sqlite3.Row]:
        """Tracks MusicBrainz hasn't been asked about; tracks still to be
        downloaded first, so they get the right tags at install."""
        return self.query(
            """SELECT t.* FROM tracks t WHERE t.mb_checked IS NULL AND t.status != 'removed'
               AND EXISTS (SELECT 1 FROM playlist_tracks pt WHERE pt.spotify_id=t.spotify_id)
               ORDER BY CASE WHEN t.status IN ('pending','failed','held') THEN 0 ELSE 1 END,
                        t.created_at LIMIT ?""", (limit,))

    def tracks_needing_deezer(self, limit: int) -> list[sqlite3.Row]:
        """Songs MusicBrainz was asked about but didn't know, not yet asked
        on Deezer (your own songs keep the tags you gave them)."""
        return self.query(
            """SELECT t.* FROM tracks t WHERE t.mb_checked IS NOT NULL AND t.mb_recording_id IS NULL
               AND t.dz_checked IS NULL AND t.status != 'removed' AND t.spotify_id NOT LIKE 'up:%'
               AND (t.meta_source IS NULL OR t.meta_source = 'spotify')
               AND EXISTS (SELECT 1 FROM playlist_tracks pt WHERE pt.spotify_id=t.spotify_id)
               ORDER BY CASE WHEN t.status IN ('pending','failed','held') THEN 0 ELSE 1 END,
                        t.created_at LIMIT ?""", (limit,))

    def artist_mbid(self, name_key: str) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM artist_mbids WHERE name_key=?", (name_key,))
        return rows[0] if rows else None

    def set_artist_mbid(self, name_key: str, mbid: str | None, name: str | None) -> None:
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO artist_mbids VALUES (?, ?, ?, ?)",
                      (name_key, mbid, name, utcnow()))

    # -- playlists (kinds, pause) ----------------------------------------------

    def set_playlist_paused(self, playlist_id: str, paused: bool) -> bool:
        with self.tx() as c:
            return c.execute("UPDATE playlists SET paused=? WHERE id=?",
                             (1 if paused else 0, playlist_id)).rowcount > 0

    def add_local_playlist(self, playlist_id: str, name: str, kind: str, parent_id: str | None = None) -> None:
        with self.tx() as c:
            c.execute("""INSERT OR IGNORE INTO playlists (id, url, name, added_at, kind, last_status, parent_id, fast)
                         VALUES (?, '', ?, ?, ?, 'ok', ?, ?)""",
                      (playlist_id, name, utcnow(), kind, parent_id, 1 if kind in FAST_KINDS else 0))

    def set_playlist_fast(self, playlist_id: str, fast: bool) -> bool:
        with self.tx() as c:
            return c.execute("UPDATE playlists SET fast=? WHERE id=?",
                             (1 if fast else 0, playlist_id)).rowcount > 0

    def wants_fast(self, spotify_id: str) -> bool:
        """Download this song the fast way: only when *every* playlist it is in
        (and not left out of) has Fast on. A song also in a normal playlist
        is downloaded at full quality."""
        rows = self.query(
            """SELECT MIN(p.fast) AS fast, COUNT(*) AS n FROM playlist_tracks pt
               JOIN playlists p ON p.id = pt.playlist_id
               LEFT JOIN playlist_exclusions x ON x.playlist_id = pt.playlist_id AND x.spotify_id = pt.spotify_id
               WHERE pt.spotify_id=? AND x.spotify_id IS NULL""", (spotify_id,))
        return bool(rows and rows[0]["n"] and rows[0]["fast"])

    def set_playlist_rotation(self, playlist_id: str, rotation: str | None) -> bool:
        with self.tx() as c:
            return c.execute("UPDATE playlists SET rotation=? WHERE id=? AND kind='spotify'",
                             (rotation, playlist_id)).rowcount > 0

    def set_discover_use(self, playlist_id: str, use: bool) -> bool:
        with self.tx() as c:
            return c.execute("UPDATE playlists SET discover_use=? WHERE id=? AND kind IN ('spotify', 'deezer')",
                             (1 if use else 0, playlist_id)).rowcount > 0

    def set_week_of(self, playlist_id: str, monday: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE playlists SET week_of=? WHERE id=?", (monday, playlist_id))

    def weekly_copies(self, parent_id: str) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM playlists WHERE kind='weekly' AND parent_id=? ORDER BY week_of DESC, id DESC",
                          (parent_id,))

    def set_membership(self, playlist_id: str, tracks: list[Any]) -> None:
        """Replace a local playlist's tracks (Discovery batches)."""
        self.apply_scrape(playlist_id, tracks, keep_missing=False)
        with self.tx() as c:
            c.execute("UPDATE playlists SET track_count=?, last_sync_at=? WHERE id=?",
                      (len(tracks), utcnow(), playlist_id))

    # -- discovery -------------------------------------------------------------

    def upsert_candidates(self, rows: list[dict[str, Any]]) -> None:
        now = utcnow()
        with self.tx() as c:
            for r in rows:
                c.execute(
                    """INSERT INTO discovery_candidates (id, artist, artist_mbid, title, album,
                           release_mbid, duration_ms, cover_url, preview_ref, source, score, reason,
                           state, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)
                       ON CONFLICT(id) DO UPDATE SET score=excluded.score, reason=excluded.reason,
                           updated_at=excluded.updated_at
                       WHERE discovery_candidates.state IN ('new', 'picked')""",
                    (r["id"], r["artist"], r.get("artist_mbid"), r["title"], r.get("album"),
                     r.get("release_mbid"), r.get("duration_ms"), r.get("cover_url"),
                     r.get("preview_ref"), r.get("source"), r["score"], r.get("reason"), now, now))

    def candidates(self, states: tuple[str, ...] = ("new", "picked"), limit: int = 500) -> list[sqlite3.Row]:
        marks = ",".join("?" * len(states))
        return self.query(
            f"""SELECT * FROM discovery_candidates WHERE state IN ({marks})
                ORDER BY CASE state WHEN 'picked' THEN 0 ELSE 1 END, score DESC LIMIT ?""",
            (*states, limit))

    def candidate(self, cid: str) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM discovery_candidates WHERE id=?", (cid,))
        return rows[0] if rows else None

    def set_candidate_state(self, cid: str, state: str, batch_id: str | None = None) -> bool:
        with self.tx() as c:
            return c.execute(
                "UPDATE discovery_candidates SET state=?, batch_id=COALESCE(?, batch_id), updated_at=? WHERE id=?",
                (state, batch_id, utcnow(), cid)).rowcount > 0

    def clear_new_candidates(self) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM discovery_candidates WHERE state='new'")

    def known_candidate_ids(self) -> set[str]:
        return {r["id"] for r in self.query(
            "SELECT id FROM discovery_candidates WHERE state IN ('dismissed', 'delivered')")}

    def block_artist(self, key: str, name: str) -> None:
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO discovery_blocked_artists VALUES (?, ?, ?)",
                      (key, name, utcnow()))
            c.execute("UPDATE discovery_candidates SET state='dismissed', updated_at=? "
                      "WHERE state IN ('new','picked') AND lower(artist)=lower(?)", (utcnow(), name))

    def unblock_artist(self, key: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM discovery_blocked_artists WHERE artist_key=?", (key,))

    def blocked_artists(self) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM discovery_blocked_artists ORDER BY name")

    def discovery_playlists(self) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM playlists WHERE kind='discovery' ORDER BY added_at DESC")

    def accept_all_owned(self) -> int:
        with self.tx() as c:
            return c.execute(
                "UPDATE tracks SET owned_review=0, updated_at=? WHERE status='owned' AND owned_review=1",
                (utcnow(),)).rowcount

    # -- library index ----------------------------------------------------------

    def library_snapshot(self) -> dict[str, tuple[int, int]]:
        """path -> (size, mtime_ns) for incremental scans."""
        return {r["path"]: (r["size"], r["mtime_ns"])
                for r in self.query("SELECT path, size, mtime_ns FROM library_files")}

    def upsert_library_files(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        now = utcnow()
        with self.tx() as c:
            c.executemany(
                """INSERT INTO library_files (path, size, mtime_ns, fmt, artists_json, title, album,
                       duration_ms, spotify_id, tag_source, scanned_at)
                   VALUES (:path, :size, :mtime_ns, :fmt, :artists_json, :title, :album,
                       :duration_ms, :spotify_id, :tag_source, :scanned_at)
                   ON CONFLICT(path) DO UPDATE SET size=excluded.size, mtime_ns=excluded.mtime_ns,
                       fmt=excluded.fmt, artists_json=excluded.artists_json, title=excluded.title,
                       album=excluded.album, duration_ms=excluded.duration_ms,
                       spotify_id=excluded.spotify_id, tag_source=excluded.tag_source,
                       scanned_at=excluded.scanned_at""",
                [{**r, "scanned_at": now} for r in rows],
            )

    def delete_library_files(self, paths: list[str]) -> None:
        if not paths:
            return
        with self.tx() as c:
            c.executemany("DELETE FROM library_files WHERE path=?", [(p,) for p in paths])

    def library_files(self) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM library_files")

    def library_stats(self) -> dict[str, Any]:
        row = self.query(
            """SELECT COUNT(*) AS files, MAX(scanned_at) AS last_scan,
                      SUM(CASE WHEN tag_source='filename' THEN 1 ELSE 0 END) AS untagged
               FROM library_files""")[0]
        return dict(row)

    # -- runs and run events ----------------------------------------------------

    def start_run(self, trigger: str, playlist_id: str | None) -> int:
        with self.tx() as c:
            return int(c.execute(
                "INSERT INTO runs (trigger, playlist_id, started_at) VALUES (?, ?, ?)",
                (trigger, playlist_id, utcnow())).lastrowid)

    def finish_run(self, run_id: int, status: str, summary: dict[str, Any]) -> None:
        with self.tx() as c:
            c.execute("UPDATE runs SET finished_at=?, status=?, summary_json=? WHERE id=?",
                      (utcnow(), status, json.dumps(summary, ensure_ascii=False), run_id))

    def add_run_events(self, run_id: int, events: list[dict[str, Any]]) -> None:
        if not events:
            return
        bad = {e["outcome"] for e in events} - set(OUTCOMES)
        if bad:
            raise ValueError(f"bad outcome(s) {bad}")
        now = utcnow()
        with self.tx() as c:
            c.executemany(
                """INSERT INTO run_events (run_id, playlist_id, spotify_id, position, artist, title,
                       outcome, reason, at)
                   VALUES (:run_id, :playlist_id, :spotify_id, :position, :artist, :title,
                       :outcome, :reason, :at)""",
                [{"run_id": run_id, "position": None, "artist": None, "title": None,
                  "reason": None, "at": now, **e} for e in events],
            )

    def prune_runs(self, keep: int) -> int:
        with self.tx() as c:
            return c.execute(
                "DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY id DESC LIMIT ?)",
                (keep,)).rowcount

    def runs_for_playlist(self, playlist_id: str, limit: int = 50) -> list[sqlite3.Row]:
        return self.query(
            """SELECT r.*, (SELECT COUNT(*) FROM run_events e WHERE e.run_id=r.id
                             AND e.playlist_id=?) AS events
               FROM runs r
               WHERE r.playlist_id IS NULL OR r.playlist_id=?
               ORDER BY r.id DESC LIMIT ?""",
            (playlist_id, playlist_id, limit))

    def recent_runs(self, limit: int = 50) -> list[sqlite3.Row]:
        return self.query("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,))

    def run(self, run_id: int) -> sqlite3.Row | None:
        rows = self.query("SELECT * FROM runs WHERE id=?", (run_id,))
        return rows[0] if rows else None

    def run_events(self, run_id: int, playlist_id: str | None = None,
                   outcome: str | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM run_events WHERE run_id=?"
        params: list[Any] = [run_id]
        if playlist_id:
            sql += " AND playlist_id=?"
            params.append(playlist_id)
        if outcome:
            sql += " AND outcome=?"
            params.append(outcome)
        return self.query(sql + " ORDER BY playlist_id, position, id", tuple(params))

    def outcome_counts(self, run_id: int, playlist_id: str | None = None) -> dict[str, int]:
        sql = "SELECT outcome, COUNT(*) AS n FROM run_events WHERE run_id=?"
        params: list[Any] = [run_id]
        if playlist_id:
            sql += " AND playlist_id=?"
            params.append(playlist_id)
        return {r["outcome"]: r["n"] for r in self.query(sql + " GROUP BY outcome", tuple(params))}

    def activity(self, days: int = 30) -> dict[str, Any]:
        """Download/owned activity for the dashboard charts."""
        per_day = self.query(
            """SELECT substr(at, 1, 10) AS day, outcome, COUNT(DISTINCT spotify_id) AS n
               FROM run_events WHERE outcome IN ('downloaded', 'owned')
                 AND at >= date('now', ?)
               GROUP BY day, outcome""", (f"-{days} days",))
        heat = self.query(
            """SELECT CAST(strftime('%w', at) AS INTEGER) AS dow,
                      CAST(strftime('%H', at) AS INTEGER) AS hour, COUNT(*) AS n
               FROM run_events WHERE outcome='downloaded' AND at >= date('now', '-90 days')
               GROUP BY dow, hour""")
        return {"per_day": [dict(r) for r in per_day], "heatmap": [dict(r) for r in heat]}

    # -- settings and secrets (raw storage; typed access lives elsewhere) -------

    def settings_overrides(self) -> dict[str, Any]:
        return {r["key"]: json.loads(r["value_json"])
                for r in self.query("SELECT key, value_json FROM settings")}

    def set_setting(self, key: str, value: Any) -> None:
        with self.tx() as c:
            c.execute(
                """INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,
                       updated_at=excluded.updated_at""",
                (key, json.dumps(value), utcnow()))

    def delete_setting(self, key: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM settings WHERE key=?", (key,))

    def secret_ciphertext(self, name: str) -> str | None:
        rows = self.query("SELECT ciphertext FROM secrets WHERE name=?", (name,))
        return rows[0]["ciphertext"] if rows else None

    def secret_names(self) -> dict[str, str]:
        return {r["name"]: r["updated_at"] for r in self.query("SELECT name, updated_at FROM secrets")}

    def set_secret_ciphertext(self, name: str, ciphertext: str) -> None:
        with self.tx() as c:
            c.execute(
                """INSERT INTO secrets (name, ciphertext, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(name) DO UPDATE SET ciphertext=excluded.ciphertext,
                       updated_at=excluded.updated_at""",
                (name, ciphertext, utcnow()))

    def delete_secret(self, name: str) -> bool:
        with self.tx() as c:
            return c.execute("DELETE FROM secrets WHERE name=?", (name,)).rowcount > 0


    # -- vision 9: kept songs, suspects, sharing, app tokens, uploads ------------------------

    def mark_kept(self, spotify_id: str, via: str) -> bool:
        """True when the song was not kept before."""
        with self.tx() as c:
            return c.execute("UPDATE tracks SET kept_at=?, kept_via=?, updated_at=? "
                             "WHERE spotify_id=? AND kept_at IS NULL",
                             (utcnow(), via[:200], utcnow(), spotify_id)).rowcount > 0

    def is_kept(self, spotify_id: str) -> bool:
        return bool(self.query("SELECT 1 FROM tracks WHERE spotify_id=? AND kept_at IS NOT NULL", (spotify_id,)))

    def set_suspect(self, spotify_id: str, reason: str | None) -> None:
        with self.tx() as c:
            c.execute("UPDATE tracks SET suspect=?, suspect_at=? WHERE spotify_id=?",
                      (reason[:300] if reason else None, utcnow() if reason else None, spotify_id))

    def suspects(self) -> list[sqlite3.Row]:
        return self.query(f"""SELECT t.* FROM tracks t WHERE t.suspect IS NOT NULL AND t.status='done'
                              AND {ACTIVE_MEMBER} ORDER BY t.suspect_at DESC""")

    def set_playlist_share(self, playlist_id: str, share: bool) -> bool:
        with self.tx() as c:
            return c.execute("UPDATE playlists SET share=? WHERE id=?",
                             (1 if share else 0, playlist_id)).rowcount > 0

    def share_rows(self) -> list[sqlite3.Row]:
        """Every playable song with a file, with the share switches of the
        playlists it is in (not left out of): one row per song and playlist."""
        return self.query(
            """SELECT t.spotify_id, t.file_path, p.id AS playlist_id, p.kind, p.rotation, p.share
               FROM tracks t JOIN playlist_tracks pt ON pt.spotify_id = t.spotify_id
               JOIN playlists p ON p.id = pt.playlist_id
               LEFT JOIN playlist_exclusions x ON x.playlist_id = pt.playlist_id AND x.spotify_id = pt.spotify_id
               WHERE x.spotify_id IS NULL AND t.file_path IS NOT NULL AND t.status IN ('done', 'owned')""")

    def add_client_token(self, name: str) -> tuple[str, str]:
        """A new app token: (id, token). Only its hash is stored."""
        import hashlib
        import secrets as _secrets

        token = "pls_" + _secrets.token_urlsafe(32)
        tid = _secrets.token_hex(6)
        with self.tx() as c:
            c.execute("INSERT INTO client_tokens (id, name, token_hash, created_at) VALUES (?, ?, ?, ?)",
                      (tid, (name or "app").strip()[:60] or "app",
                       hashlib.sha256(token.encode()).hexdigest(), utcnow()))
        return tid, token

    def client_token_id(self, token: str) -> str | None:
        """The id of a valid app token (and note that it was used), else None."""
        import hashlib

        if not token or not token.startswith("pls_"):
            return None
        digest = hashlib.sha256(token.encode()).hexdigest()
        rows = self.query("SELECT id, last_used_at FROM client_tokens WHERE token_hash=?", (digest,))
        if not rows:
            return None
        now = utcnow()
        if (rows[0]["last_used_at"] or "")[:16] != now[:16]:  # at most one write a minute
            with self.tx() as c:
                c.execute("UPDATE client_tokens SET last_used_at=? WHERE id=?", (now, rows[0]["id"]))
        return str(rows[0]["id"])

    def client_tokens(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.query(
            "SELECT id, name, created_at, last_used_at FROM client_tokens ORDER BY created_at")]

    def revoke_client_token(self, token_id: str) -> bool:
        with self.tx() as c:
            return c.execute("DELETE FROM client_tokens WHERE id=?", (token_id,)).rowcount > 0

    def record_uploads(self, rows: list[dict[str, Any]]) -> int:
        """Upsert slskd's uploads; returns how many were new."""
        now = utcnow()
        new = 0
        with self.tx() as c:
            for r in rows:
                if c.execute("SELECT 1 FROM upload_log WHERE id=?", (r["id"],)).fetchone() is None:
                    new += 1
                c.execute(
                    """INSERT INTO upload_log (id, username, filename, size, bytes, state, music_rel,
                           started_at, ended_at, seen_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET bytes=MAX(COALESCE(upload_log.bytes, 0), excluded.bytes),
                           state=excluded.state, ended_at=COALESCE(excluded.ended_at, upload_log.ended_at),
                           music_rel=COALESCE(upload_log.music_rel, excluded.music_rel), seen_at=excluded.seen_at""",
                    (r["id"], r["username"], r["filename"], r.get("size"), r.get("bytes"), r.get("state"),
                     r.get("music_rel"), r.get("started_at"), r.get("ended_at"), now))
        return new

    def upload_totals(self) -> dict[str, Any]:
        done = "state LIKE 'Completed%Succeeded%'"
        row = self.query(f"""SELECT COUNT(*) AS files, COALESCE(SUM(bytes), 0) AS bytes,
                                    COUNT(DISTINCT username) AS people FROM upload_log WHERE {done}""")[0]
        top = self.query(f"""SELECT COALESCE(music_rel, filename) AS file, COUNT(*) AS n FROM upload_log
                             WHERE {done} GROUP BY 1 ORDER BY n DESC, MAX(seen_at) DESC LIMIT 5""")
        first = self.query("SELECT MIN(seen_at) AS since FROM upload_log")[0]["since"]
        return {"files": row["files"], "bytes": row["bytes"], "people": row["people"],
                "top": [dict(r) for r in top], "since": first}


def merge_extras(ids: list[str], extras: list[tuple[str, str | None]]) -> list[str]:
    """Put the user's own songs into a playlist order: after their anchor song
    when it is still there, otherwise at the end (pure)."""
    out = [x for x in ids if x not in {e[0] for e in extras}]
    for sid, after in extras:
        if after and after in out:
            out.insert(out.index(after) + 1, sid)
        else:
            out.append(sid)
    return out
