"""Typed, UI-editable settings layered over the environment.

Precedence: value saved in the UI (SQLite ``settings`` table) > environment
(``config.load_settings``) > built-in default. Only settings that can change
without a restart are editable; paths, ports and URLs stay in ``.env``.
``effective()`` is called at the start of every sync, so edits apply on the
next run without restarting the container.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from plsync.config import (
    COVER_SOURCES,
    DISCOVERY_NAMING,
    DISCOVERY_SIGNALS,
    FALLBACK_MODES,
    FORMAT_PRIORITIES,
    FORMATS,
    LAYOUTS,
    FAKE_CHECKS,
    METADATA_SOURCES,
    SIMILAR_SOURCES,
    OWNED_ACTIONS,
    OWNED_MATCH_MODES,
    OWNED_SOURCES,
    Settings,
)
from plsync.sync.db import StateDB


class SettingsError(ValueError):
    pass


@dataclass(frozen=True)
class SettingDef:
    key: str  # "<section>.<field>" where section is a Settings attribute
    group: str
    label: str
    type: str  # bool | int | float | choice | multi
    help: str = ""
    choices: tuple[Any, ...] = ()
    min: float | None = None
    max: float | None = None
    planned: str | None = None  # set for skeleton entries not built yet
    labels: tuple[str, ...] = ()  # human labels for ``choices``, same order

    @property
    def section(self) -> str:
        return self.key.split(".", 1)[0]

    @property
    def field(self) -> str:
        return self.key.split(".", 1)[1]


GROUPS = (
    ("library", "Library", "Your music folder: what plsync finds there and where downloads go."),
    ("matching", "Quality & matching", "Which Soulseek files are good enough."),
    ("quality", "Not found & lower quality",
     "What happens when a song can't be found at the quality above."),
    ("sync", "Sync", "Schedule, retries and safety rules."),
    ("sources", "Metadata", "Where album, track number, year and covers come from. The Spotify "
                            "Web API is never used."),
    ("recommendations", "Discover", "Suggestions of new songs, delivered as a playlist."),
    ("navidrome", "Navidrome", "Smart playlists plsync keeps up to date in Navidrome, and what your "
                               "stars and ratings there tell plsync."),
    ("sharing", "Sharing on Soulseek", "What other Soulseek users can download from you. plsync keeps a "
                                       "share folder of hard links (no extra space) that slskd shares."),
    ("soulseek", "Soulseek (advanced)", "Timeouts and limits for searches and downloads."),
    ("notifications", "Notifications", "Messages to your phone (ntfy, Discord or Telegram) when "
                                       "something needs you. Set up the channels below."),
)

DEFS: tuple[SettingDef, ...] = (
    # -- library ---------------------------------------------------------------
    SettingDef("library.owned_check", "library", "Look for songs you already have", "bool",
               "Before downloading, look for each song in the music folder and use your file."),
    SettingDef("library.owned_source", "library", "Where to look", "choice",
               "The folder scan reads the music folder itself; Navidrome asks its search "
               "(needs the Navidrome login).", OWNED_SOURCES,
               labels=("Music folder (scan)", "Navidrome search")),
    SettingDef("library.owned_match", "library", "How close is a match", "choice",
               "Both need the same length. A file hash can't identify a Spotify song, so it "
               "isn't offered.", OWNED_MATCH_MODES,
               labels=("Fuzzy: tolerate spelling and “feat.” differences", "Strict: same title and artist")),
    SettingDef("library.owned_action", "library", "When you already have a song", "choice",
               "", OWNED_ACTIONS,
               labels=("Use my file and ask me to confirm", "Use my file, don't ask",
                       "Always download anyway")),
    SettingDef("library.layout", "library", "Folder layout for downloads", "choice",
               "Changing it moves downloaded files on the next sync; your own files never move. "
               "Playlist files (.m3u8) are written in every layout. Discovery songs always go "
               "to Discovery/<batch>/. One folder per playlist is highly not recommended: a song "
               "in two playlists sits in the first one's folder only, and removing or renaming a "
               "playlist moves its songs.", LAYOUTS,
               labels=("Artist / Album / 01 - Title", "Artist - Album / 01 - Title",
                       "Artist / Title", "One folder per playlist (highly not recommended)")),
    # -- matching --------------------------------------------------------------
    SettingDef("match.album_mode", "matching", "Get songs of one album from one person", "bool",
               "When 2 or more wanted songs share an album, search for the album once and take them from the "
               "same folder: one consistent release, fewer searches. Songs not in that folder are searched one by one."),
    SettingDef("match.allowed_formats", "matching", "Formats to download", "multi",
               "FLAC only gives a lossless-only library. WAV files are converted to FLAC "
               "(same audio, half the size, proper tags and covers).", FORMATS,
               labels=("FLAC", "WAV (saved as FLAC)", "MP3")),
    SettingDef("match.format_order", "matching", "Format order", "order",
               "Which format you prefer when several are available.", FORMATS,
               labels=("FLAC", "WAV", "MP3")),
    SettingDef("match.format_priority", "matching", "How strict is the order", "choice",
               "", FORMAT_PRIORITIES,
               labels=("Quality first (order breaks ties)", "Strict (earlier format always wins)")),
    SettingDef("match.prefer_lossless", "matching", "Prefer lossless", "bool"),
    SettingDef("match.prefer_hires", "matching", "Prefer hi-res", "bool",
               "Ranks 24-bit and >48 kHz files above CD quality when both exist."),
    SettingDef("match.min_bit_depth", "matching", "Minimum bit depth (FLAC)", "choice",
               "", (0, 16, 24), labels=("Any", "16-bit (CD)", "24-bit (hi-res)")),
    SettingDef("match.min_sample_rate", "matching", "Minimum sample rate (FLAC)", "choice",
               "", (0, 44100, 48000, 88200, 96000, 176400, 192000),
               labels=("Any", "44.1 kHz (CD)", "48 kHz", "88.2 kHz", "96 kHz", "176.4 kHz", "192 kHz")),
    SettingDef("match.min_mp3_bitrate_kbps", "matching", "Minimum MP3 bitrate (kbps)", "int",
               "", (), 128, 320),
    SettingDef("match.duration_tolerance_s", "matching", "Length tolerance (seconds)", "float",
               "How far a file's length may differ from Spotify's. Also used for songs you "
               "already have.", (), 1, 15),
    SettingDef("match.min_title_score", "matching", "Title similarity needed (0-100)", "float",
               "Compared with the file name.", (), 0, 100),
    SettingDef("match.min_artist_score", "matching", "Artist similarity needed (0-100)", "float",
               "Compared with the file's folder path.", (), 0, 100),
    SettingDef("match.require_free_slot", "matching", "Only peers with a free upload slot", "bool",
               "Faster downloads; the last resort below ignores it."),
    SettingDef("match.max_queue_length", "matching", "Longest peer queue to accept", "int",
               "", (), 0, 1000),
    SettingDef("match.fake_check", "matching", "Lossless files made from MP3 (fake FLAC)", "choice",
               "After download, the spectrum is checked: an MP3 converted to FLAC has a hard edge where "
               "the sound stops (around 16–20 kHz). A real CD rip goes up to 22 kHz.", FAKE_CHECKS,
               labels=("Reject and try another file", "Keep as lower quality (replaced later)", "Don't check")),
    SettingDef("match.acoustid_check", "matching", "Check the recording with AcoustID", "bool",
               "With an AcoustID key (Credentials), the audio fingerprint is compared with MusicBrainz: "
               "a different recording with the same name waits under Review. Only a fingerprint, "
               "not the audio, is sent to AcoustID."),
    # -- not found / lower quality ---------------------------------------------
    SettingDef("quality.search_variants", "quality", "Retry with spelling variants", "bool",
               "From the second attempt on, also search Greek titles in Latin letters, without "
               "“feat.”/version words, by other credited artists and by album."),
    SettingDef("quality.fallback", "quality", "Lower quality as a last resort", "choice",
               "Accepts CD-quality FLAC or a high-bitrate MP3, from busy peers too. Such files "
               "are marked and replaced automatically when a better one turns up.",
               FALLBACK_MODES, labels=("Yes, after the attempts below", "Never")),
    SettingDef("quality.fallback_after_attempts", "quality", "Use the last resort from attempt",
               "int", "", (), 1, 50),
    SettingDef("quality.fallback_min_mp3_kbps", "quality", "Last-resort MP3 minimum", "choice",
               "VBR V0 files are accepted from 220 kbps average.", (192, 256, 320),
               labels=("192 kbps", "256 kbps", "320 kbps")),
    SettingDef("quality.upgrade_interval_hours", "quality", "Look for a better version every (hours)",
               "float", "", (), 1, 720),
    SettingDef("quality.upgrades_per_run", "quality", "Upgrade searches per sync", "int",
               "Limits how long one sync spends on upgrades.", (), 0, 200),
    # -- sync ------------------------------------------------------------------
    SettingDef("sync.interval_hours", "sync", "Sync every (hours)", "float", "", (), 0.25, 168),
    SettingDef("sync.max_attempts", "sync", "Attempts per song before giving up", "int",
               "You can always retry by hand under Review.", (), 1, 50),
    SettingDef("sync.retry_base_minutes", "sync", "First retry after (minutes)", "float",
               "Doubles after every failed attempt, up to 7 days.", (), 1, 10080),
    SettingDef("sync.delete_removed", "sync", "Delete files of songs removed from playlists", "bool",
               "Only files plsync downloaded; your own files are never deleted."),
    SettingDef("sync.max_removal_fraction", "sync", "Safety stop for big removals (0-1)", "float",
               "If a playlist would lose more than this share at once, nothing is changed "
               "(a broken scrape looks like that). Use “Force sync” to accept once.", (), 0, 1),
    SettingDef("sync.log_retention_runs", "sync", "Runs kept in the logs", "int", "", (), 5, 1000),
    SettingDef("sync.min_free_gb", "sync", "Keep at least this much disk free (GB)", "float",
               "Downloads pause (and you get a notification) when the music or download folder has "
               "less free space. 0 turns it off.", (), 0, 10000),
    SettingDef("sync.backup_keep", "sync", "Nightly database backups to keep", "int",
               "A copy of plsync's database every night at 03:30 UTC in data/worker/backups. "
               "0 turns the nightly copy off.", (), 0, 60),
    SettingDef("spotify.allow_partial", "sync", "Sync playlists that can't be read completely", "bool",
               "Adds the songs that could be read; nothing is ever removed then."),
    SettingDef("spotify.request_delay_s", "sync", "Pause between Spotify page requests (s)", "float",
               "", (), 0, 10),
    # -- metadata ----------------------------------------------------------------
    SettingDef("sources.metadata_source", "sources", "Metadata source", "choice",
               "MusicBrainz is an open music database (no account). Songs it doesn't know "
               "(common for Greek and very new releases) get Spotify's public page data when "
               "allowed. Titles and artists always stay as on Spotify.", METADATA_SOURCES,
               labels=("MusicBrainz, Spotify's pages as fallback (recommended)",
                       "MusicBrainz only", "Spotify's public pages only")),
    SettingDef("sources.cover_source", "sources", "Preferred cover", "choice",
               "The other one is used when the preferred one has no cover.", COVER_SOURCES,
               labels=("Cover Art Archive (MusicBrainz)", "Spotify")),
    SettingDef("sources.write_musicbrainz_ids", "sources", "Write MusicBrainz IDs into tags", "bool",
               "Navidrome uses them to group albums; scrobblers to identify songs."),
    SettingDef("sources.musicbrainz_per_run", "sources", "MusicBrainz look-ups per sync", "int",
               "MusicBrainz allows about one per second; the rest wait for the next sync.",
               (), 0, 5000),
    SettingDef("sources.deezer_fallback", "sources", "Ask Deezer when MusicBrainz doesn't know a song", "bool",
               "Deezer's public catalogue (no account) often has Greek and very new releases: album, "
               "track number and year."),
    SettingDef("spotify.enrich_albums", "sources", "Use Spotify's track pages", "bool",
               "For album names and covers MusicBrainz doesn't have."),
    # -- discover ----------------------------------------------------------------
    SettingDef("recommendations.enabled", "recommendations", "Create Discovery playlists automatically",
               "bool", "Off: suggestions are only made when you ask on the Discover page."),
    SettingDef("recommendations.schedule_days", "recommendations", "Every (days)", "float",
               "", (), 1, 90),
    SettingDef("recommendations.batch_size", "recommendations", "Songs per Discovery playlist", "int",
               "", (), 1, 200),
    SettingDef("recommendations.naming", "recommendations", "Playlist name", "choice",
               "The date form sorts and never collides; the month form can be ambiguous.",
               DISCOVERY_NAMING, labels=("2026-06-03 · Discovery A", "2026 June A")),
    SettingDef("recommendations.signals", "recommendations", "Learn from", "multi",
               "ListenBrainz and Last.fm need your account under Credentials.", DISCOVERY_SIGNALS,
               labels=("Navidrome play counts", "Navidrome stars", "ListenBrainz", "Last.fm")),
    SettingDef("navidrome.smart_playlists", "navidrome", "Smart playlists", "multi",
               "Written next to plsync's playlist files; Navidrome fills them itself and keeps them current.",
               ("unplayed_discoveries", "upgraded", "heavy_rotation"),
               labels=("Unplayed discoveries", "Upgraded to lossless", "Played a lot, in no playlist")),
    SettingDef("navidrome.heavy_plays", "navidrome", "“Played a lot” means more plays than", "int",
               "", (), 1, 1000),
    SettingDef("navidrome.keep_loved", "navidrome", "Keep what you love", "bool",
               "A Discover or weekly song you star or rate 5★ is copied into a permanent “Kept” playlist, "
               "and its artist counts more for Discover."),
    SettingDef("navidrome.one_star_drop", "navidrome", "1★ drops a song", "bool",
               "A Discover or weekly song you rate 1★ is left out of its playlist and Discover won't "
               "suggest it again. Its file then follows the usual removal rules."),
    SettingDef("navidrome.one_star_block", "navidrome", "1★ also blocks the artist", "bool",
               "With the rule above: Discover stops suggesting that artist (undo under Discover → Never suggest)."),
    SettingDef("recommendations.blend", "recommendations", "Playlists ↔ what you play", "float",
               "0 = only your Spotify playlists, 1 = only what you play, 0.5 = both equally.",
               (), 0, 1),
    SettingDef("recommendations.similar_source", "recommendations", "Find similar artists with",
               "choice", "Deezer needs no account. ListenBrainz needs a user token for song "
               "popularity; Last.fm an API key.", SIMILAR_SOURCES,
               labels=("Deezer (no account)", "ListenBrainz", "Last.fm")),
    SettingDef("recommendations.include_known_artists", "recommendations",
               "Also suggest more songs by artists you like", "bool"),
    SettingDef("recommendations.max_per_artist", "recommendations", "At most per artist", "int",
               "", (), 1, 10),
    SettingDef("recommendations.seed_artists", "recommendations", "Artists to start from", "int",
               "More gives more variety but takes longer.", (), 1, 100),
    SettingDef("recommendations.candidates_shown", "recommendations", "Suggestions to keep", "int",
               "", (), 1, 500),
    SettingDef("recommendations.release_radar", "recommendations", "Release Radar",
               "bool", "Every Friday, look for new albums and singles by the artists you play most (Deezer)."),
    SettingDef("recommendations.radar_artists", "recommendations", "Artists Release Radar checks", "int",
               "Your most-played artists first, then the artists of your playlists.", (), 1, 200),
    SettingDef("sync.weekly_keep", "recommendations", "Discover Weekly copies to keep", "int",
               "For weekly playlists set to “Keep each week”. 0 keeps every week. Older copies are "
               "removed; their files are deleted unless starred in Navidrome, in another playlist, "
               "or your own.", (), 0, 520),
    # -- sharing (vision 9) -------------------------------------------------------
    SettingDef("sharing.enabled", "sharing", "Use plsync's share folder", "bool",
               "Point slskd's shared folder at <music>/.plsync-share (see the slskd guide). plsync keeps it "
               "a mirror of your music folder minus what you hide."),
    SettingDef("sharing.share_discover", "sharing", "Share Discover playlists", "bool",
               "Off: songs that are only in Discover, sister-mix or weekly playlists stay off Soulseek. Songs "
               "you kept or also have in your own playlists are still shared."),
    # -- soulseek (advanced) ------------------------------------------------------
    SettingDef("slskd.search_timeout_s", "soulseek", "Search time (s)", "int",
               "Longer finds more peers.", (), 5, 120),
    SettingDef("slskd.max_candidates", "soulseek", "Files to try per song", "int", "", (), 1, 20),
    SettingDef("slskd.searches_per_window", "soulseek", "Searches allowed per window", "int",
               "Be kind to the network: the Soulseek server bans clients that search too fast "
               "(34 per 220 s is a known safe rate).", (), 1, 100),
    SettingDef("slskd.search_window_s", "soulseek", "Search window (s)", "int", "", (), 30, 3600),
    SettingDef("slskd.search_gap_s", "soulseek", "Pause between searches (s)", "float",
               "", (), 0, 60),
    SettingDef("slskd.queries_per_song", "soulseek", "Search phrasings per song per try", "int",
               "Songs that find nothing stop after this many phrasings and are tried again later.",
               (), 1, 15),
    SettingDef("slskd.queue_timeout_s", "soulseek", "Give up on a queued download after (s)", "int",
               "", (), 30, 7200),
    SettingDef("slskd.stall_timeout_s", "soulseek", "Give up on a stalled download after (s)", "int",
               "", (), 30, 3600),
    SettingDef("slskd.download_timeout_s", "soulseek", "Longest download (s)", "int", "", (), 60, 14400),
    # -- notifications -------------------------------------------------------------
    SettingDef("notify.scrape_broken", "notifications", "A playlist can't be read", "bool",
               "After two syncs in a row (Spotify may have changed its pages)."),
    SettingDef("notify.login_failed", "notifications", "A login stops working", "bool",
               "Soulseek, Navidrome, ListenBrainz or Last.fm."),
    SettingDef("notify.disk_low", "notifications", "The disk is nearly full", "bool"),
    SettingDef("notify.sync_crashed", "notifications", "A sync stops with an error", "bool"),
    SettingDef("notify.backup_failed", "notifications", "The nightly backup fails", "bool"),
    SettingDef("notify.weekly_review", "notifications", "Weekly Review summary", "bool",
               "Sundays: how many songs wait for you under Review."),
)

DEFS_BY_KEY = {d.key: d for d in DEFS}
PLANNED_DEFAULTS: dict[str, Any] = {}


def coerce(d: SettingDef, value: Any) -> Any:
    """Validate and normalise one value. Raises SettingsError."""
    try:
        if d.type == "bool":
            if isinstance(value, bool):
                out: Any = value
            elif isinstance(value, str) and value.lower() in {"true", "false"}:
                out = value.lower() == "true"
            else:
                raise ValueError("expected true or false")
        elif d.type == "int":
            if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
                raise ValueError("expected a whole number")
            out = int(value)
        elif d.type == "float":
            if isinstance(value, bool):
                raise ValueError("expected a number")
            out = float(value)
        elif d.type == "choice":
            matches = [c for c in d.choices if c == value or str(c) == str(value)]
            if not matches:
                raise ValueError(f"expected one of {', '.join(map(str, d.choices))}")
            out = matches[0]
        elif d.type == "order":
            if not isinstance(value, (list, tuple)) or sorted(map(str, value)) != sorted(map(str, d.choices)):
                raise ValueError(f"list each of {', '.join(map(str, d.choices))} once")
            out = list(value)
        elif d.type == "multi":
            if not isinstance(value, (list, tuple)) or not value:
                raise ValueError("choose at least one option")
            bad = [v for v in value if v not in d.choices]
            if bad:
                raise ValueError(f"unknown option(s) {bad}")
            out = [c for c in d.choices if c in value]  # canonical order, no dupes
        else:  # pragma: no cover
            raise ValueError(f"unknown type {d.type}")
    except (TypeError, ValueError) as exc:
        raise SettingsError(f"{d.label}: {exc}") from exc
    if d.type in {"int", "float"}:
        if d.min is not None and out < d.min:
            raise SettingsError(f"{d.label}: must be at least {d.min:g}")
        if d.max is not None and out > d.max:
            raise SettingsError(f"{d.label}: must be at most {d.max:g}")
    return out


def apply_overrides(base: Settings, overrides: dict[str, Any]) -> Settings:
    """Pure: return ``base`` with every known, buildable override applied.
    Unknown or invalid stored values are ignored (they can't break a sync)."""
    sections: dict[str, dict[str, Any]] = {}
    for key, raw in overrides.items():
        d = DEFS_BY_KEY.get(key)
        if d is None or d.planned:
            continue
        try:
            sections.setdefault(d.section, {})[d.field] = coerce(d, raw)
        except SettingsError:
            continue
    out = base
    for section, fields in sections.items():
        out = replace(out, **{section: replace(getattr(out, section), **fields)})
    return out


class SettingsStore:
    def __init__(self, db: StateDB, base: Settings, vault: Any | None = None) -> None:
        self.db = db
        self.base = base
        self.vault = vault

    def effective(self) -> Settings:
        settings = apply_overrides(self.base, self.db.settings_overrides())
        if self.vault is not None:
            user = self.vault.get("navidrome.username")
            password = self.vault.get("navidrome.password")
            if user and password:
                settings = replace(settings, navidrome=replace(
                    settings.navidrome, username=user, password=password))
        return settings

    def _current(self, d: SettingDef, effective: Settings, overrides: dict[str, Any]) -> Any:
        if d.planned:
            return overrides.get(d.key, PLANNED_DEFAULTS.get(d.key))
        return getattr(getattr(effective, d.section), d.field)

    def describe(self) -> dict[str, Any]:
        """Schema + current values for the Settings tab."""
        effective = apply_overrides(self.base, self.db.settings_overrides())
        overrides = self.db.settings_overrides()
        groups = []
        for gid, title, blurb in GROUPS:
            items = []
            for d in DEFS:
                if d.group != gid:
                    continue
                value = self._current(d, effective, overrides)
                items.append({
                    "key": d.key, "label": d.label, "type": d.type, "help": d.help,
                    "choices": list(d.choices), "labels": list(d.labels), "min": d.min, "max": d.max,
                    "planned": d.planned,
                    "value": list(value) if isinstance(value, (list, tuple)) else value,
                    "overridden": d.key in overrides,
                })
            groups.append({"id": gid, "title": title, "blurb": blurb, "items": items})
        return {"groups": groups}

    def update(self, values: dict[str, Any]) -> dict[str, Any]:
        """Validate everything first, then save. ``None`` resets a key to the
        environment/default value. Returns the saved (coerced) values."""
        cleaned: dict[str, Any] = {}
        errors: list[str] = []
        for key, value in values.items():
            d = DEFS_BY_KEY.get(key)
            if d is None:
                errors.append(f"unknown setting {key!r}")
                continue
            if d.planned:
                errors.append(f"{d.label} is planned for {d.planned} and can't be changed yet")
                continue
            if value is None:
                cleaned[key] = None
                continue
            try:
                cleaned[key] = coerce(d, value)
            except SettingsError as exc:
                errors.append(str(exc))
        if errors:
            raise SettingsError("; ".join(errors))
        for key, value in cleaned.items():
            if value is None:
                self.db.delete_setting(key)
            else:
                self.db.set_setting(key, value)
        return cleaned
