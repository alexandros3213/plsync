"""Wrapped: a year (or any period) of plsync, computed locally.

Everything comes from plsync's own database (its run history, as far as it is
kept, and the library index) plus play counts read from Navidrome. Nothing
leaves the server.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from plsync.sync.weekly import song_key

DISCOVERY_KINDS = ("discovery", "sister")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def compute(db: Any, *, days: int = 365, plays: dict[str, int] | None = None, hit_plays: int = 3,
            now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    since = (now - timedelta(days=days)).isoformat(timespec="seconds")
    events = db.query("""SELECT e.outcome, e.spotify_id, e.artist, e.title, e.at FROM run_events e
                         WHERE e.at >= ? AND e.outcome IN ('downloaded', 'upgraded', 'owned', 'fallback')""", (since,))
    downloaded = [e for e in events if e["outcome"] in ("downloaded", "fallback")]
    per_day = Counter(e["at"][:10] for e in downloaded)
    per_weekday = Counter(datetime.fromisoformat(e["at"]).weekday() for e in downloaded)
    busiest = per_day.most_common(5)

    # Discovery: songs delivered by Discover and sister mixes, and how many you played.
    disc = db.query(f"""SELECT DISTINCT t.spotify_id, t.artists_json, t.title, t.status FROM playlist_tracks pt
                        JOIN playlists p ON p.id = pt.playlist_id JOIN tracks t ON t.spotify_id = pt.spotify_id
                        WHERE p.kind IN ({",".join("?" * len(DISCOVERY_KINDS))}) AND p.added_at >= ?""",
                     (*DISCOVERY_KINDS, since))
    hit_rate, top_disc = None, []
    if plays is not None and disc:
        scored = []
        for r in disc:
            artists = json.loads(r["artists_json"] or "[]")
            n = plays.get(song_key(artists[0] if artists else "", r["title"]), 0)
            scored.append({"id": r["spotify_id"], "artist": ", ".join(artists), "title": r["title"], "plays": n})
        hits = [s for s in scored if s["plays"] >= hit_plays]
        hit_rate = round(len(hits) / len(scored), 3)
        top_disc = sorted((s for s in scored if s["plays"]), key=lambda s: -s["plays"])[:10]

    # Storage: by format (library index), by decade (release years) and by artist.
    by_format = {r["fmt"] or "other": {"files": int(r["n"]), "gb": round((r["bytes"] or 0) / 1e9, 2)}
                 for r in db.query("SELECT fmt, COUNT(*) AS n, SUM(size) AS bytes FROM library_files GROUP BY fmt")}
    decades = Counter()
    for r in db.query("SELECT year FROM tracks WHERE year IS NOT NULL AND status IN ('done', 'owned')"):
        decades[f"{int(r['year']) // 10 * 10}s"] += 1
    artists: Counter[str] = Counter()
    sizes: Counter[str] = Counter()
    for r in db.query("SELECT artists_json, size FROM library_files"):
        names = json.loads(r["artists_json"] or "[]")
        if names:
            artists[names[0]] += 1
            sizes[names[0]] += int(r["size"] or 0)
    return {
        "days": days, "since": since[:10],
        "downloaded": len(downloaded), "upgraded": sum(e["outcome"] == "upgraded" for e in events),
        "found_in_library": sum(e["outcome"] == "owned" for e in events),
        "busiest_days": [{"day": d, "songs": n} for d, n in busiest],
        "weekdays": [{"day": WEEKDAYS[i], "songs": per_weekday.get(i, 0)} for i in range(7)],
        "discovered": len(disc), "hit_plays": hit_plays, "hit_rate": hit_rate, "top_discoveries": top_disc,
        "plays_known": plays is not None,
        "formats": by_format, "decades": dict(sorted(decades.items())),
        "top_artists": [{"artist": a, "songs": n, "gb": round(sizes[a] / 1e9, 2)} for a, n in artists.most_common(10)],
    }
