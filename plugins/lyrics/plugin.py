"""Lyrics for the songs plsync downloads: fetched from LRCLIB, timed to the
actual file, written as a .lrc file next to the song and into its tags.

Song states (shown in the panel):
  synced        timed lyrics, fitted to the file (or checked by you)
  needs_check   timed lyrics, but the fit wasn't sure: timed by length only
  plain         only untimed lyrics exist
  instrumental  LRCLIB says the song has no vocals
  not_found     LRCLIB doesn't know the song
  own_file      your own file: plsync never changes it
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from . import align, lrc
from .lrclib import Lookup

RATE = 11025


def register(api: Any) -> None:
    look = Lookup(api.http)

    def key(song_id: str) -> str:
        return f"song:{song_id}"

    def now() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")

    def fetch(song: dict[str, Any]) -> dict[str, Any] | None:
        hit = look.find(song["artist"], song["title"], song["album"], (song["duration_ms"] or 0) / 1000)
        if not hit:
            return None
        return {"id": hit.get("id"), "synced": hit.get("syncedLyrics") or "", "plain": hit.get("plainLyrics") or "",
                "instrumental": bool(hit.get("instrumental")), "duration": float(hit.get("duration") or 0),
                "artist": hit.get("artistName"), "title": hit.get("trackName"), "album": hit.get("albumName")}

    def write(song: dict[str, Any], rec: dict[str, Any], timed: list[tuple[float, str]] | None, plain: str) -> list[str]:
        if not song["managed"]:
            return []
        settings = api.settings
        written = []
        text = lrc.render(timed) if timed else None
        if settings["write_lrc"]:
            if text:
                api.write_sidecar(song, ".lrc", text)
                written.append("lrc")
            else:
                api.remove_sidecar(song, ".lrc")
        if settings["write_tag"] and (text or plain):
            api.write_lyrics(song, lrc=text, plain=plain or None,
                             synced=[(t, w) for t, w in timed if w] if timed else None)
            written.append("tag")
        return written

    def process(song: dict[str, Any], *, refetch: bool = False, manual: tuple[float, float] | None = None) -> dict[str, Any]:
        """Fetch (or reuse) the lyrics, fit them to the file and write them."""
        rec = api.get(key(song["id"])) or {}
        if refetch or "lrclib" not in rec:
            rec = {"lrclib": fetch(song), "fetched_at": now()}
        hit = rec["lrclib"]
        rec.update(updated_at=now(), confidence=None, shift=None, stretch=None, written=[])
        if hit is None:
            rec["status"] = "not_found"
        elif hit["instrumental"]:
            rec["status"] = "instrumental"
        elif not lrc.parse(hit["synced"]):
            rec["status"] = "plain" if hit["plain"] else "not_found"
            if hit["plain"]:
                rec["written"] = write(song, rec, None, hit["plain"])
        else:
            lines = lrc.parse(hit["synced"])
            samples = api.decode(song, RATE) if (manual is None and api.settings["align"]) else None
            file_len = len(samples) / RATE if samples is not None and len(samples) else (song["duration_ms"] or 0) / 1000
            ratio = file_len / hit["duration"] if hit["duration"] and file_len else 1.0
            ratio = ratio if 0.9 <= ratio <= 1.1 else 1.0  # a different edit: length says nothing
            rec["ratio"] = round(ratio, 5)
            if manual is not None:
                (shift, stretch), rec["status"], rec["checked"] = manual, "synced", True
            else:
                rec["checked"] = False
                fitted = align.fit(samples, RATE, [t for t, w in lines if w], ratio) if samples is not None else None
                if not api.settings["align"]:
                    shift, stretch, rec["status"] = 0.0, ratio, "synced"
                elif fitted is not None and fitted.confidence >= api.settings["min_confidence"]:
                    shift, stretch, rec["status"] = fitted.shift, fitted.stretch, "synced"
                else:
                    shift, stretch, rec["status"] = 0.0, ratio, "needs_check"
                if fitted is not None:
                    rec["confidence"] = fitted.confidence
            rec["shift"], rec["stretch"] = round(float(shift), 3), round(float(stretch), 5)
            rec["written"] = write(song, rec, lrc.retime(lines, rec["shift"], rec["stretch"]), hit["plain"])
        if not song["managed"] and rec["status"] in ("synced", "needs_check", "plain"):
            rec["status_lyrics"], rec["status"] = rec["status"], "own_file"
        api.put(key(song["id"]), rec)
        return rec

    @api.on("track_installed")
    def new_song(song: dict[str, Any], **_: Any) -> None:
        if api.settings["auto"]:
            rec = process(song)
            api.log(f"{song['artist']} – {song['title']}: {rec['status'].replace('_', ' ')}")

    def backfill(limit: int | None = None) -> int:
        limit = api.settings["backfill_per_hour"] if limit is None else limit
        if limit <= 0:
            return 0
        done = set(k.removeprefix("song:") for k in api.keys("song:"))
        todo = [s for s in api.songs(limit=5000) if s["managed"] and s["id"] not in done][:limit]
        for song in todo:
            process(song)
        if todo:
            api.log(f"looked up {len(todo)} song(s) already in the library")
        return len(todo)

    @api.every(60)
    def hourly() -> None:
        if api.settings["auto"]:
            backfill()

    # -- the panel ---------------------------------------------------------------------

    def song_or_404(song_id: str | None) -> dict[str, Any]:
        song = api.song(song_id or "")
        if song is None or not song["path"]:
            raise api.Error(404, "no such song with a file")
        return song

    @api.route("songs")
    def songs(query: dict[str, str], body: Any) -> dict[str, Any]:
        recs = dict(api.items("song:"))
        out, counts = [], {}
        for s in api.songs(limit=5000):
            rec = recs.get(key(s["id"]))
            status = rec["status"] if rec else "waiting" if s["managed"] else "own_file"
            counts[status] = counts.get(status, 0) + 1
            if query.get("status") and query["status"] != status:
                continue
            out.append({"id": s["id"], "artist": s["artist"], "title": s["title"], "status": status,
                        "confidence": rec.get("confidence") if rec else None, "managed": s["managed"],
                        "checked": bool(rec and rec.get("checked"))})
        order = {"needs_check": 0, "synced": 1, "plain": 2, "waiting": 3}
        out.sort(key=lambda r: (order.get(r["status"], 4), r["artist"].lower(), r["title"].lower()))
        # Which playlists each song is in, for the panel's groups (plsync 4.2+).
        pls = api.playlists() if hasattr(api, "playlists") else []
        member: dict[str, list[str]] = {}
        for p in pls:
            for sid in p["song_ids"]:
                member.setdefault(sid, []).append(p["id"])
        for r in out:
            r["playlists"] = member.get(r["id"], [])
        return {"songs": out[:3000], "counts": counts, "total": len(out),
                "playlists": [{"id": p["id"], "name": p["name"]} for p in pls]}

    @api.route("song")
    def one(query: dict[str, str], body: Any) -> dict[str, Any]:
        song = song_or_404(query.get("id"))
        rec = api.get(key(song["id"])) or {}
        hit = rec.get("lrclib") or {}
        return {"song": {k: song[k] for k in ("id", "artist", "title", "album", "duration_ms", "managed")},
                "status": rec.get("status", "waiting" if song["managed"] else "own_file"), "shift": rec.get("shift"), "stretch": rec.get("stretch"),
                "ratio": rec.get("ratio"), "confidence": rec.get("confidence"), "checked": rec.get("checked", False),
                "lines": lrc.parse(hit.get("synced") or ""), "plain": hit.get("plain") or "",
                "source": {"id": hit.get("id"), "artist": hit.get("artist"), "title": hit.get("title"),
                           "album": hit.get("album"), "duration": hit.get("duration")} if hit else None,
                "written": rec.get("written", [])}

    @api.route("save", methods=("POST",))
    def save(query: dict[str, str], body: Any) -> dict[str, Any]:
        body = body or {}
        song = song_or_404(body.get("id"))
        try:
            shift, stretch = float(body["shift"]), float(body["stretch"])
        except (KeyError, TypeError, ValueError):
            raise api.Error(422, "shift and stretch must be numbers") from None
        if not (-30 <= shift <= 30 and 0.8 <= stretch <= 1.2):
            raise api.Error(422, "shift must be within ±30 s and stretch within 0.8-1.2")
        rec = api.get(key(song["id"]))
        if not rec or not (rec.get("lrclib") or {}).get("synced"):
            raise api.Error(409, "this song has no timed lyrics to adjust")
        process(song, manual=(shift, stretch))
        return one({"id": song["id"]}, None)

    @api.route("fetch", methods=("POST",))
    def fetch_again(query: dict[str, str], body: Any) -> dict[str, Any]:
        song = song_or_404((body or {}).get("id"))
        process(song, refetch=True)
        return one({"id": song["id"]}, None)

    @api.route("backfill", methods=("POST",))
    def backfill_now(query: dict[str, str], body: Any) -> dict[str, Any]:
        api.run_later(backfill, 200)
        return {"queued": True}
