"""Configuration, read exclusively from environment variables (or a .env file
loaded by docker compose). No secrets live in code."""

from __future__ import annotations

from plsync import __version__

import os
from dataclasses import dataclass, field
from pathlib import Path


class ConfigError(ValueError):
    """Raised when a required setting is missing or malformed."""


def _str(name: str, default: str | None = None, *, required: bool = False) -> str:
    value = os.environ.get(name)
    if value is None or value == "":
        if required:
            raise ConfigError(f"environment variable {name} is required")
        return default if default is not None else ""
    return value


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from exc


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    lowered = raw.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} must be a boolean, got {raw!r}")


def _list(name: str, default: list[str]) -> list[str]:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return list(default)
    return [part.strip().lower() for part in raw.split(",") if part.strip()]


@dataclass(frozen=True)
class SpotifyConfig:
    # An honest, non-browser UA. Spotify serves browsers a JS-only shell but
    # serves server-rendered pages (with OpenGraph metadata) to other clients;
    # verified 2026-11-07.
    user_agent: str = "plsync/1.0 (self-hosted playlist mirror)"
    timeout_s: float = 20.0
    # The embed endpoint has historically truncated playlists at 100 items.
    embed_truncation_limit: int = 100
    # Allow syncing a list we could not prove complete. Even when true, a
    # partial list never triggers deletions.
    allow_partial: bool = False
    # Optional headless-browser sidecar used when the embed truncates a
    # playlist (e.g. http://browser:8090). Empty = disabled.
    browser_url: str = ""
    browser_timeout_s: float = 300.0
    # Fetch each new track's public page to learn album name / track number.
    enrich_albums: bool = True
    request_delay_s: float = 0.5


@dataclass(frozen=True)
class SlskdConfig:
    base_url: str = "http://slskd:5030"
    api_key: str = ""
    timeout_s: float = 30.0
    search_timeout_s: int = 20
    search_poll_interval_s: float = 2.0
    search_response_limit: int = 100
    download_timeout_s: int = 900
    queue_timeout_s: int = 300
    stall_timeout_s: int = 120
    transfer_poll_interval_s: float = 3.0
    max_candidates: int = 5
    # Network-friendly searching (resolve/pacing.py): at most this many searches
    # per window, a gap between searches, and a cap on queries per song per try.
    searches_per_window: int = 34
    search_window_s: int = 220
    search_gap_s: float = 2.0
    queries_per_song: int = 6
    staging_dir: Path = Path("/staging/complete")
    # Where you open slskd's web UI in your browser (for links in plsync's UI);
    # empty: the same host as plsync, port 5030.
    public_url: str = ""
    # slskd web-UI login. Needed only to push the Soulseek login from the UI:
    # slskd's config endpoints reject API keys (verified on 0.25.1).
    web_user: str = ""
    web_password: str = ""


@dataclass(frozen=True)
class MatchConfig:
    allowed_formats: list[str] = field(default_factory=lambda: ["flac", "mp3"])
    format_order: list[str] = field(default_factory=lambda: ["flac", "wav", "mp3"])
    format_priority: str = "quality_first"  # quality_first | strict
    prefer_lossless: bool = True
    # Hard floors for lossless files (0 = no floor). Unknown values pass the
    # search filter and are verified after download.
    min_bit_depth: int = 0
    min_sample_rate: int = 0
    # Score bonus for hi-res (>16 bit or >48 kHz) so it wins when available.
    prefer_hires: bool = True
    min_mp3_bitrate_kbps: int = 256
    # slskd reports the *average* bitrate of a VBR file; LAME V0 typically
    # averages ~220-260 kbps, so VBR files are accepted from this floor.
    min_vbr_bitrate_kbps: int = 220
    duration_tolerance_s: float = 3.0
    album_mode: bool = True  # songs of one album: try one peer's album folder first
    min_title_score: float = 80.0
    min_artist_score: float = 70.0
    require_free_slot: bool = True
    max_queue_length: int = 10
    fake_check: str = "reject"    # lossless files made from MP3: reject | keep (as lower quality) | off
    acoustid_check: bool = True   # with an AcoustID key: check the audio fingerprint


