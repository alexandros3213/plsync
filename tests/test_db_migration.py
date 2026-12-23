from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from plsync.sync.db import SCHEMA, SCHEMA_VERSION, StateDB


def make_v1_db(path: Path) -> None:
    """A database exactly as v1/v2 created it (no user_version, no new tables)."""
    c = sqlite3.connect(path)
    c.executescript(SCHEMA)
    c.execute("INSERT INTO playlists (id, url, added_at) VALUES ('p', 'u', '2026-01-01')")
    c.execute("""INSERT INTO tracks (spotify_id, artists_json, title, duration_ms, status, file_path,
                 created_at, updated_at) VALUES ('t1', '["A"]', 'T', 1000, 'done', 'A/x.flac', 'x', 'x')""")
    c.execute("INSERT INTO playlist_tracks VALUES ('p', 0, 't1')")
    c.commit()
    c.close()


def test_v1_database_upgrades_in_place(tmp_path: Path) -> None:
    db_path = tmp_path / "state.db"
    make_v1_db(db_path)
    db = StateDB(db_path)
    assert db.schema_version == SCHEMA_VERSION
    row = db.track_row("t1")
    assert row["status"] == "done" and row["managed"] == 1 and row["owned_review"] == 0
    assert db.membership("p") == ["t1"]
    run = db.start_run("manual", None)  # new tables exist
    db.add_run_events(run, [{"playlist_id": "p", "spotify_id": "t1", "outcome": "unchanged"}])
    assert db.outcome_counts(run) == {"unchanged": 1}
    db.close()
    StateDB(db_path).close()  # re-opening is a no-op


def test_bad_outcome_rejected(tmp_path: Path) -> None:
    db = StateDB(tmp_path / "s.db")
    run = db.start_run("manual", None)
    with pytest.raises(ValueError):
        db.add_run_events(run, [{"playlist_id": "p", "spotify_id": "t", "outcome": "exploded"}])


def test_run_retention(tmp_path: Path) -> None:
    db = StateDB(tmp_path / "s.db")
    ids = [db.start_run("scheduled", None) for _ in range(5)]
    for i in ids:
        db.add_run_events(i, [{"playlist_id": "p", "spotify_id": "t", "outcome": "unchanged"}])
    assert db.prune_runs(2) == 3
    assert [r["id"] for r in db.recent_runs()] == ids[-2:][::-1]
    assert db.query("SELECT COUNT(*) AS n FROM run_events")[0]["n"] == 2  # cascade


REAL_DB = os.environ.get("PLSYNC_REAL_DB")


@pytest.mark.skipif(not REAL_DB, reason="set PLSYNC_REAL_DB to a copy of a real state.db")
def test_real_v2_database_upgrades(tmp_path: Path) -> None:
    src = Path(REAL_DB)
    for suffix in ("", "-wal", "-shm"):
        if Path(f"{src}{suffix}").exists():
            shutil.copy(f"{src}{suffix}", tmp_path / f"state.db{suffix}")
    before = sqlite3.connect(tmp_path / "state.db")
    counts_before = dict(before.execute("SELECT status, COUNT(*) FROM tracks GROUP BY status").fetchall())
    n_members = before.execute("SELECT COUNT(*) FROM playlist_tracks").fetchone()[0]
    before.close()
    db = StateDB(tmp_path / "state.db")
    assert db.schema_version == SCHEMA_VERSION
    assert db.status_counts() == counts_before
    assert db.query("SELECT COUNT(*) AS n FROM playlist_tracks")[0]["n"] == n_members
    assert db.query("SELECT COUNT(*) AS n FROM tracks WHERE managed != 1")[0]["n"] == 0
