"""Logging to stdout (``docker logs``) and, when a path is given, to a rotating
file the UI can export (``/data/logs/worker.log``, 4 x 2 MB at most)."""

from __future__ import annotations

import logging
import logging.handlers
import re
import sys
from collections import deque
from pathlib import Path
from typing import Any, TextIO

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
MAX_BYTES = 2 * 1024 * 1024
BACKUPS = 3
_LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3}) (\w+)\s+([^\s:]+): (.*)$")


def configure_logging(level: str = "INFO", stream: TextIO | None = None, log_file: Path | None = None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(stream or sys.stdout)]
    if log_file is not None:
        try:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.handlers.RotatingFileHandler(
                log_file, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8"))
        except OSError as exc:  # a read-only volume must not stop the worker
            print(f"plsync: cannot write the log file {log_file}: {exc}", file=sys.stderr)
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO), format=FORMAT,
                        handlers=handlers, force=True)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def tail(log_file: Path, lines: int = 2000) -> list[str]:
    """The last ``lines`` lines, reading into the rotated backups when the
    current file is shorter than that."""
    files = [log_file] + [log_file.with_name(f"{log_file.name}.{i}") for i in range(1, BACKUPS + 1)]
    out: deque[str] = deque(maxlen=lines)
    for f in reversed([f for f in files if f.is_file()]):  # oldest first
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                out.append(line.rstrip("\n"))
    return list(out)


def parse(lines: list[str]) -> list[dict[str, Any]]:
    """Log lines as entries (time, level, logger, message); lines that do not
    start a new entry (tracebacks) are added to the previous message."""
    entries: list[dict[str, Any]] = []
    for line in lines:
        m = _LINE.match(line)
        if m:
            entries.append({"time": m[1], "level": m[2], "logger": m[3], "message": m[4]})
        elif entries:
            entries[-1]["message"] += "\n" + line
        elif line.strip():
            entries.append({"time": "", "level": "", "logger": "", "message": line})
    return entries