@dataclass(frozen=True)
class SyncConfig:
    db_path: Path = Path("/data/state.db")
    music_dir: Path = Path("/music")
    library_subdir: str = ""  # files go to music_dir/library_subdir/Artist/Album
    playlists_subdir: str = ""  # .m3u8 files go to music_dir/playlists_subdir
    interval_hours: float = 6.0
    delete_removed: bool = False
    max_removal_fraction: float = 0.30
    max_attempts: int = 5
    retry_base_minutes: float = 30.0
    initial_playlists: list[str] = field(default_factory=list)
    log_retention_runs: int = 60
    weekly_keep: int = 0  # Discover Weekly copies kept in "keep" mode; 0 = all
    min_free_gb: float = 5.0  # downloads pause below this much free space; 0 = no floor
    backup_keep: int = 7  # nightly database backups kept; 0 = no nightly backup


OWNED_SOURCES = ("folder", "navidrome")
OWNED_MATCH_MODES = ("fuzzy", "strict")
OWNED_ACTIONS = ("use_and_review", "use_silently", "always_download")
# Library folder layouts (Phase 2 "archive"): where a downloaded file goes.
LAYOUTS = ("artist_album", "album", "artist", "playlist")
FALLBACK_MODES = ("last_resort", "off")
FAKE_CHECKS = ("reject", "keep", "off")
FORMATS = ("flac", "wav", "mp3")
# quality_first: the best audio wins, the format order breaks ties;
# strict: any file of an earlier format beats any file of a later one.
FORMAT_PRIORITIES = ("quality_first", "strict")
# Where album / track number / year / IDs come from. The Spotify Web API is
# deliberately not used: it needs a developer account and keys.
METADATA_SOURCES = ("musicbrainz", "musicbrainz_only", "spotify")
COVER_SOURCES = ("musicbrainz", "spotify")
DISCOVERY_SIGNALS = ("navidrome-plays", "navidrome-stars", "listenbrainz", "lastfm")
SIMILAR_SOURCES = ("deezer", "listenbrainz", "lastfm")
DISCOVERY_NAMING = ("YYYY-MM-DD · Discovery A", "YYYY Month A")


@dataclass(frozen=True)
class LibraryConfig:
    """Owned-check: is a playlist track already somewhere in the music folder?"""
    owned_check: bool = True
    owned_source: str = "folder"  # folder | navidrome
    owned_match: str = "fuzzy"  # fuzzy | strict
    owned_action: str = "use_and_review"  # use_and_review | use_silently | always_download
    # artist_album: Artist/Album/NN - Title; album: Artist - Album/NN - Title;
    # artist: Artist/Title; playlist: <first playlist>/Artist - Title
    layout: str = "artist_album"


@dataclass(frozen=True)
class QualityConfig:
    """Last-resort lower quality, and upgrading it later.

    When a track still has no acceptable file after ``fallback_after_attempts``
    attempts, the search is repeated with relaxed rules (16-bit/44.1 kHz FLAC,
    MP3 from ``fallback_min_mp3_kbps``, busy peers allowed). A file found that
    way is marked "fallback"; every ``upgrade_interval_hours`` plsync searches
    again with the normal rules and replaces it when something better turns up.
    """
    fallback: str = "last_resort"  # last_resort | off
    fallback_after_attempts: int = 3
    fallback_min_mp3_kbps: int = 320
    upgrade_interval_hours: float = 24.0
    upgrades_per_run: int = 10
    search_variants: bool = True  # retries also try spelling/transliteration variants


@dataclass(frozen=True)
class SourcesConfig:
    """Track metadata. ``musicbrainz``: MusicBrainz first, Spotify's public
    pages for what MusicBrainz doesn't know; ``musicbrainz_only``: never ask
    Spotify for metadata; ``spotify``: Spotify's public pages only."""
    metadata_source: str = "musicbrainz"
    cover_source: str = "musicbrainz"  # preferred cover; the other is the fallback
    musicbrainz_per_run: int = 300    # MusicBrainz allows ~1 request/s
    write_musicbrainz_ids: bool = True
    musicbrainz_url: str = "https://musicbrainz.org"
    listenbrainz_url: str = "https://api.listenbrainz.org"
    listenbrainz_labs_url: str = "https://labs.api.listenbrainz.org"
    user_agent: str = f"plsync/{__version__} (self-hosted playlist sync)"
    deezer_fallback: bool = True  # after a MusicBrainz miss, ask Deezer (no account)


