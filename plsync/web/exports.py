"""Run logs as downloadable files: txt, md, csv or json (pure functions)."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

FORMATS = {
    "txt": "text/plain; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "json": "application/json",
}
COLUMNS = ("run", "started_at", "trigger", "playlist", "position", "artist", "title", "outcome", "reason")


def _rows(runs: list[dict[str, Any]], names: dict[str, str]) -> list[dict[str, Any]]:
    out = []
    for run in runs:
        for e in run["events"]:
            out.append({"run": run["id"], "started_at": run["started_at"], "trigger": run["trigger"],
                        "playlist": names.get(e["playlist_id"], e["playlist_id"]),
                        "position": "" if e.get("position") is None else e["position"] + 1,
                        "artist": e.get("artist") or "", "title": e.get("title") or "",
                        "outcome": e["outcome"], "reason": e.get("reason") or ""})
    return out


def _counts(run: dict[str, Any]) -> str:
    counts: dict[str, int] = {}
    for e in run["events"]:
        counts[e["outcome"]] = counts.get(e["outcome"], 0) + 1
    return ", ".join(f"{n} {k}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1])) or "no songs"


def render(runs: list[dict[str, Any]], names: dict[str, str], fmt: str, title: str) -> str:
    """``runs``: dicts with id, started_at, finished_at, trigger, status and
    an ``events`` list; ``names`` maps playlist ids to names."""
    if fmt not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(FORMATS)}")
    rows = _rows(runs, names)
    if fmt == "json":
        return json.dumps({"title": title, "runs": runs, "playlists": names}, ensure_ascii=False, indent=2)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
        return buf.getvalue()
    if fmt == "md":
        lines = [f"# {title}", ""]
        for run in runs:
            lines += [f"## Run #{run['id']} · {run['trigger']} · {run['started_at']}", "",
                      f"Status: {run['status']}. {_counts(run)}.", "",
                      "| # | Playlist | Song | Outcome | Reason |", "|---|---|---|---|---|"]
            for r in (x for x in rows if x["run"] == run["id"]):
                song = f"{r['artist']} – {r['title']}".replace("|", "\\|")
                lines.append(f"| {r['position']} | {r['playlist'].replace('|', '/')} | {song} | {r['outcome']} | "
                             f"{r['reason'].replace('|', '/')} |")
            lines.append("")
        return "\n".join(lines)
    lines = [title, "=" * len(title), ""]
    for run in runs:  # txt
        lines += [f"Run #{run['id']} ({run['trigger']}) {run['started_at']} -> {run.get('finished_at') or '?'}"
                  f"  [{run['status']}]  {_counts(run)}"]
        for r in (x for x in rows if x["run"] == run["id"]):
            lines.append(f"  {r['outcome']:<10} {r['artist']} - {r['title']}  ({r['playlist']})"
                         + (f"\n             {r['reason']}" if r["reason"] else ""))
        lines.append("")
    return "\n".join(lines)


def render_log(lines: list[str], entries: list[dict[str, Any]], fmt: str, title: str) -> str:
    """The worker log: raw lines (txt), a code block (md), or parsed entries
    with time, level, logger and message (csv, json)."""
    if fmt not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(FORMATS)}")
    if fmt == "txt":
        return "\n".join(lines) + ("\n" if lines else "")
    if fmt == "md":
        body = "\n".join(lines).replace("```", "` ` `")
        return f"# {title}\n\n{len(entries)} entries.\n\n```text\n{body}\n```\n"
    if fmt == "json":
        return json.dumps({"title": title, "entries": entries}, ensure_ascii=False, indent=2)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=("time", "level", "logger", "message"))
    w.writeheader()
    w.writerows(entries)
    return buf.getvalue()
