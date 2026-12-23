"""Wrong songs (vision 9 item 5, future item 4).

* ``wrong_song(sid, "another_file")``: the file is the wrong version or the
  wrong song. It is deleted, never used again (peer + file, and the FLAC
  fingerprint), and the song is searched again.
* ``wrong_song(sid, "another_song", replacement=...)``: the playlist should
  have had another song. The old one is left out of the playlist ("Never
  include") and the new one (a Spotify/Deezer link or "Artist - Title") takes
  its place and is downloaded.
* The Navidrome playlist "plsync · wrong songs" (any Subsonic client): songs
  you add there get "another_file" on the next sync and leave the playlist.
* Suspects: after a download plsync compares the file with the song (length,
  how well the file name matches). Doubtful files wait under Review ->
  "Maybe wrong" until you say it's fine or search again.

Mixed into :class:`plsync.sync.manager.SyncManager`.
"""

from __future__ import annotations

import logging
from typing import Any

from rapidfuzz import fuzz

from plsync.resolve.scoring import clean_title, fold, spellings
from plsync.sync.errors import ManualError

log = logging.getLogger(__name__)

WRONG_ACTIONS = ("another_file", "another_song")
LENGTH_SLACK_S = 6.0      # a file this much longer/shorter than the song is suspect...
LENGTH_SLACK_FRACTION = 0.05  # ...and also more than this share of its length
NAME_MATCH_MIN = 70.0     # file name vs "artist title" (rapidfuzz token_set_ratio)


def suspect_reason(expected_s: float, actual_s: float, filename: str | None, artist: str, title: str) -> str | None:
    """Pure: why a downloaded file may be the wrong song, or None."""
    reasons = []
    if expected_s > 0 and actual_s > 0:
        diff = actual_s - expected_s
        if abs(diff) > max(LENGTH_SLACK_S, expected_s * LENGTH_SLACK_FRACTION):
            reasons.append(f"it is {abs(diff):.0f} s {'longer' if diff > 0 else 'shorter'} than the song "
                           "(another version?)")
    if filename:
        score = name_match(filename, artist, title)
        if score is not None and score < NAME_MATCH_MIN:
            reasons.append(f"the file name matches the song only {score:.0f}%")
    return "; ".join(reasons) or None


def name_match(filename: str, artist: str, title: str) -> float | None:
    """Best rapidfuzz token_set_ratio between the file's name (with and
    without its folder) and the song, over the Greek/Latin spellings and the
    title without "feat."/"Remastered" tags. None when the name says nothing
    (no letters, e.g. "03.flac")."""
    parts = filename.replace("\\", "/").split("/")
    base = parts[-1].rsplit(".", 1)[0]
    if not any(ch.isalpha() for ch in fold(base)):
        return None
    sides = [fold(base)]
    if len(parts) > 1:
        sides.append(fold(f"{parts[-2]} {base}"))
    titles = {*spellings(title), *spellings(clean_title(title))}
    wants = {f"{a} {t}" for a in spellings(artist) for t in titles} | titles
    return max(fuzz.token_set_ratio(w, s) for w in wants for s in sides)