@dataclass(frozen=True)
class RecommendationsConfig:
    """Discovery: suggestions built from what you play and what is in your
    playlists, delivered as a "Discovery" playlist every ``schedule_days``."""
    enabled: bool = False
    signals: tuple[str, ...] = ("navidrome-plays", "navidrome-stars")
    similar_source: str = "deezer"  # deezer needs no account
    blend: float = 0.5           # 0 = only your playlists, 1 = only what you play
    batch_size: int = 20
    schedule_days: float = 14.0
    naming: str = "YYYY-MM-DD · Discovery A"
    candidates_shown: int = 50
    max_per_artist: int = 2
    seed_artists: int = 15
    include_known_artists: bool = True
    release_radar: bool = True    # weekly: new albums by the artists you play most (Deezer)
    radar_artists: int = 30


@dataclass(frozen=True)
class NavidromeConfig:
    base_url: str = "http://navidrome:4533"
    username: str = ""
    password: str = ""
    timeout_s: float = 15.0
    # Phase 8: smart playlists plsync writes, and what stars and ratings do.
    smart_playlists: tuple[str, ...] = ()   # see SMART_PLAYLISTS in sync/smart.py
    heavy_plays: int = 10                  # "played a lot": more plays than this
    keep_loved: bool = True                # 5 stars or starred, in a Discover/weekly list -> "Kept"
    one_star_drop: bool = False            # 1 star on a Discover/weekly song -> left out, file goes
    one_star_block: bool = False           # ... and Discover stops suggesting that artist

    @property
    def enabled(self) -> bool:
        return bool(self.username and self.password)


@dataclass(frozen=True)
class SharingConfig:
    """What slskd shares (vision 9): plsync's hard-link share folder."""
    enabled: bool = False          # off: slskd shares whatever you pointed it at (as before)
    share_discover: bool = True    # songs only in Discover/sister/weekly playlists are shared
    folder: str = ".plsync-share"  # inside the music folder (hard links need the same mount)


@dataclass(frozen=True)
class WebConfig:
    auth_token: str = ""
    host: str = "0.0.0.0"
    port: int = 8080


@dataclass(frozen=True)
class NotifyConfig:
    """Which events send a notification (the channels are in the vault)."""

    scrape_broken: bool = True   # a playlist couldn't be read twice in a row
    login_failed: bool = True    # a stored login stopped working
    disk_low: bool = True        # downloads paused: below the free-space floor
    sync_crashed: bool = True
    backup_failed: bool = True
    weekly_review: bool = True   # Sunday summary of what waits under Review


@dataclass(frozen=True)
class Settings:
    spotify: SpotifyConfig
    slskd: SlskdConfig
    match: MatchConfig
    sync: SyncConfig
    navidrome: NavidromeConfig
    web: WebConfig
    log_level: str = "INFO"
    library: LibraryConfig = field(default_factory=LibraryConfig)
    quality: QualityConfig = field(default_factory=QualityConfig)
    sources: SourcesConfig = field(default_factory=SourcesConfig)
    recommendations: RecommendationsConfig = field(default_factory=RecommendationsConfig)
    notify: NotifyConfig = field(default_factory=NotifyConfig)
    sharing: SharingConfig = field(default_factory=SharingConfig)
    master_key_file: Path = Path("/run/secrets/plsync_master_key")


def _choice(name: str, default: str, choices: tuple[str, ...]) -> str:
    value = _str(name, default).strip().lower()
    if value not in choices:
        raise ConfigError(f"{name} must be one of {', '.join(choices)}, got {value!r}")
    return value


