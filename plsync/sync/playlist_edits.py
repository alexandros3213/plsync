"""Changing playlists from an app: the ones Navidrome fills from a file.

Navidrome reads such a playlist from its file again at every scan, so what an
app changes there in Navidrome itself is soon undone. Here the change is made
where the songs come from:

* **plsync's own playlists**: a song you add is one of *your* songs there and
  stays when the playlist is read again (``playlist_extras``); a song you take
  out is left out for good (``playlist_exclusions``). Spotify is never changed.
* **other .m3u / .m3u8 files**: the file itself is edited, after a copy went to
  ``playlist-backups/`` (see ``library/playlist_edit.py``). plsync also corrects
  the lines of songs it moves or replaces later, in the files it edited.
* **smart playlists** (.nsp) fill themselves, so there is nothing to change.

Mixed into :class:`plsync.sync.manager.SyncManager`.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import Any

import mutagen

from plsync.library import playlist_edit
from plsync.library.index import guess_from_path, read_tags
from plsync.library.playlist_edit import PlaylistFileError, PlaylistText, find_audio, path_key
from plsync.models import Track
from plsync.resolve.slskd_client import CandidateFailed, audio_quality, inspect_audio
from plsync.sync import smart
from plsync.sync.errors import ManualError, NotFoundError
from plsync.sync.keep import KEPT_ID, WRONG_PLAYLIST, SongIndex, song_names
from plsync.sync.weekly import song_key

log = logging.getLogger(__name__)

VIA = "an app"
EDIT_WAIT_S = 10.0   # for another action to finish; the apps give up after 20 s
SCAN_DELAY_S = 1.0   # changes in quick succession share one scan request
# When an app should read the playlist again: after a scan, when Navidrome has
# to notice the file by itself, and while a sync holds the change back.
RELOAD_SCAN_S, RELOAD_ALONE_S, RELOAD_SYNC_S = 6, 10, 60

BY_RULES = "This playlist fills itself by rules."
BY_PLSYNC = "plsync fills this playlist itself."
ONLY_OUT = "This playlist fills itself. You can only take songs out."
NOT_FOUND = "plsync can't find this song in your music folder."


@dataclass(frozen=True)
class Target:
    """A playlist that Navidrome fills from a file, and what an app may do with it."""

    id: str
    kind: str          # plsync | file | smart
    rel: str           # its file, from the music folder
    name: str          # what Navidrome calls a new playlist from that file
    add: bool = True
    remove: bool = True
    note: str = ""     # why not


@dataclass(frozen=True)
class _Song:
    """A song as the app named it."""

    ref: dict[str, Any]  # SongRef's fields (web/client_api.py) and ``position``
    file: str | None     # its file in the music folder, when that is known
    sure: bool           # Navidrome said which file: another one with that name won't do

    @cached_property
    def _path(self) -> str:
        return path_key(self.file or "")

    @cached_property
    def _name(self) -> str:
        return song_key(self.ref["artist"], self.ref["title"])

    def is_file(self, line: _Line) -> bool:
        return line.key == self.ref["id"] or self._path in line.paths

    def is_named(self, line: _Line) -> bool:
        return not self.sure and (self._name in line.names or bool(line.mbid) and line.mbid == self.ref["mbid"])


@dataclass(frozen=True)
class _Line:
    """A song in the playlist."""

    key: Any               # plsync's song id, or the entry of the playlist file
    paths: frozenset[str]  # path_key()s
    names: frozenset[str]  # song_names()
    mbid: str | None
    shown: bool            # Navidrome shows it; ``position`` counts only these


def _line(key: Any, paths: Iterable[str], artists: list[str], title: str | None, mbid: str | None,
          shown: bool) -> _Line:
    return _Line(key, frozenset(map(path_key, paths)), frozenset(song_names(artists, title) if title else ()),
                 mbid, shown)


def _pick(lines: list[_Line], songs: list[_Song]) -> list[Any]:
    """Which lines to take out, at most one for each song: the one at its
    ``position`` when that is this song, otherwise the first one that is."""
    shown = [i for i, line in enumerate(lines) if line.shown]
    order = shown + [i for i, line in enumerate(lines) if not line.shown]
    out: dict[int, Any] = {}
    for song in songs:
        at = song.ref["position"]
        look = [*(shown[at:at + 1] if at is not None else ()), *order]
        for is_it in (song.is_file, song.is_named):
            hit = next((i for i in look if i not in out and is_it(lines[i])), None)
            if hit is not None:
                out[hit] = lines[hit].key
                break
    return list(out.values())


def _songs_(n: int) -> str:
    return "1 song" if n == 1 else f"{n} songs"


class PlaylistEditMixin:
    """Needs the SyncManager's db, settings, playlist_files, navidrome_files,
    trigger_scan, _run_or_queue, _keep, _write_m3u and _back_in_a_playlist."""

    @property
    def _playlist_backups(self: Any) -> Path:
        return self.cfg.db_path.parent / "playlist-backups"

    # -- which playlists, and what can be done ----------------------------------------------

    def _edit_targets(self: Any) -> list[Target]:
        out = []
        for p in self.db.playlists():
            if rel := p["m3u_relpath"]:
                steered = p["kind"] in self.STEERED_KINDS or bool(p["rotation"])
                out.append(Target(p["id"], "plsync", rel, PurePosixPath(rel).stem, add=not steered,
                                  note=ONLY_OUT if steered else ""))
        own = {t.rel for t in out}
        by_plsync = {smart.plain_filename(key) for key in smart.PLAIN_PLAYLISTS}
        for f in self.playlist_files.files():
            if f.rel in own or f.name == WRONG_PLAYLIST:
                continue
            path = PurePosixPath(f.rel)
            fills = BY_RULES if path.suffix.lower() == ".nsp" else BY_PLSYNC if path.name in by_plsync else ""
            note = fills or playlist_edit.why_not(self.music_dir, f.rel)
            out.append(Target(f"file:{f.rel}", "smart" if fills else "file", f.rel, f.name,
                              add=not note, remove=not note, note=note))
        return out

    def editable_playlists(self: Any) -> list[dict[str, Any]]:
        """For the apps: each playlist that comes from a file, and how its songs
        can be changed. Any other playlist is changed in Navidrome."""
        targets = self._edit_targets()
        by_file, made_there = self._navidrome_playlists_by_file(targets)
        out = []
        for t in targets:
            nd = by_file.get(path_key(t.rel))
            if t.kind != "smart" and (not nd["synced"] if nd else t.name.casefold() in made_there):
                continue  # Navidrome doesn't fill this one from the file
            out.append({"navidrome_id": nd["id"] if nd else None, "name": nd["name"] if nd else t.name,
                        "kind": t.kind, "id": t.id, "add": t.add, "remove": t.remove, "note": t.note})
        return out

    def _navidrome_playlists_by_file(self: Any, targets: list[Target]) -> tuple[dict[str, dict[str, Any]], set[str]]:
        """Navidrome's playlists by the file here that they come from, and the
        names of those made in Navidrome. Both are empty when it can't be asked."""
        lists = self.navidrome_files.playlists() if self.navidrome_files is not None else []
        ours = {path_key(t.rel) for t in targets}
        # Navidrome sees the music folder at another path: the one that fits most files.
        roots: Counter[str] = Counter()
        for p in lists:
            parts = p["path"].split("/")
            roots.update("/".join(parts[:i]) for i in range(len(parts)) if path_key("/".join(parts[i:])) in ours)
        by_file = {}
        for root, _ in roots.most_common(1):
            for p in lists:
                path = PurePosixPath(p["path"])
                if p["path"] and path.is_relative_to(root):
                    by_file[path_key(str(path.relative_to(root)))] = p
        return by_file, {p["name"].casefold() for p in lists if not p["path"]}

    # -- changing one -----------------------------------------------------------------------

    def edit_playlist(self: Any, playlist_id: str, action: str, refs: list[dict[str, Any]]) -> dict[str, Any]:
        """``add`` or ``remove`` songs. ``playlist_id`` is only looked up in the
        list above, never used as a path."""
        target = next((t for t in self._edit_targets() if playlist_id in (t.id, f"file:{t.rel}")), None)
        if target is None:
            raise NotFoundError("plsync doesn't know this playlist.")
        if not (target.add if action == "add" else target.remove):
            raise ManualError(target.note)
        songs = self._songs(refs)
        own = target.kind == "plsync"
        if action == "add":
            return (self._add_to_own if own else self._add_to_file)(target, songs)
        return (self._remove_from_own if own else self._remove_from_file)(target, songs)

    def _answer(self: Any, message: str, changed: int, *, done: bool = True) -> dict[str, Any]:
        if not done:
            wait = RELOAD_SYNC_S
        elif changed:
            wait = RELOAD_SCAN_S if self.settings.navidrome.enabled else RELOAD_ALONE_S
        else:
            wait = 0
        return {"done": done, "message": message, "changed": changed if done else 0, "reload_after_s": wait}

    def _added(self: Any, target: Target, asked: int, changed: int, lost: int, kept: int) -> dict[str, Any]:
        if asked == 1:
            said = f"Added to “{target.name}”." if changed else f"Already in “{target.name}”."
        else:
            said = (f"Added {_songs_(changed)} to “{target.name}”." if changed
                    else f"These songs are already in “{target.name}”.")
        if lost:
            said += f" plsync can't find {_songs_(lost)} in your music folder."
        if kept:
            said += (" It came from Discover, so plsync keeps it." if asked == 1
                     else f" plsync keeps {_songs_(kept)} from Discover.")
        return self._answer(said, changed)

    def _removed_from(self: Any, target: Target, asked: int, changed: int) -> dict[str, Any]:
        if changed:
            said = f"Removed {'' if asked == 1 else _songs_(changed) + ' '}from “{target.name}”."
        else:
            said = f"{'This song isn' if asked == 1 else 'These songs aren'}'t in “{target.name}”."
        return self._answer(said, changed)

    def _not_there(self: Any, target: Target, songs: list[_Song]) -> dict[str, Any]:
        """Nothing to take out: the songs aren't in this playlist, or are unknown."""
        if not any(s.file for s in songs) and not any(self._find_tracks(songs)):
            raise NotFoundError(NOT_FOUND)
        return self._removed_from(target, len(songs), 0)

    # -- plsync's own playlists -------------------------------------------------------------

    def _change_own(self: Any, target: Target, change: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        """Change plsync's list under the sync lock, then write its file; while a
        sync runs, that waits for its end."""
        answer: dict[str, Any] = {}

        def apply() -> str:
            answer.update(change())
            if answer["changed"]:
                try:
                    self._write_m3u(target.id)
                except OSError as exc:
                    log.error("could not write the playlist file for %s: %s", target.id, exc)
                    raise ManualError("plsync couldn't write this playlist's file. "
                                      "It tries again at the next sync.") from exc
                finally:
                    self.playlist_files.forget()
                if not self.progress.get("running"):  # a sync asks when it is done
                    self._ask_for_scan()
            return str(answer["message"])
        out = self._run_or_queue(f"Playlist “{target.name}”", apply, wait_s=EDIT_WAIT_S)
        return answer if out["done"] else self._answer(out["message"], 0, done=False)

    def _add_to_own(self: Any, target: Target, songs: list[_Song]) -> dict[str, Any]:
        ids = self._find_tracks(songs, target.id)
        files = self._find_files(songs, ids)
        if not any(ids) and not any(files):
            raise NotFoundError(NOT_FOUND)

        def change() -> dict[str, Any]:
            found = [sid or self._adopt(file) for sid, file in zip(ids, files, strict=True) if sid or file]
            left_out = {r["spotify_id"]: bool(r["excluded"]) for r in self.db.playlist_entries(target.id)}
            new = [sid for sid in dict.fromkeys(found) if left_out.get(sid, True)]
            to_kept = target.id == KEPT_ID
            keep = [sid for sid in new if to_kept or self.only_in_discover(sid)]
            for sid in new:
                if sid in left_out:
                    self.db.set_excluded(target.id, sid, False)
            if not to_kept:
                self.db.add_extras(target.id, [(sid, None) for sid in new if sid not in left_out])
            for sid in new:
                row = self.db.track_row(sid)
                if row["status"] == "removed":
                    self._back_in_a_playlist(row)
            if keep:
                self._keep(keep, VIA)
            return self._added(target, len(songs), len(new), len(songs) - len(found), 0 if to_kept else len(keep))
        return self._change_own(target, change)

    def _remove_from_own(self: Any, target: Target, songs: list[_Song]) -> dict[str, Any]:
        def lines() -> list[_Line]:
            return [_line(r["spotify_id"], [r["file_path"]] if r["file_path"] else [], json.loads(r["artists_json"]),
                          r["title"], r["mb_recording_id"], self._in_m3u(r))
                    for r in self.db.playlist_entries(target.id) if not r["excluded"]]
        if not _pick(lines(), songs):
            return self._not_there(target, songs)

        def change() -> dict[str, Any]:
            gone = _pick(lines(), songs)
            for sid in gone:
                if self.db.is_extra(target.id, sid):
                    self.db.remove_extra(target.id, sid)
                else:
                    self.db.set_excluded(target.id, sid, True)
            answer = self._removed_from(target, len(songs), len(gone))
            if gone and target.id == KEPT_ID:
                answer["message"] += " It stays in your library." if len(gone) == 1 else " They stay in your library."
            return answer
        return self._change_own(target, change)

    def _adopt(self: Any, file: str) -> str:
        """A song in the music folder that plsync didn't know: it becomes one of
        your own songs, like one you add on the web page. The file isn't touched."""
        known = self.db.query("SELECT spotify_id FROM tracks WHERE file_path=?", (file,))
        if known:
            return str(known[0]["spotify_id"])
        track = self._described(file)
        try:
            quality = audio_quality(inspect_audio(self._abs(file)))
        except CandidateFailed:  # a format that Navidrome plays and plsync doesn't download
            quality = None
        self.db.upsert_local_track(track)
        self.db.update_track(track.spotify_id, status="owned", file_path=file, managed=0, owned_review=0,
                             quality=quality, source="library")
        return track.spotify_id

    # -- other playlist files ---------------------------------------------------------------

    def _change_file(self: Any, rel: str, change: Callable[[PlaylistText], int]) -> int:
        """Edit a playlist file that plsync didn't write. A sync leaves those
        alone until its very end, so a running one is no reason to wait."""
        try:
            with self._files_lock:
                changed = playlist_edit.edit(self.music_dir, rel, self._playlist_backups, change)
        except PlaylistFileError as exc:
            raise ManualError(str(exc)) from exc
        except OSError as exc:
            log.warning("could not change %s: %s", rel, exc)
            raise ManualError("plsync couldn't change this playlist's file.") from exc
        if changed:
            self.playlist_files.forget()
        return changed

    def _add_to_file(self: Any, target: Target, songs: list[_Song]) -> dict[str, Any]:
        ids = self._find_tracks(songs)
        files = self._find_files(songs, ids)
        if not any(files):
            raise NotFoundError(NOT_FOUND)
        new: list[str] = []

        def change(text: PlaylistText) -> int:
            for file in filter(None, files):
                track = self._described(file) if text.labelled else None
                if text.add(file, f"{track.artist_display} - {track.title}" if track else "",
                            round(track.duration_ms / 1000) if track else None):
                    new.append(file)
            return len(new)
        if self._change_file(target.rel, change):
            self._ask_for_scan()
        keep = [sid for sid, file in zip(ids, files, strict=True) if sid and file in new
                and path_key(self.db.track_row(sid)["file_path"] or "") == path_key(file)
                and self.only_in_discover(sid)]
        if keep:  # this may move the files; the playlist's lines follow
            self._run_or_queue("Keep songs from Discover", lambda: f"kept {len(self._keep(keep, VIA))}",
                               wait_s=EDIT_WAIT_S)
        return self._added(target, len(songs), len(new), files.count(None), len(keep))

    def _remove_from_file(self: Any, target: Target, songs: list[_Song]) -> dict[str, Any]:
        def change(text: PlaylistText) -> int:
            gone = _pick(self._lines_of(text), songs)
            text.remove(gone)
            return len(gone)
        changed = self._change_file(target.rel, change)
        if not changed:
            return self._not_there(target, songs)
        self._ask_for_scan()
        return self._removed_from(target, len(songs), changed)

    def _lines_of(self: Any, text: PlaylistText) -> list[_Line]:
        known = {path_key(r["path"]): r for r in self.db.query(
            """SELECT path, artists_json, title, NULL AS mbid FROM library_files UNION ALL
               SELECT file_path, artists_json, title, mb_recording_id FROM tracks WHERE file_path IS NOT NULL""")}
        out = []
        for entry in text.entries:
            row = known.get(path_key(entry.file or ""))
            artist, dash, title = entry.label.partition(" - ")
            if row is not None:
                artists, title = json.loads(row["artists_json"] or "[]"), row["title"]
            elif dash:
                artists = [artist]
            else:
                artists, title = guess_from_path(PurePosixPath(entry.file or next(iter(entry.paths), "")))
            out.append(_line(entry, [entry.file] if entry.file else entry.paths, artists, title,
                             row["mbid"] if row is not None else None, entry.file is not None))
        return out

    # -- which song is meant ----------------------------------------------------------------

    def _songs(self: Any, refs: list[dict[str, Any]]) -> list[_Song]:
        """The songs with their files: as Navidrome says, else plsync's own song
        if the app gave its id, else the app's path when a song is there."""
        ids = [ref["navidrome_id"] for ref in refs if ref["navidrome_id"]]
        real = self.navidrome_files.song_paths(ids) if ids and self.navidrome_files is not None else {}
        out = []
        for ref in refs:
            row = self.db.track_row(ref["id"]) if ref["id"] else None
            file, sure = None, False
            for path, sure in ((real.get(ref["navidrome_id"]), True),
                               (row["file_path"] if row is not None else None, True), (ref["path"], False)):
                file = find_audio(self.music_dir, path) if path else None
                if file:
                    break
            out.append(_Song(ref, file, sure))
        return out

    def _find_tracks(self: Any, songs: list[_Song], playlist_id: str = "") -> list[str | None]:
        """plsync's own song for each one (None: it has none): by file, by id, or
        by name like the other app calls. One that is in the playlist goes first,
        one that is only in Discover last."""
        rows = self.db.query("SELECT spotify_id, mb_recording_id, file_path, artists_json, title FROM tracks "
                             "WHERE file_path IS NOT NULL")
        here = set(self.db.membership(playlist_id))
        by_file: dict[str, list[str]] = {}
        for r in rows:
            by_file.setdefault(path_key(r["file_path"]), []).append(r["spotify_id"])
        indexes = (SongIndex([r for r in rows if r["spotify_id"] in here]), SongIndex(rows))
        out = []
        for song in songs:
            sid = song.ref["id"]
            hits = by_file.get(path_key(song.file or ""), [])
            if not hits and sid and self.db.track_row(sid) is not None:
                hits = [sid]
            hits = hits or next((found for index in indexes if (found := index.find(song.ref))), [])
            out.append(min(hits, key=lambda h: (h not in here, self.only_in_discover(h)), default=None))
        return out

    def _find_files(self: Any, songs: list[_Song], ids: list[str | None]) -> list[str | None]:
        """The file of each song: its own, that of plsync's song, or one with
        this artist and title in plsync's index of the music folder."""
        files = [s.file or (self.db.track_row(sid)["file_path"] if sid else None)
                 for s, sid in zip(songs, ids, strict=True)]
        if not all(files):
            index = SongIndex(self.db.query(
                """SELECT path AS spotify_id, NULL AS mb_recording_id, path AS file_path, artists_json,
                          COALESCE(title, '') AS title FROM library_files"""))
            files = [file or next(iter(index.find(s.ref)), None) for s, file in zip(songs, files, strict=True)]
        return [file if file and self._abs(file).is_file() else None for file in files]

    def _described(self: Any, file: str) -> Track:
        """A new song for this file, by its tags or else its name."""
        artists, title = guess_from_path(PurePosixPath(file))
        tags: dict[str, Any] = {}
        try:
            tags = read_tags(self._abs(file))
        except (mutagen.MutagenError, OSError, ValueError, KeyError) as exc:
            log.info("can't read the tags of %s: %s", file, exc)
        return Track(f"up:{uuid.uuid4().hex[:16]}", tuple(tags.get("artists") or artists or ["Unknown artist"]),
                     tags.get("title") or title or PurePosixPath(file).stem, tags.get("album"),
                     tags.get("duration_ms") or 0, 0)

    # -- afterwards ----------------------------------------------------------------------------

    def _ask_for_scan(self: Any) -> None:
        """Have Navidrome read the new file soon. In the background, so the app
        needn't wait. (Navidrome also notices changed files by itself.)"""
        if self._scan_asked.is_set():
            return
        self._scan_asked.set()

        def ask() -> None:
            self._scan_asked.clear()
            try:
                self.trigger_scan()
            except Exception as exc:  # noqa: BLE001 - the change is made either way
                log.warning("could not ask Navidrome to rescan: %s", exc)
        timer = threading.Timer(SCAN_DELAY_S, ask)
        timer.daemon = True
        timer.start()

    def _file_moved(self: Any, old: str, new: str) -> None:
        """plsync gave a song's file a new path (moved, or replaced by a better one)."""
        for first, last in self._moved.items():
            if last == old:
                self._moved[first] = new
        self._moved.setdefault(old, new)

    def _files_you_edited(self: Any) -> list[str]:
        """The playlist files that were changed through plsync."""
        if not self._playlist_backups.is_dir():
            return []
        return [f.rel for f in self.playlist_files.files()
                if playlist_edit.edited_before(f.rel, self._playlist_backups)]

    def _follow_moves(self: Any) -> None:
        """Correct the paths of songs that plsync moved in those files."""
        moved, self._moved = self._moved, {}
        for rel in self._files_you_edited() if moved else ():
            try:
                if self._change_file(rel, lambda text: text.follow(moved)) and not self.progress.get("running"):
                    self._ask_for_scan()
            except ManualError as exc:
                log.warning("songs that moved are still under their old path in %s: %s", rel, exc)

    def _files_to_keep(self: Any) -> set[str]:
        """Song files plsync must not delete although no playlist of its own has
        them any more: songs you kept (also after you took them off the "Kept"
        list), and songs in the playlist files you edited. As path_key()s."""
        keep = {path_key(r["file_path"]) for r in self.db.playlist_entries(KEPT_ID) if r["file_path"]}
        for rel in self._files_you_edited():
            try:
                keep |= {path_key(e.file) for e in playlist_edit.read(self.music_dir, rel).entries if e.file}
            except (OSError, PlaylistFileError) as exc:
                log.warning("could not read %s: %s", rel, exc)
        return keep
