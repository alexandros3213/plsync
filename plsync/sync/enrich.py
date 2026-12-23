"""Metadata lookups: albums, covers, years and MusicBrainz ids (Spotify, Deezer, MusicBrainz).

Mixed into :class:`plsync.sync.manager.SyncManager`."""

from __future__ import annotations

import json
import logging
from typing import Any

from plsync.metadata.musicbrainz import MusicBrainzError
from plsync.models import Track
from plsync.sync.db import StateDB, utcnow

log = logging.getLogger(__name__)


class EnrichMixin:
    def _album_hints(self, rows: list[Any]) -> dict[str, Any]:
        """For songs that share an album (2+ wanted): the file in one peer's
        album folder to try first."""
        if not self.settings.match.album_mode or not hasattr(self.resolver, "album_candidates"):
            return {}
        from plsync.resolve.scoring import fold

        groups: dict[tuple[str, str], list[Track]] = {}
        for r in rows:
            if r["quality_tier"] == "fallback_wanted" or not r["album"]:
                continue
            t = StateDB.row_to_track(r)
            groups.setdefault((fold(t.primary_artist), fold(t.album or "")), []).append(t)
        hints: dict[str, Any] = {}
        for (_, _), tracks in sorted(groups.items(), key=lambda kv: -len(kv[1]))[: self.MAX_ALBUM_SEARCHES]:
            if len(tracks) < 2 or self._cancel.is_set():
                continue
            self.progress.update(current=f"{tracks[0].artist_display} – {tracks[0].album}",
                                 detail="Looking for the whole album")
            try:
                found = self.resolver.album_candidates(tracks, self.settings.match)
            except Exception as exc:  # noqa: BLE001 - songs are still searched one by one
                log.warning("album search for %s failed: %s", tracks[0].album, exc)
                continue
            if found:
                who = next(iter(found.values())).username
                self._say(f"Album “{tracks[0].album}”: {len(found)} of {len(tracks)} song(s) from one folder "
                          f"of {who}", step=False)
            hints.update(found)
        return hints

    def _enrich(self) -> None:
        """Spotify's track pages first (cheap; they name the album, which is
        the best hint for picking the right MusicBrainz release), then
        MusicBrainz, whose data wins where it knows the song."""
        source = self.settings.sources.metadata_source
        if source != "musicbrainz_only" and self.settings.spotify.enrich_albums:
            self._enrich_spotify()
        if source in ("musicbrainz", "musicbrainz_only") and self.metadata_factory is not None:
            self._enrich_musicbrainz()
        if source != "spotify" and self.deezer_factory is not None and self.settings.sources.deezer_fallback:
            self._enrich_deezer_backlog()

    def _enrich_spotify(self) -> None:
        rows = [r for r in self.db.tracks_needing_enrichment()
                if not r["spotify_id"].startswith(("mb:", "dz:", "up:", "in:"))]  # no Spotify page for these
        self._phase("enriching", len(rows),
                    f"Looking up album, track number and cover for {len(rows)} track(s) on Spotify"
                    if rows else None)
        for row in rows:
            track = StateDB.row_to_track(row)
            self.progress.update(current=f"{track.artist_display} - {track.title}")
            enriched = self.scraper.enrich_track(track)
            fields: dict[str, Any] = {}
            if enriched.album and row["meta_source"] != "musicbrainz":
                fields.update(album=enriched.album, track_number=enriched.track_number,
                              disc_number=enriched.disc_number, enriched=1, meta_source="spotify")
                if row["status"] == "done" and row["managed"] and enriched.album != row["album"]:
                    fields["retag"] = 1
            if enriched.cover_url is not None and row["cover_url"] is None:
                fields["cover_url"] = enriched.cover_url
            self.db.update_track(track.spotify_id, **fields)
            self._tick()

    def _deezer_fields(self, dz: Any, row: Any, track: Track, tolerance: float) -> dict[str, Any] | None:
        """Track fields from Deezer's catalogue (None when Deezer couldn't be
        asked; then it is asked again next sync)."""
        try:
            d = dz.track_metadata(track.primary_artist, track.title, track.duration_ms / 1000, tolerance)
        except Exception as exc:  # noqa: BLE001 - Deezer is only a fallback
            log.info("Deezer lookup failed for %s: %s", track.spotify_id, exc)
            return None
        fields: dict[str, Any] = {"dz_checked": utcnow()}
        if not d:
            return fields
        fields.update(album=d["album"] or row["album"], track_number=d["track_number"] or row["track_number"],
                      disc_number=d["disc_number"] or row["disc_number"], year=d["year"] or row["year"],
                      meta_source="deezer", enriched=1)
        if d.get("cover_url") and not row["mb_cover_url"]:
            fields["mb_cover_url"] = d["cover_url"]  # the catalogue cover slot
        if row["status"] == "done" and row["managed"]:
            fields["retag"] = 1
        return fields

    def _enrich_deezer_backlog(self) -> None:
        """Songs MusicBrainz missed in earlier syncs (before Deezer was asked)."""
        rows = self.db.tracks_needing_deezer(200)
        if not rows:
            return
        self._phase("enriching", len(rows), f"Asking Deezer about {len(rows)} song(s) MusicBrainz doesn't know")
        dz = self.deezer_factory()  # type: ignore[misc]
        found = failures = 0
        tolerance = self.settings.match.duration_tolerance_s
        try:
            for row in rows:
                track = StateDB.row_to_track(row)
                self.progress.update(current=f"{track.artist_display} \u2013 {track.title}")
                got = self._deezer_fields(dz, row, track, tolerance)
                if got is None:
                    failures += 1
                    if failures >= 3:
                        break
                    continue
                failures = 0
                found += got.get("meta_source") == "deezer"
                self.db.update_track(track.spotify_id, **got)
                self._tick()
        finally:
            dz.close()
        self._say(f"Deezer knew {found} of {len(rows)} song(s) MusicBrainz doesn't know", step=False)

    def _enrich_musicbrainz(self) -> None:
        """Album, album artist, track/disc number, year and IDs from
        MusicBrainz (about one request per second, capped per run)."""
        rows = self.db.tracks_needing_musicbrainz(self.settings.sources.musicbrainz_per_run)
        if not rows:
            return
        self._phase("enriching", len(rows),
                    f"Looking up {len(rows)} track(s) on MusicBrainz (about one per second)")
        mb = self.metadata_factory(self.settings)  # type: ignore[misc]
        dz = self.deezer_factory() if self.deezer_factory and self.settings.sources.deezer_fallback else None
        failures = found = from_deezer = 0
        tolerance = self.settings.match.duration_tolerance_s
        try:
            for row in rows:
                track = StateDB.row_to_track(row)
                self.progress.update(current=f"{track.artist_display} \u2013 {track.title}")
                try:
                    m = mb.lookup(track, tolerance)
                except MusicBrainzError as exc:
                    failures += 1
                    log.warning("MusicBrainz lookup failed for %s: %s", track.spotify_id, exc)
                    if failures >= 3:
                        self._say("MusicBrainz is not answering; the rest are looked up next sync",
                                  step=False)
                        break
                    continue
                failures = 0
                fields: dict[str, Any] = {"mb_checked": utcnow()}
                if m is not None:
                    found += 1
                    fields.update(
                        album=m.album or row["album"], track_number=m.track_number,
                        disc_number=m.disc_number, year=m.year, album_artist=m.album_artist,
                        mb_recording_id=m.recording_id, mb_release_id=m.release_id,
                        mb_release_group_id=m.release_group_id,
                        mb_artist_ids=json.dumps(list(m.artist_ids)), mb_cover_url=m.cover_url,
                        meta_source="musicbrainz", enriched=1)
                    if row["status"] == "done" and row["managed"]:
                        fields["retag"] = 1
                elif dz is not None and not track.is_local:
                    got = self._deezer_fields(dz, row, track, tolerance)
                    if got is not None:
                        from_deezer += got.get("meta_source") == "deezer"
                        fields.update(got)
                self.db.update_track(track.spotify_id, **fields)
                self._tick()
        finally:
            mb.close()
            if dz is not None:
                dz.close()
        if from_deezer:
            self._say(f"Deezer filled in {from_deezer} song(s) MusicBrainz didn't know", step=False)
        self._say(f"MusicBrainz knew {found} of {len(rows)} track(s)"
                  + ("; Spotify's pages fill in the rest" if
                     self.settings.sources.metadata_source == "musicbrainz" and found < len(rows) else ""),
                  step=False)

    def refresh_metadata(self) -> dict[str, Any]:
        n = self.db.reset_metadata()
        return {"done": True, "message": f"{n} track(s) will be looked up again on the next sync"}
