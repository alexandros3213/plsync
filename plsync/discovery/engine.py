"""Discovery: suggest songs you don't have yet and deliver them as a playlist.

1. **Seeds** (artists you like), blended with ``blend``:
   * from your playlists (how many of each artist's songs they contain), and
   * from what you actually play (Navidrome play counts and stars, optionally
     ListenBrainz and Last.fm statistics).
2. **Similar artists** for the top seeds (Deezer by default; ListenBrainz or
   Last.fm as options), scored by seed weight x similarity. Seeds themselves
   can be included ("more from ...").
3. **Songs**: each candidate artist's most popular tracks (Deezer, or
   ListenBrainz with a token), skipping songs you already have, live/remix
   versions, blocked artists and anything dismissed before; at most
   ``max_per_artist`` per artist.
4. **Batches**: every ``schedule_days`` the top ``batch_size`` suggestions (plus
   the ones you picked) become a "Discovery" playlist that syncs like any other
   (files go to ``Discovery/<batch name>/``). The rest stay on the Discover page.

Discovery tracks have no Spotify id: they use ``dz:<deezer id>`` or ``mb:<mbid>``.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from plsync.config import Settings
from plsync.discovery.sources import (
    ArtistSignal,
    Deezer,
    LastFm,
    ListenBrainz,
    NavidromeSignals,
    Recording,
    SimilarArtist,
    SourceError,
)
from plsync.metadata.musicbrainz import MusicBrainz, MusicBrainzError
from plsync.models import Track
from plsync.resolve.scoring import VARIANT_WORDS, clean_title, fold
from plsync.sync.db import StateDB

log = logging.getLogger(__name__)

SISTER_RECIPES = {"deep": "Deep cuts", "era": "Same era", "new_artists": "Only new artists"}
RADAR_DAYS = 42     # a release counts as new for six weeks
PICKS_ID = "discovery-picks"
PICKS_NAME = "Discovery · Picks"
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")


def song_key(artist: str, title: str) -> str:
    return f"{fold(artist)}|{fold(clean_title(title))}"


def is_variant(title: str) -> bool:
    t = fold(title)
    return any(re.search(rf"\b{w}\b", t) for w in VARIANT_WORDS)


def normalise(signals: list[ArtistSignal]) -> dict[str, ArtistSignal]:
    """Merge by artist; weights scaled so the strongest is 1."""
    top = max((s.weight for s in signals), default=0) or 1.0
    out: dict[str, ArtistSignal] = {}
    for s in signals:
        key = fold(s.name)
        if not key:
            continue
        if key in out:
            out[key].weight += s.weight / top
            out[key].mbid = out[key].mbid or s.mbid
        else:
            out[key] = ArtistSignal(s.name, s.mbid, s.weight / top, s.detail)
    return out


def blend_seeds(playlist: dict[str, ArtistSignal], listening: dict[str, ArtistSignal],
                blend: float, limit: int) -> list[ArtistSignal]:
    """``blend`` 0 = only playlists, 1 = only what you play. When one side is
    empty the other is used in full."""
    if not listening:
        blend = 0.0
    elif not playlist:
        blend = 1.0
    merged: dict[str, ArtistSignal] = {}
    for side, factor in ((playlist, 1 - blend), (listening, blend)):
        top = max((s.weight for s in side.values()), default=0) or 1.0
        for key, s in side.items():
            w = factor * s.weight / top
            if key in merged:
                merged[key].weight += w
                merged[key].mbid = merged[key].mbid or s.mbid
                if factor >= 0.5:
                    merged[key].detail = s.detail
            else:
                merged[key] = ArtistSignal(s.name, s.mbid, w, s.detail)
    ranked = sorted((s for s in merged.values() if s.weight > 0), key=lambda s: -s.weight)
    return ranked[:limit]


def _letters(n: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    out = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def batch_name(naming: str, today: datetime, existing: list[str]) -> str:
    """Option A: "2026-06-03 · Discovery A". Option B: "2026 June A" (A/B =
    first/second batch started that month)."""
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if naming.startswith("YYYY Month"):
            name = f"{today.year} {MONTHS[today.month - 1]} {letter}"
        else:
            name = f"{today.date().isoformat()} · Discovery {letter}"
        if name not in existing:
            return name
    return f"{today.isoformat(timespec='minutes')} · Discovery"


# ---------------------------------------------------------------- providers

@dataclass
class Clients:
    deezer: Deezer | None = None
    listenbrainz: ListenBrainz | None = None
    lastfm: LastFm | None = None
    musicbrainz: MusicBrainz | None = None

    def close(self) -> None:
        for c in (self.deezer, self.listenbrainz, self.lastfm, self.musicbrainz):
            if c is not None:
                c.close()


# ---------------------------------------------------------------- service

class Discovery:
    def __init__(
        self,
        db: StateDB,
        settings_provider: Callable[[], Settings],
        *,
        clients: Callable[[Settings], Clients] | None = None,
        navidrome: Callable[[Settings], NavidromeSignals] | None = None,
        accounts: Callable[[], dict[str, tuple[str, str]]] = dict,
        on_new_playlist: Callable[[str], None] | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        on_credential: Callable[[str, bool, str], None] | None = None,
    ) -> None:
        self.db = db
        self.settings_provider = settings_provider
        self.clients = clients or (lambda s: Clients())
        self.navidrome = navidrome
        self.accounts = accounts  # {"listenbrainz": (user, token), "lastfm": (user, api key)}
        self.on_new_playlist = on_new_playlist
        self.on_credential = on_credential  # (service, worked, message) after each real use
        self.clock = clock
        self._lock = threading.Lock()
        self._radar_lock = threading.Lock()
        self.state: dict[str, Any] = {"running": False, "step": None, "last": None, "sister": None}
        self.radar_state: dict[str, Any] = {"running": False, "step": None}

    # -- status ----------------------------------------------------------------------

    def batches(self) -> list[Any]:
        return [p for p in self.db.discovery_playlists() if p["id"] != PICKS_ID]

    def next_due(self) -> datetime | None:
        cfg = self.settings_provider().recommendations
        if not cfg.enabled:
            return None
        batches = self.batches()
        if not batches:
            return self.clock()
        return datetime.fromisoformat(batches[0]["added_at"]) + timedelta(days=cfg.schedule_days)

    def due(self) -> bool:
        when = self.next_due()
        return when is not None and when <= self.clock()

    def status(self) -> dict[str, Any]:
        settings = self.settings_provider()
        cfg = settings.recommendations
        when = self.next_due()
        acc = self.accounts()
        return {
            "enabled": cfg.enabled, "next_batch_at": when.isoformat(timespec="seconds") if when else None,
            "schedule_days": cfg.schedule_days, "batch_size": cfg.batch_size, "signals": list(cfg.signals),
            "similar_source": cfg.similar_source, "blend": cfg.blend,
            "seed_artists": cfg.seed_artists, "max_per_artist": cfg.max_per_artist,
            "navidrome": settings.navidrome.enabled, "listenbrainz": "listenbrainz" in acc,
            "lastfm": "lastfm" in acc, **self.playlist_use(), **self.state,
            "release_radar": cfg.release_radar, "radar": {**self.radar_state, "last": self._radar_last()},
            "recipes": SISTER_RECIPES,
        }

    def _radar_last(self) -> dict[str, Any] | None:
        raw = self.db.meta("radar.last")
        return json.loads(raw) if raw else None

    def playlist_use(self) -> dict[str, int]:
        """How many Spotify playlists feed Discover (the per-playlist switch)."""
        rows = self.db.query("SELECT COUNT(*) AS n, COALESCE(SUM(discover_use), 0) AS used "
                             "FROM playlists WHERE kind='spotify'")
        return {"playlists_total": int(rows[0]["n"]), "playlists_used": int(rows[0]["used"])}

    def _used(self, service: str, ok: bool, message: str) -> None:
        if self.on_credential is not None:
            try:
                self.on_credential(service, ok, message)
            except Exception:  # noqa: BLE001 - bookkeeping only
                log.debug("credential callback failed", exc_info=True)

    def _say(self, step: str) -> None:
        self.state["step"] = step
        log.info("discovery: %s", step)

    # -- seeds -----------------------------------------------------------------------

    def _listening(self, settings: Settings, clients: Clients, notes: list[str]) -> list[ArtistSignal]:
        cfg = settings.recommendations
        acc = self.accounts()
        groups: list[list[ArtistSignal]] = []
        if {"navidrome-plays", "navidrome-stars"} & set(cfg.signals):
            if self.navidrome is None or not settings.navidrome.enabled:
                notes.append("Navidrome login is not set, so your plays and stars were not used")
            else:
                nd = self.navidrome(settings)
                try:
                    if "navidrome-plays" in cfg.signals:
                        self._say("Reading your play counts from Navidrome")
                        groups.append(nd.plays())
                    if "navidrome-stars" in cfg.signals:
                        groups.append(nd.starred())
                    self._used("navidrome", True, "read your plays and stars for Discover")
                except Exception as exc:  # noqa: BLE001 - one source must not stop the rest
                    notes.append(f"Navidrome: {exc}")
                    self._used("navidrome", False, f"Discover could not read Navidrome: {exc}")
                finally:
                    nd.close()
        if "listenbrainz" in cfg.signals:
            if "listenbrainz" not in acc:
                notes.append("ListenBrainz account not set (Settings > Credentials)")
            elif clients.listenbrainz is not None:
                try:
                    self._say("Reading your ListenBrainz statistics")
                    groups.append(clients.listenbrainz.user_top_artists(acc["listenbrainz"][0]))
                    self._used("listenbrainz", True, "read your listening statistics for Discover")
                except SourceError as exc:
                    notes.append(f"ListenBrainz: {exc}")
                    self._used("listenbrainz", False, f"Discover could not read ListenBrainz: {exc}")
        if "lastfm" in cfg.signals:
            if "lastfm" not in acc or clients.lastfm is None:
                notes.append("Last.fm account not set (Settings > Credentials)")
            else:
                try:
                    self._say("Reading your Last.fm statistics")
                    groups.append(clients.lastfm.user_top_artists(acc["lastfm"][0]))
                    self._used("lastfm", True, "read your top artists for Discover")
                except SourceError as exc:
                    notes.append(f"Last.fm: {exc}")
                    self._used("lastfm", False, f"Discover could not read Last.fm: {exc}")
        out: list[ArtistSignal] = []
        for g in groups:  # each source scaled to max 1, then summed by normalise()
            top = max((s.weight for s in g), default=0) or 1.0
            out += [ArtistSignal(s.name, s.mbid, s.weight / top, s.detail) for s in g]
        return out

    def _playlist_seeds(self) -> list[ArtistSignal]:
        rows = self.db.query(
            """SELECT t.artists_json, t.mb_artist_ids FROM playlist_tracks pt
               JOIN playlists p ON p.id = pt.playlist_id JOIN tracks t ON t.spotify_id = pt.spotify_id
               WHERE p.kind IN ('spotify', 'deezer') AND p.discover_use = 1 GROUP BY t.spotify_id""")
        # Songs you loved from earlier suggestions ("Kept") count twice.
        kept = self.db.query(
            """SELECT t.artists_json, t.mb_artist_ids FROM playlist_tracks pt
               JOIN playlists p ON p.id = pt.playlist_id JOIN tracks t ON t.spotify_id = pt.spotify_id
               WHERE p.kind = 'kept'""")
        return self._count_seeds(list(rows) + list(kept) * 2)

    def _seeds_of(self, playlist_id: str) -> list[ArtistSignal]:
        return self._count_seeds(self.db.query(
            """SELECT t.artists_json, t.mb_artist_ids FROM playlist_tracks pt
               JOIN tracks t ON t.spotify_id = pt.spotify_id WHERE pt.playlist_id = ?""", (playlist_id,)))

    @staticmethod
    def _count_seeds(rows: list[Any]) -> list[ArtistSignal]:
        counts: dict[str, list[Any]] = {}
        for r in rows:
            artists = json.loads(r["artists_json"] or "[]")
            if not artists:
                continue
            mbids = json.loads(r["mb_artist_ids"] or "[]")
            entry = counts.setdefault(fold(artists[0]), [artists[0], None, 0])
            entry[1] = entry[1] or (mbids[0] if mbids else None)
            entry[2] += 1
        return [ArtistSignal(name, mbid, float(n), f"{n} song{'s' if n != 1 else ''} in your playlists")
                for name, mbid, n in counts.values()]

    def _mbid(self, mb: MusicBrainz | None, name: str, known: str | None) -> str | None:
        if known:
            return known
        key = fold(name)
        cached = self.db.artist_mbid(key)
        if cached is not None:
            return cached["mbid"]
        if mb is None:
            return None
        try:
            found = mb.find_artist(name)
        except MusicBrainzError:
            return None
        self.db.set_artist_mbid(key, found[0] if found else None, found[1] if found else None)
        return found[0] if found else None

    def _have(self) -> set[str]:
        keys: set[str] = set()
        for r in self.db.query("SELECT artists_json, title FROM tracks WHERE status != 'removed'"):
            for a in json.loads(r["artists_json"] or "[]")[:1]:
                keys.add(song_key(a, r["title"]))
        for r in self.db.query("SELECT artists_json, title FROM library_files WHERE title IS NOT NULL"):
            for a in json.loads(r["artists_json"] or "[]")[:2]:
                keys.add(song_key(a, r["title"]))
        return keys

    # -- provider calls ----------------------------------------------------------------

    def _similar(self, source: str, c: Clients, seed: ArtistSignal) -> list[SimilarArtist]:
        if source == "lastfm" and c.lastfm is not None:
            return c.lastfm.similar_artists(seed.name, seed.mbid)
        if source == "listenbrainz" and c.listenbrainz is not None:
            seed.mbid = self._mbid(c.musicbrainz, seed.name, seed.mbid)
            return c.listenbrainz.similar_artists(seed.mbid) if seed.mbid else []
        if c.deezer is not None:
            found = c.deezer.find_artist(seed.name)
            return c.deezer.related(found[0]) if found else []
        return []

    def _songs(self, source: str, c: Clients, artist: dict[str, Any], skip: int = 0) -> list[Recording]:
        """The artist's most popular songs; ``skip`` leaves out the top ones (deep cuts)."""
        if source == "listenbrainz" and c.listenbrainz is not None and c.listenbrainz.has_token:
            mbid = artist["ref"] if artist.get("ref_kind") == "mbid" else None
            mbid = self._mbid(c.musicbrainz, artist["name"], mbid)
            return c.listenbrainz.top_recordings(mbid)[skip:] if mbid else []
        if c.deezer is not None:
            dz = artist["ref"] if artist.get("ref_kind") == "deezer" else None
            if dz is None:
                found = c.deezer.find_artist(artist["name"])
                dz = found[0] if found else None
            if not dz:
                return []
            return c.deezer.top_tracks(dz, limit=10 + skip)[skip:] if skip else c.deezer.top_tracks(dz)
        return []

    def _library_artists(self) -> set[str]:
        keys: set[str] = set()
        for r in self.db.query("SELECT artists_json FROM tracks WHERE status IN ('done', 'owned')"):
            keys.update(fold(a) for a in json.loads(r["artists_json"] or "[]")[:1])
        for r in self.db.query("SELECT artists_json FROM library_files"):
            keys.update(fold(a) for a in json.loads(r["artists_json"] or "[]")[:2])
        return keys

    def _year(self, c: Clients, rec: Recording) -> int | None:
        """A suggested song's release year (Deezer), for the era recipe."""
        if c.deezer is None:
            return None
        try:
            if rec.id.startswith("dz:"):
                date = str(c.deezer.api(f"track/{rec.id[3:]}").get("release_date") or "")
                return int(date[:4]) if date[:4].isdigit() else None
            meta = c.deezer.track_metadata(rec.artist, rec.title, (rec.length_ms or 0) / 1000)
            return meta["year"] if meta else None
        except SourceError:
            return None

    def _pick(self, clients: Clients, source: str, seeds: list[ArtistSignal], notes: list[str], *,  # noqa: C901
              limit: int, max_per_artist: int, include_known: bool, skip_top: int = 0,
              new_artists_only: bool = False, years: tuple[int, int] | None = None) -> list[dict[str, Any]]:
        """Similar artists of the seeds, then their songs you don't have yet.
        Shared by Discover and sister mixes (which add the recipe filters)."""
        blocked = {r["artist_key"] for r in self.db.blocked_artists()}
        mine = self._library_artists() if new_artists_only else set()
        seed_keys = {fold(s.name) for s in seeds}
        ref_kind = {"deezer": "deezer", "listenbrainz": "mbid", "lastfm": "mbid"}[source]
        artists: dict[str, dict[str, Any]] = {}

        def add(name: str, ref: str | None, gain: float, reason: str, seed: str) -> None:
            key = fold(name)
            if not key or key in blocked or (new_artists_only and (key in mine or key in seed_keys)):
                return
            a = artists.setdefault(key, {"name": name, "ref": ref, "ref_kind": ref_kind, "seed": seed,
                                         "score": 0.0, "best": 0.0, "reason": reason})
            a["score"] += gain
            a["ref"] = a["ref"] or ref
            if gain > a["best"]:
                a["best"], a["reason"], a["seed"] = gain, reason, seed

        for i, seed in enumerate(seeds):
            self._say(f"Finding artists like {seed.name} ({i + 1}/{len(seeds)})")
            try:
                for sim in self._similar(source, clients, seed):
                    add(sim.name, sim.ref, seed.weight * sim.score,
                        f"Similar to {seed.name} ({seed.detail})", seed.name)
            except SourceError as exc:
                notes.append(f"artists like {seed.name}: {exc}")
            if include_known:
                add(seed.name, None, 0.35 * seed.weight, f"More from {seed.name} ({seed.detail})", seed.name)

        have = self._have()
        known = self.db.known_candidate_ids()
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
        # Variety: one strong seed may fill only its share of the list on the
        # first pass; a second pass fills any room left.
        share = max(2, -(-limit * 3 // (2 * len(seeds) * max(1, max_per_artist))))
        ordered = sorted(artists.values(), key=lambda a: -a["score"])
        per_seed: dict[str, int] = {}
        first, rest = [], []
        for a in ordered:
            per_seed[a["seed"]] = per_seed.get(a["seed"], 0) + 1
            (first if per_seed[a["seed"]] <= share else rest).append(a)
        for a in first + rest:
            if len(found) >= limit:
                break
            self._say(f"Picking songs by {a['name']} ({len(found)}/{limit})")
            try:
                recs = self._songs(source, clients, a, skip=skip_top)
            except SourceError as exc:
                notes.append(f"songs by {a['name']}: {exc}")
                continue
            taken = 0
            for rec in recs:
                if taken >= max_per_artist or len(found) >= limit:
                    break
                key = song_key(rec.artist or a["name"], rec.title)
                if (not rec.length_ms or key in have or key in seen or rec.id in known
                        or is_variant(rec.title)):
                    continue
                if years is not None:
                    year = self._year(clients, rec)
                    if year is None or not years[0] <= year <= years[1]:
                        continue
                seen.add(key)
                taken += 1
                found.append({
                    "id": rec.id, "artist": rec.artist or a["name"], "artist_mbid": rec.artist_ref,
                    "title": rec.title, "album": rec.album, "release_mbid": rec.release_mbid,
                    "duration_ms": rec.length_ms, "cover_url": rec.cover_url,
                    "preview_ref": rec.preview_ref, "source": source,
                    "score": round(100 * a["score"] * (0.7 + 0.3 * rec.popularity), 2),
                    "reason": a["reason"],
                })
        return found

    # -- generating ----------------------------------------------------------------------

    def generate(self) -> dict[str, Any]:
        """Rebuild the suggestion list. Returns a summary for the UI."""
        if not self._lock.acquire(blocking=False):
            return {"started": False, "message": "Already looking for suggestions"}
        self.state.update(running=True, step="Starting")
        try:
            return self._generate()
        except Exception as exc:  # noqa: BLE001 - report to the UI, keep the old list
            log.exception("discovery failed")
            self.state["last"] = {"at": self.clock().isoformat(timespec="seconds"), "found": 0,
                                  "notes": [f"stopped by an error: {exc}"]}
            return {"started": True, "found": 0, "message": f"Discovery stopped: {exc}"}
        finally:
            self.state.update(running=False, step=None)
            self._lock.release()

    def _generate(self) -> dict[str, Any]:  # noqa: C901 - a linear pipeline
        settings = self.settings_provider()
        cfg = settings.recommendations
        notes: list[str] = []
        clients = self.clients(settings)
        source = cfg.similar_source
        if source == "lastfm" and clients.lastfm is None:
            notes.append("Last.fm is chosen but no API key is stored; using Deezer")
            source = "deezer"
        try:
            listening = normalise(self._listening(settings, clients, notes))
            playlist = normalise(self._playlist_seeds())
            use = self.playlist_use()
            if cfg.blend < 1 and use["playlists_total"] and not use["playlists_used"]:
                notes.append("No playlist is switched on for Discover (Playlists page), so only "
                              "what you play was used")
            seeds = blend_seeds(playlist, listening, cfg.blend, cfg.seed_artists)
            if not seeds:
                msg = "Nothing to start from yet: add a playlist, or play some music in Navidrome."
                self.state["last"] = {"at": self.clock().isoformat(timespec="seconds"), "found": 0,
                                      "notes": notes + [msg]}
                return {"started": True, "found": 0, "message": msg, "notes": notes}
            found = self._pick(clients, source, seeds, notes, limit=cfg.candidates_shown,
                               max_per_artist=cfg.max_per_artist, include_known=cfg.include_known_artists)
        finally:
            clients.close()

        found.sort(key=lambda c: -c["score"])
        self.db.clear_new_candidates()
        self.db.upsert_candidates(found)
        summary = {"at": self.clock().isoformat(timespec="seconds"), "found": len(found),
                   "seeds": [s.name for s in seeds], "notes": notes}
        self.state["last"] = summary
        return {"started": True, **summary,
                "message": f"Found {len(found)} suggestion(s) based on {len(seeds)} artist(s) you like"}

    # -- delivering ----------------------------------------------------------------------

    @staticmethod
    def tracks_for(rows: list[Any]) -> list[Track]:
        return [Track(spotify_id=r["id"], artists=(r["artist"],), title=r["title"], album=r["album"],
                      duration_ms=int(r["duration_ms"] or 0), position=i,
                      cover_url=r["cover_url"], preview_url=r["preview_ref"],
                      mb_recording_id=r["id"].removeprefix("mb:") if r["id"].startswith("mb:") else None,
                      mb_release_id=r["release_mbid"])
                for i, r in enumerate(rows)]

    def build_batch(self, *, sync_now: bool = True) -> dict[str, Any]:
        """Turn the picked + top suggestions into a new Discovery playlist."""
        cfg = self.settings_provider().recommendations
        pool = self.db.candidates(("picked", "new"), limit=1000)
        picked = [r for r in pool if r["state"] == "picked"]
        rest = [r for r in pool if r["state"] == "new"]
        chosen = picked + rest[: max(0, cfg.batch_size - len(picked))]
        if not chosen:
            return {"created": False, "message": "No suggestions to deliver; find suggestions first"}
        name = batch_name(cfg.naming, self.clock(), [p["name"] for p in self.batches()])
        pid = "discovery-" + re.sub(r"[^0-9a-z]+", "-", fold(name)).strip("-")
        self.db.add_local_playlist(pid, name, "discovery")
        self.db.set_membership(pid, self.tracks_for(chosen))
        for r in chosen:
            self.db.set_candidate_state(r["id"], "delivered", pid)
        if sync_now and self.on_new_playlist:
            self.on_new_playlist(pid)
        return {"created": True, "playlist_id": pid, "name": name, "tracks": len(chosen),
                "message": f"Created “{name}” with {len(chosen)} song(s); downloading now"}

    def download_now(self, cid: str) -> dict[str, Any]:
        row = self.db.candidate(cid)
        if row is None or row["state"] not in ("new", "picked"):
            return {"done": False, "message": "That suggestion is gone"}
        self.db.add_local_playlist(PICKS_ID, PICKS_NAME, "discovery")
        tracks = [StateDB.row_to_track(r, i) for i, r in enumerate(self.db.playlist_entries(PICKS_ID))]
        tracks += self.tracks_for([row])
        self.db.set_membership(PICKS_ID, [replace(t, position=i) for i, t in enumerate(tracks)])
        self.db.set_candidate_state(cid, "delivered", PICKS_ID)
        if self.on_new_playlist:
            self.on_new_playlist(PICKS_ID)
        return {"done": True, "message": f"Downloading {row['artist']} – {row['title']} "
                                         f"into “{PICKS_NAME}”"}

    # -- sister mixes (Phase 7) -------------------------------------------------------------

    def era_of(self, playlist_id: str) -> tuple[int, int] | None:
        """Release years of most of the playlist (10th-90th percentile), widened by 2."""
        years = sorted(int(r["year"]) for r in self.db.query(
            """SELECT t.year FROM playlist_tracks pt JOIN tracks t ON t.spotify_id = pt.spotify_id
               WHERE pt.playlist_id = ? AND t.year IS NOT NULL""", (playlist_id,)))
        if len(years) < 3:
            return None
        lo, hi = years[int(0.1 * (len(years) - 1))], years[int(round(0.9 * (len(years) - 1)))]
        return lo - 2, hi + 2

    def sister_mix(self, playlist_id: str, recipes: list[str] | tuple[str, ...] = (),
                   size: int | None = None) -> dict[str, Any]:
        """A new playlist of songs you don't have, found from this playlist's
        artists only, with optional recipes (SISTER_RECIPES)."""
        p = self.db.playlist(playlist_id)
        if p is None:
            raise ValueError("There is no such playlist.")
        bad = [r for r in recipes if r not in SISTER_RECIPES]
        if bad:
            raise ValueError(f"unknown recipe {bad[0]!r}; choose from {', '.join(SISTER_RECIPES)}")
        if not self._lock.acquire(blocking=False):
            return {"created": False, "message": "Discover is busy; try again in a minute"}
        self.state.update(running=True, step=f"Sister mix of “{p['name'] or playlist_id}”")
        try:
            result = self._sister(p, list(dict.fromkeys(recipes)), size)
        except Exception as exc:  # noqa: BLE001 - reported to the UI
            log.exception("sister mix failed")
            result = {"created": False, "message": f"The sister mix stopped: {exc}"}
        finally:
            self.state.update(running=False, step=None)
            self._lock.release()
        self.state["sister"] = {**result, "of": playlist_id, "at": self.clock().isoformat(timespec="seconds")}
        return result

    def _sister(self, p: Any, recipes: list[str], size: int | None) -> dict[str, Any]:
        settings = self.settings_provider()
        cfg = settings.recommendations
        notes: list[str] = []
        seeds = sorted(normalise(self._seeds_of(p["id"])).values(), key=lambda s: -s.weight)[: cfg.seed_artists]
        if not seeds:
            return {"created": False, "message": "This playlist has no songs to start from yet"}
        years = None
        if "era" in recipes:
            years = self.era_of(p["id"])
            if years is None:
                return {"created": False, "message": "Not enough release years are known for this playlist yet "
                                                     "(they are filled in from MusicBrainz and Deezer during syncs)"}
        clients = self.clients(settings)
        source = "deezer" if cfg.similar_source == "lastfm" and clients.lastfm is None else cfg.similar_source
        try:
            found = self._pick(clients, source, seeds, notes, limit=max(1, min(size or cfg.batch_size, 200)),
                               max_per_artist=cfg.max_per_artist,
                               include_known=cfg.include_known_artists and "new_artists" not in recipes,
                               skip_top=3 if "deep" in recipes else 0, new_artists_only="new_artists" in recipes,
                               years=years)
        finally:
            clients.close()
        if not found:
            return {"created": False, "message": "No songs fit this recipe; try fewer recipes", "notes": notes}
        found.sort(key=lambda c: -c["score"])
        base = re.sub(r"[^0-9a-z]+", "-", fold(p["id"])).strip("-")[:40] or "playlist"
        n = 0
        while True:
            letter = _letters(n)
            sid = f"sister-{base}-{letter.lower()}"
            if self.db.playlist(sid) is None:
                break
            n += 1
        name = f"{p['name'] or p['id']} · sister mix {letter}"
        self.db.add_local_playlist(sid, name, "sister", parent_id=p["id"])
        self.db.set_membership(sid, self.tracks_for(found))
        if self.on_new_playlist:
            self.on_new_playlist(sid)
        what = ", ".join(SISTER_RECIPES[r].lower() for r in recipes)
        return {"created": True, "playlist_id": sid, "name": name, "tracks": len(found), "notes": notes,
                "years": list(years) if years else None,
                "message": f"Made “{name}” with {len(found)} song(s){f' ({what})' if what else ''}; downloading now"}

    # -- Release Radar (Phase 7) -------------------------------------------------------------

    def release_radar(self) -> dict[str, Any]:
        """New albums and singles (last RADAR_DAYS days) by the artists you play
        most, then your playlists' artists. Shown on Discover as New releases."""
        if not self._radar_lock.acquire(blocking=False):
            return {"started": False, "message": "Release Radar is already checking"}
        self.radar_state.update(running=True, step="Starting")
        try:
            return self._radar()
        except Exception as exc:  # noqa: BLE001 - reported to the UI
            log.exception("release radar failed")
            return {"found": 0, "message": f"Release Radar stopped: {exc}"}
        finally:
            self.radar_state.update(running=False, step=None)
            self._radar_lock.release()

    def _radar(self) -> dict[str, Any]:
        settings = self.settings_provider()
        cfg = settings.recommendations
        notes: list[str] = []
        clients = self.clients(settings)
        try:
            dz = clients.deezer
            if dz is None:
                return {"found": 0, "message": "Release Radar needs Deezer"}
            blocked = {r["artist_key"] for r in self.db.blocked_artists()}
            ranked = sorted(normalise(self._listening(settings, clients, notes)).values(), key=lambda s: -s.weight)
            ranked += sorted(normalise(self._playlist_seeds()).values(), key=lambda s: -s.weight)
            artists: list[ArtistSignal] = []
            seen: set[str] = set()
            for a in ranked:
                key = fold(a.name)
                if key and key not in seen and key not in blocked:
                    seen.add(key)
                    artists.append(a)
                if len(artists) >= cfg.radar_artists:
                    break
            if not artists:
                return {"found": 0, "checked": 0,
                        "message": "No artists to check yet: play music in Navidrome, or switch a playlist on "
                                   "for Discover (Playlists page)"}
            today = self.clock().date()
            cutoff = (today - timedelta(days=RADAR_DAYS)).isoformat()
            new = 0
            for i, a in enumerate(artists):
                self.radar_state["step"] = f"Checking {a.name} ({i + 1}/{len(artists)})"
                try:
                    found = dz.find_artist(a.name)
                    rows = dz.api(f"artist/{found[0]}/albums", limit="30").get("data") or [] if found else []
                except SourceError as exc:
                    notes.append(f"{a.name}: {exc}")
                    continue
                for al in rows:
                    date = str(al.get("release_date") or "")
                    if not al.get("id") or not al.get("title") or date < cutoff or date > today.isoformat():
                        continue
                    new += self.db.add_release({
                        "id": f"dz:{al['id']}", "artist": found[1], "artist_ref": str(found[0]),
                        "title": al["title"], "record_type": al.get("record_type"), "release_date": date,
                        "cover_url": al.get("cover_xl") or al.get("cover_big"), "link": al.get("link"),
                        "reason": a.detail})
        finally:
            clients.close()
        self.db.prune_releases((self.clock().date() - timedelta(days=180)).isoformat())
        summary = {"at": self.clock().isoformat(timespec="seconds"), "artists": len(artists), "new": new,
                   "notes": notes[:10]}
        self.db.set_meta("radar.last", json.dumps(summary))
        return {"found": new, "checked": len(artists),
                "message": f"{new} new release(s) from {len(artists)} artist(s)"}

    # -- full albums (Phase 7) -----------------------------------------------------------------

    @staticmethod
    def _find_album(dz: Deezer, artist: str, album: str) -> str | None:
        from rapidfuzz import fuzz

        best, best_score = None, 0
        for r in dz.api("search/album", q=f'artist:"{artist}" album:"{album}"', limit="10").get("data") or []:
            s_title = fuzz.token_set_ratio(fold(album), fold(r.get("title") or ""))
            s_artist = fuzz.token_set_ratio(fold(artist), fold((r.get("artist") or {}).get("name") or ""))
            if s_title >= 85 and s_artist >= 80 and s_title + s_artist > best_score:
                best, best_score = str(r["id"]), s_title + s_artist
        return best

    def fetch_album(self, *, album_id: str | None = None, song_id: str | None = None, artist: str | None = None,
                    album: str | None = None, sync_now: bool = True) -> dict[str, Any]:
        """The whole album (from Deezer's track list) as an "album" playlist
        that syncs like the others. Give a Deezer album id, a dz: song id, or
        the artist and album names."""
        settings = self.settings_provider()
        clients = self.clients(settings)
        try:
            dz = clients.deezer
            if dz is None:
                raise ValueError("Getting a full album needs Deezer")
            album_id = (album_id or "").removeprefix("dz:") or None
            if album_id is None and song_id and song_id.startswith("dz:"):
                album_id = str((dz.api(f"track/{song_id[3:]}").get("album") or {}).get("id") or "") or None
            if album_id is None and artist and album:
                album_id = self._find_album(dz, artist, album)
            if album_id is None:
                raise ValueError("Deezer doesn't have this album")
            meta = dz.api(f"album/{album_id}")
            if not meta.get("id"):
                raise ValueError("Deezer doesn't have this album")
            rows = dz.api(f"album/{album_id}/tracks", limit="300").get("data") or []
        finally:
            clients.close()
        art = (meta.get("artist") or {}).get("name") or artist or "Unknown artist"
        date = str(meta.get("release_date") or "")
        year = int(date[:4]) if date[:4].isdigit() else None
        cover = meta.get("cover_xl") or meta.get("cover_big")
        tracks = [Track(spotify_id=f"dz:{t['id']}", artists=((t.get("artist") or {}).get("name") or art,),
                        title=t.get("title") or "", album=meta.get("title"),
                        duration_ms=int(t.get("duration") or 0) * 1000, position=i,
                        track_number=t.get("track_position"), disc_number=t.get("disk_number"),
                        cover_url=cover, preview_url=f"deezer:{t['id']}", year=year)
                  for i, t in enumerate(r for r in rows if r.get("id") and r.get("title"))]
        if not tracks:
            raise ValueError("Deezer lists no songs for this album")
        pid = f"album-dz-{meta['id']}"
        existed = self.db.playlist(pid) is not None
        name = f"{art} – {meta.get('title')}" + (f" ({year})" if year else "")
        self.db.add_local_playlist(pid, name, "album")
        self.db.set_membership(pid, tracks)
        self.db.set_release_state(f"dz:{meta['id']}", "fetched", pid)
        if sync_now and self.on_new_playlist:
            self.on_new_playlist(pid)
        return {"created": not existed, "playlist_id": pid, "name": name, "tracks": len(tracks),
                "message": (f"“{name}” is already a playlist; syncing it" if existed
                            else f"Added “{name}” ({len(tracks)} songs); downloading now")}

    def maybe_run(self) -> str | None:
        """Called before each scheduled sync: when a batch is due, find fresh
        suggestions and deliver them. Returns the new playlist id."""
        if not self.due():
            return None
        self.generate()
        return self.build_batch(sync_now=False).get("playlist_id")  # the sync that follows downloads it