class WrongMixin:
    """Needs the SyncManager's db, redownload, _track_or_error, _run_or_queue,
    _forget_file, search_now, deezer_factory, scraper and _log_manual."""

    def wrong_song(self: Any, spotify_id: str, action: str = "another_file", *, replacement: str | None = None,
                   playlist_id: str | None = None) -> dict[str, Any]:
        if action not in WRONG_ACTIONS:
            raise ManualError(f"action must be one of {', '.join(WRONG_ACTIONS)}")
        row = self._track_or_error(spotify_id)
        if action == "another_file":
            out = self.redownload(spotify_id)
            self.db.set_suspect(spotify_id, None)
            return out
        text = (replacement or "").strip()
        if not text:
            raise ManualError("Say which song it should be: paste a Spotify or Deezer link, or “Artist - Title”.")
        new = self._read_one_song(text)
        playlists = [playlist_id] if playlist_id else self.db.playlists_with_track(spotify_id)
        playlists = [p for p in playlists if spotify_id in self.db.membership(p)]
        if not playlists:
            raise ManualError("That song isn't in this playlist.")
        old_name = f"{row['title']}"

        def apply() -> str:
            self.db.upsert_local_track(new)
            for pid in playlists:
                self.db.add_extra(pid, new.spotify_id, spotify_id)
                if not self.db.is_excluded(pid, spotify_id):
                    self.db.set_excluded(pid, spotify_id, True)
                self._write_m3u(pid)
            self.db.set_suspect(spotify_id, None)
            self._log_manual(spotify_id, "replaced", f"wrong song: replaced by {new.artist_display} – {new.title}")
            return f"“{old_name}” replaced by {new.artist_display} – {new.title}"
        out = self._run_or_queue("Replace a song", apply)
        out["id"] = new.spotify_id
        if out.get("done"):
            out["search"] = self.search_now(new.spotify_id)["message"]
        return out

    def _read_one_song(self: Any, text: str) -> Any:
        from plsync.ingest.inbox import Inbox

        if self.deezer_factory is None:
            raise ManualError("Finding the new song needs Deezer")
        dz = self.deezer_factory()
        box = Inbox(dz, self.scraper if hasattr(self.scraper, "track") else None)
        try:
            res = box.read(text)
        finally:
            box.close()
            dz.close()
        if not res.tracks:
            why = "; ".join(str(p) for p in res.problems[:2]) if res.problems else "nothing matched"
            raise ManualError(f"Couldn't find that song ({why}).")
        return res.tracks[0]

    # -- suspects ---------------------------------------------------------------------------

    def _check_suspect(self: Any, sid: str, expected_ms: int, actual_s: float, filename: str | None,
                       artist: str, title: str) -> None:
        reason = suspect_reason(expected_ms / 1000.0, actual_s, filename, artist, title)
        self.db.set_suspect(sid, reason)
        if reason:
            log.info("maybe the wrong song: %s (%s)", sid, reason)

    def suspects_view(self: Any) -> list[dict[str, Any]]:
        import json

        out = []
        for r in self.db.suspects():
            artists = json.loads(r["artists_json"] or "[]")
            out.append({"id": r["spotify_id"], "artist": ", ".join(artists), "title": r["title"],
                        "file": r["file_path"], "quality": r["quality"], "reason": r["suspect"],
                        "since": r["suspect_at"], "peer": r["src_user"],
                        "playlists": self.db.playlists_with_track(r["spotify_id"])})
        return out

    def clear_suspect(self: Any, spotify_id: str) -> dict[str, Any]:
        self._track_or_error(spotify_id)
        self.db.set_suspect(spotify_id, None)
        return {"done": True, "message": "OK, the file stays"}

    # -- the "plsync · wrong songs" playlist in Navidrome -------------------------------------

    def _wrong_from_navidrome(self: Any, nd: Any, wrong: dict[str, Any]) -> None:
        from plsync.sync.keep import SongIndex

        songs = nd.playlist_songs(wrong["id"])
        rows = self.db.query("SELECT * FROM tracks WHERE status IN ('done', 'owned') AND file_path IS NOT NULL")
        index = SongIndex(rows)
        done_idx, names = [], []
        for i, song in enumerate(songs):
            hits = index.find(song)
            if len(hits) != 1:
                log.info("“%s – %s” in %r: %s", song.get("artist"), song.get("title"), wrong["name"],
                         "not one of plsync's songs" if not hits else "matches several songs; left there")
                continue
            sid = hits[0]
            try:
                note = self._forget_file(sid)
            except Exception as exc:  # noqa: BLE001 - one bad song must not stop the rest
                log.warning("could not search %s again: %s", sid, exc)
                continue
            self.db.set_suspect(sid, None)
            self._log_manual(sid, "deleted", f"in Navidrome's “{wrong['name']}”: {note}")
            done_idx.append(i)
            names.append(song.get("title") or sid)
        if done_idx:
            try:
                nd.remove_from_playlist(wrong["id"], done_idx)
            except Exception as exc:  # noqa: BLE001 - they'd just be handled again next time
                log.warning("could not take songs out of %r: %s", wrong["name"], exc)
            self._say(f"Searching again for {len(done_idx)} song(s) you put in “{wrong['name']}”: "
                      + ", ".join(names[:5]) + ("…" if len(names) > 5 else ""), step=False)