def load_settings() -> Settings:
    """Build Settings from the environment. Raises ConfigError on bad input."""
    allowed = _list("ALLOWED_FORMATS", ["flac", "mp3"])
    unknown = set(allowed) - set(FORMATS)
    if unknown:
        raise ConfigError(
            f"ALLOWED_FORMATS contains unsupported formats {sorted(unknown)}; "
            "supported: flac, wav (converted to FLAC), mp3"
        )
    order = _list("FORMAT_ORDER", list(FORMATS))
    if sorted(order) != sorted(FORMATS):
        raise ConfigError("FORMAT_ORDER must list flac, wav and mp3 once each")
    removal = _float("MAX_REMOVAL_FRACTION", 0.30)
    if not 0.0 <= removal <= 1.0:
        raise ConfigError("MAX_REMOVAL_FRACTION must be between 0 and 1")

    token = _str("WEB_AUTH_TOKEN", required=True)
    if len(token) < 16:
        raise ConfigError("WEB_AUTH_TOKEN must be at least 16 characters")

    initial = [
        p.strip() for p in _str("SPOTIFY_PLAYLISTS", "").split(",") if p.strip()
    ]

    return Settings(
        spotify=SpotifyConfig(
            timeout_s=_float("SPOTIFY_TIMEOUT_S", 20.0),
            embed_truncation_limit=_int("SPOTIFY_EMBED_TRUNCATION_LIMIT", 100),
            allow_partial=_bool("ALLOW_PARTIAL_PLAYLIST", False),
            browser_url=_str("BROWSER_SCRAPER_URL", "").rstrip("/"),
            browser_timeout_s=_float("BROWSER_SCRAPER_TIMEOUT_S", 300.0),
            enrich_albums=_bool("SPOTIFY_ENRICH_ALBUMS", True),
            request_delay_s=_float("SPOTIFY_REQUEST_DELAY_S", 0.5),
        ),
        slskd=SlskdConfig(
            base_url=_str("SLSKD_URL", "http://slskd:5030").rstrip("/"),
            # Your slskd (v4.1: plsync no longer brings one). Both can also be
            # entered in the UI (Settings > Credentials > slskd), which wins.
            api_key=_str("SLSKD_API_KEY", ""),
            search_timeout_s=_int("SLSKD_SEARCH_TIMEOUT_S", 20),
            download_timeout_s=_int("SLSKD_DOWNLOAD_TIMEOUT_S", 900),
            queue_timeout_s=_int("SLSKD_QUEUE_TIMEOUT_S", 300),
            stall_timeout_s=_int("SLSKD_STALL_TIMEOUT_S", 120),
            max_candidates=_int("SLSKD_MAX_CANDIDATES", 5),
            searches_per_window=_int("SLSKD_SEARCHES_PER_WINDOW", 34),
            search_window_s=_int("SLSKD_SEARCH_WINDOW_S", 220),
            search_gap_s=_float("SLSKD_SEARCH_GAP_S", 2.0),
            queries_per_song=_int("SLSKD_QUERIES_PER_SONG", 6),
            staging_dir=Path(_str("STAGING_DIR", "/staging/complete")),
            public_url=_str("SLSKD_PUBLIC_URL", "").rstrip("/"),
            web_user=_str("SLSKD_WEB_USER", ""),
            web_password=_str("SLSKD_WEB_PASSWORD", ""),
        ),
        match=MatchConfig(
            format_order=order,
            format_priority=_choice("FORMAT_PRIORITY", "quality_first", FORMAT_PRIORITIES),
            allowed_formats=allowed,
            prefer_lossless=_bool("PREFER_LOSSLESS", True),
            min_bit_depth=_int("MIN_BIT_DEPTH", 0),
            min_sample_rate=_int("MIN_SAMPLE_RATE", 0),
            prefer_hires=_bool("PREFER_HIRES", True),
            min_mp3_bitrate_kbps=_int("MIN_MP3_BITRATE_KBPS", 256),
            min_vbr_bitrate_kbps=_int("MIN_VBR_BITRATE_KBPS", 220),
            duration_tolerance_s=_float("DURATION_TOLERANCE_S", 3.0),
            min_title_score=_float("MIN_TITLE_SCORE", 80.0),
            min_artist_score=_float("MIN_ARTIST_SCORE", 70.0),
            require_free_slot=_bool("REQUIRE_FREE_SLOT", True),
            max_queue_length=_int("MAX_PEER_QUEUE_LENGTH", 10),
            fake_check=_choice("FAKE_FLAC_CHECK", "reject", FAKE_CHECKS),
            acoustid_check=_bool("ACOUSTID_CHECK", True),
        ),
        sync=SyncConfig(
            db_path=Path(_str("STATE_DB_PATH", "/data/state.db")),
            music_dir=Path(_str("MUSIC_DIR", "/music")),
            library_subdir=_str("LIBRARY_SUBDIR", ""),
            playlists_subdir=_str("PLAYLISTS_SUBDIR", ""),
            interval_hours=_float("SYNC_INTERVAL_HOURS", 6.0),
            delete_removed=_bool("DELETE_REMOVED", False),
            max_removal_fraction=removal,
            max_attempts=_int("MAX_ATTEMPTS", 5),
            retry_base_minutes=_float("RETRY_BASE_MINUTES", 30.0),
            initial_playlists=initial,
            log_retention_runs=_int("LOG_RETENTION_RUNS", 60),
            weekly_keep=_int("WEEKLY_KEEP_WEEKS", 0),
            min_free_gb=_float("MIN_FREE_GB", 5.0),
            backup_keep=_int("BACKUP_KEEP", 7),
        ),
        library=LibraryConfig(
            owned_check=_bool("OWNED_CHECK", True),
            owned_source=_choice("OWNED_SOURCE", "folder", OWNED_SOURCES),
            owned_match=_choice("OWNED_MATCH", "fuzzy", OWNED_MATCH_MODES),
            owned_action=_choice("OWNED_ACTION", "use_and_review", OWNED_ACTIONS),
            layout=_choice("LIBRARY_LAYOUT", "artist_album", LAYOUTS),
        ),
        quality=QualityConfig(
            fallback=_choice("QUALITY_FALLBACK", "last_resort", FALLBACK_MODES),
            fallback_after_attempts=_int("FALLBACK_AFTER_ATTEMPTS", 3),
            fallback_min_mp3_kbps=_int("FALLBACK_MIN_MP3_KBPS", 320),
            upgrade_interval_hours=_float("UPGRADE_INTERVAL_HOURS", 24.0),
            upgrades_per_run=_int("UPGRADES_PER_RUN", 10),
            search_variants=_bool("SEARCH_VARIANTS", True),
        ),
        sources=SourcesConfig(
            metadata_source=_choice("METADATA_SOURCE", "musicbrainz", METADATA_SOURCES),
            cover_source=_choice("COVER_SOURCE", "musicbrainz", COVER_SOURCES),
            musicbrainz_per_run=_int("MUSICBRAINZ_PER_RUN", 300),
            write_musicbrainz_ids=_bool("WRITE_MUSICBRAINZ_IDS", True),
            musicbrainz_url=_str("MUSICBRAINZ_URL", "https://musicbrainz.org").rstrip("/"),
            listenbrainz_url=_str("LISTENBRAINZ_URL", "https://api.listenbrainz.org").rstrip("/"),
            deezer_fallback=_bool("DEEZER_METADATA", True),
            # MusicBrainz asks clients for a way to contact them and throttles
            # anonymous ones harder. Optional; nothing is sent unless you set it.
            user_agent=(f"plsync/{__version__} ( {_str('MUSICBRAINZ_CONTACT', '')} )"
                        if _str("MUSICBRAINZ_CONTACT", "") else f"plsync/{__version__} (self-hosted playlist sync)"),
        ),
        recommendations=RecommendationsConfig(
            enabled=_bool("DISCOVERY_ENABLED", False),
            similar_source=_choice("DISCOVERY_SOURCE", "deezer", SIMILAR_SOURCES),
            batch_size=_int("DISCOVERY_BATCH_SIZE", 20),
            schedule_days=_float("DISCOVERY_SCHEDULE_DAYS", 14.0),
        ),
        sharing=SharingConfig(
            enabled=_bool("SHARE_FOLDER_ENABLED", False),
            share_discover=_bool("SHARE_DISCOVER", True),
            folder=_str("SHARE_FOLDER", ".plsync-share").strip() or ".plsync-share",
        ),
        master_key_file=Path(_str("MASTER_KEY_FILE", "/run/secrets/plsync_master_key")),
        navidrome=NavidromeConfig(
            base_url=_str("NAVIDROME_URL", "http://navidrome:4533").rstrip("/"),
            username=_str("NAVIDROME_USER", ""),
            password=_str("NAVIDROME_PASSWORD", ""),
        ),
        web=WebConfig(
            auth_token=token,
            port=_int("WEB_PORT", 8080),
        ),
        log_level=_str("LOG_LEVEL", "INFO").upper(),
    )
