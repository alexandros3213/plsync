"""Nightly copies of plsync's database in ``data/worker/backups/``.

The copy is a consistent SQLite online backup taken by the running worker.
The encryption key for stored logins (``secrets/master.key``) is not in the
database; the UI reminds you to save it somewhere else until you confirm.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

NAME_RE = re.compile(r"^state-(\d{8})-(\d{6})\.db$")
KEY_CONFIRMED = "key_backup_confirmed_at"


def backup_dir(db_path: Path) -> Path:
    return Path(db_path).parent / "backups"


def make_backup(db: Any, folder: Path, keep: int, *, now: datetime | None = None) -> Path:
    """Write ``state-YYYYMMDD-HHMMSS.db`` and keep the newest ``keep`` (at least 1)."""
    folder.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
    final = folder / f"state-{stamp}.db"
    part = folder / f".state-{stamp}.db.part"
    try:
        db.backup_to(part)
        part.replace(final)
    finally:
        part.unlink(missing_ok=True)
    prune(folder, keep)
    return final


def list_backups(folder: Path) -> list[dict[str, Any]]:
    if not folder.is_dir():
        return []
    out = []
    for p in sorted(folder.iterdir(), reverse=True):
        m = NAME_RE.match(p.name)
        if not m or not p.is_file():
            continue
        made = datetime.strptime(m[1] + m[2], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        out.append({"name": p.name, "size": p.stat().st_size, "created": made.isoformat(timespec="seconds")})
    return out


def prune(folder: Path, keep: int) -> int:
    keep = max(1, keep)
    removed = 0
    for item in list_backups(folder)[keep:]:
        (folder / item["name"]).unlink(missing_ok=True)
        removed += 1
    return removed
