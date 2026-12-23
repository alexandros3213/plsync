"""Pure functions for building search queries and scoring slskd search
results. No I/O, so everything here is unit-tested directly."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Any

from rapidfuzz import fuzz

from plsync.config import MatchConfig, QualityConfig
from plsync.models import Track

_FEAT_RE = re.compile(
    r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring|with)\s+[^\)\]]*[\)\]]"  # (feat. X) / [ft X]
    r"|\s+-\s+(?:feat\.?|ft\.?|featuring)\s+.*$"                       # - feat. X
    r"|\s+(?:feat\.?|ft\.?|featuring)\s+.*$",                           # feat. X (bare)
    re.IGNORECASE,
)
_REMASTER_RE = re.compile(
    r"\s*[\(\[][^\)\]]*\bremaster(?:ed)?\b[^\)\]]*[\)\]]"   # (2011 Remaster) / [Remastered 2009]
    r"|\s+-\s+(?:\d{4}\s+)?remaster(?:ed)?\b.*$",            # - Remastered 2011 / - 2011 Remaster
    re.IGNORECASE,
)
_VERSION_DASH_RE = re.compile(
    r"\s+-\s+(?:\d{4}\s+)?(?:mono|stereo|single|album)\s+(?:version|mix|edit)\b.*$",
    re.IGNORECASE,
)
_PAREN_RE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
# Unicode-aware: keeps Greek, Cyrillic, CJK etc. letters. (Until v2.1 this was
# [^0-9a-z], which folded non-Latin titles to an empty string.)
_NON_ALNUM_RE = re.compile(r"[\W_]+")

# Words that mark a *different* recording when they appear in a filename but
# not in the Spotify title.
VARIANT_WORDS = (
    "remix", "live", "instrumental", "karaoke", "acapella", "a cappella",
    "cover", "demo", "acoustic", "reprise", "slowed", "sped up", "nightcore",
)

LOSSLESS = {"flac", "wav"}  # WAV is converted to FLAC when installed


def fold(text: str) -> str:
    """Casefold, strip accents, replace punctuation with spaces. Letters of
    every script are kept ("Καλημέρα" -> "καλημερα")."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    no_marks = "".join(c for c in decomposed if not unicodedata.combining(c))
    no_marks = no_marks.replace("&", " and ")
    return _NON_ALNUM_RE.sub(" ", no_marks).strip()


def strip_feat(text: str) -> str:
    return _FEAT_RE.sub("", text).strip()


def strip_remaster(text: str) -> str:
    return _VERSION_DASH_RE.sub("", _REMASTER_RE.sub("", text)).strip()


def clean_title(title: str) -> str:
    """Title without featured artists or remaster/version tags."""
    return strip_remaster(strip_feat(title)) or title


# Greek -> Latin, roughly ELOT 743 / how Greek titles are usually typed on
# Soulseek ("Πολλές Φορές" -> "Polles Fores"). Digraphs first.
_GREEK_DIGRAPHS = (
    ("ου", "ou"), ("αυ", "av"), ("ευ", "ev"), ("ει", "ei"), ("οι", "oi"), ("αι", "ai"),
    ("μπ", "b"), ("ντ", "d"), ("γκ", "g"), ("γγ", "ng"), ("τσ", "ts"), ("τζ", "tz"),
)
_GREEK = dict(zip("αβγδεζηθικλμνξοπρσςτυφχψω",
                  ["a", "v", "g", "d", "e", "z", "i", "th", "i", "k", "l", "m", "n", "x", "o",
                   "p", "r", "s", "s", "t", "y", "f", "ch", "ps", "o"]))


def transliterate(text: str, *, by_sound: bool = True) -> str:
    """Latin spelling of Greek text (other scripts are left as they are).
    ``by_sound`` writes \u03bd\u03c4/\u03bc\u03c0/\u03b3\u03ba as d/b/g ("Lida"); otherwise letter by letter
    ("Linta"). Both spellings are common in Soulseek filenames."""
    base = "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c))
    if not any("\u0370" <= c <= "\u03ff" for c in base):
        return text
    for g, latin in _GREEK_DIGRAPHS:
        if by_sound or g not in ("\u03bc\u03c0", "\u03bd\u03c4", "\u03b3\u03ba", "\u03b3\u03b3"):
            base = base.replace(g, latin)
    return "".join(_GREEK.get(c, c) for c in base)


def spellings(text: str) -> list[str]:
    """``text`` folded, plus its Latin spellings when it is Greek."""
    out = [fold(text)]
    for by_sound in (True, False):
        t = fold(transliterate(text, by_sound=by_sound))
        if t not in out:
            out.append(t)
    return out


def variant_queries(track: Track) -> list[str]:
    """Extra queries tried on retries, after build_queries found nothing:
    transliteration, other artists, the album, and no artist at all."""
    artist = strip_feat(track.primary_artist)
    cleaned = clean_title(track.title)
    bare = _PAREN_RE.sub("", cleaned).strip() or cleaned
    out = [
        f"{transliterate(artist)} {transliterate(bare)}",
        f"{transliterate(artist, by_sound=False)} {transliterate(bare, by_sound=False)}",
        f"{fold(artist)} {transliterate(bare)}",
        f"{transliterate(artist)} {fold(bare)}",
    ]
    for other in track.artists[1:3]:
        out.append(f"{fold(strip_feat(other))} {fold(bare)}")
    if track.album:
        album = fold(_PAREN_RE.sub("", strip_remaster(track.album)).strip() or track.album)
        out.append(f"{fold(artist)} {album}")
        out.append(f"{transliterate(artist)} {transliterate(album)}")
    out.append(fold(bare))
    out.append(transliterate(bare))
    return _dedupe(out, exclude=build_queries(track))


def _dedupe(candidates: list[str], exclude: list[str] | None = None) -> list[str]:
    seen = {fold(q) for q in exclude or []}
    queries: list[str] = []
    for q in candidates:
        q = re.sub(r"\s+", " ", q).strip()
        key = fold(q)
        if q and len(key) >= 3 and key not in seen:
            seen.add(key)
            queries.append(q)
    return queries


def fallback_match(cfg: MatchConfig, quality: QualityConfig) -> MatchConfig:
    """The relaxed rules used as a last resort: CD-quality FLAC, MP3 from
    ``fallback_min_mp3_kbps`` (V0 VBR too), and busy peers with a queue."""
    formats = list(dict.fromkeys([*cfg.allowed_formats, "flac", "wav", "mp3"]))
    return replace(
        cfg,
        allowed_formats=formats,
        min_bit_depth=min(cfg.min_bit_depth, 16),
        min_sample_rate=min(cfg.min_sample_rate, 44100),
        min_mp3_bitrate_kbps=quality.fallback_min_mp3_kbps,
        min_vbr_bitrate_kbps=min(cfg.min_vbr_bitrate_kbps, 220),
        require_free_slot=False,
        max_queue_length=max(cfg.max_queue_length, 50),
    )


def fast_match(cfg: MatchConfig) -> MatchConfig:
    """Fast playlists (v4.1): MP3 320 (or V0) from a peer with a free slot
    first, FLAC only when no such MP3 is there; no spectrum check. Smaller
    files and fewer checks: songs arrive sooner and are upgraded later."""
    return replace(
        cfg,
        allowed_formats=list(dict.fromkeys(["mp3", *cfg.allowed_formats, "flac"])),
        format_order=["mp3", "flac", "wav"],
        format_priority="strict",
        prefer_lossless=False,
        prefer_hires=False,
        min_bit_depth=0,
        min_sample_rate=0,
        min_mp3_bitrate_kbps=320,
        min_vbr_bitrate_kbps=min(cfg.min_vbr_bitrate_kbps, 220),
        require_free_slot=True,
        max_queue_length=min(cfg.max_queue_length, 3),
        fake_check="off",
        acoustid_check=False,
        album_mode=False,
    )


def build_queries(track: Track) -> list[str]:
    """Queries from most to least specific; duplicates removed."""
    artist = strip_feat(track.primary_artist)
    full_title = track.title
    cleaned = clean_title(full_title)
    bare = _PAREN_RE.sub("", cleaned).strip() or cleaned
    candidates = [
        f"{artist} {full_title}",
        f"{artist} {cleaned}",
        f"{fold(artist)} {fold(cleaned)}",
        f"{fold(artist)} {fold(bare)}",
    ]
    # Last resort: title alone (artist names are often only in the folder
    # path, which scoring still checks). Skipped for short, generic titles.
    if len(fold(bare).split()) >= 3 or len(fold(bare)) >= 12:
        candidates.append(fold(bare))
    seen: set[str] = set()
    queries: list[str] = []
    for q in candidates:
        q = re.sub(r"\s+", " ", q).strip()
        key = fold(q)
        if q and key not in seen:
            seen.add(key)
            queries.append(q)
    return queries


def file_extension(filename: str, extension: str | None = None) -> str:
    if extension:
        return extension.lower().lstrip(".")
    base = re.split(r"[\\/]", filename)[-1]
    return base.rsplit(".", 1)[-1].lower() if "." in base else ""


def split_remote_path(filename: str) -> tuple[str, str]:
    """Soulseek paths use backslashes. Returns (parent_dir_name, basename)."""
    parts = [p for p in re.split(r"[\\/]", filename) if p]
    if not parts:
        return "", ""
    return (parts[-2] if len(parts) >= 2 else ""), parts[-1]


@dataclass
class Candidate:
    username: str
    filename: str
    size: int
    extension: str
    bitrate: int | None
    is_vbr: bool
    length_s: int | None
    free_slot: bool
    queue_length: int
    upload_speed: int
    title_score: float
    artist_score: float
    score: float = 0.0
    notes: list[str] = field(default_factory=list)
    bit_depth: int | None = None
    sample_rate: int | None = None


def file_candidate(response: dict[str, Any], file: dict[str, Any]) -> Candidate:
    """A Candidate for any file, as advertised (the manual picker can use a
    file the rules rejected)."""
    def num(key: str) -> int | None:
        v = file.get(key)
        return int(v) if isinstance(v, (int, float)) and v > 0 else None
    filename = str(file.get("filename", ""))
    return Candidate(username=str(response.get("username", "")), filename=filename, size=int(file.get("size") or 0),
                     extension=file_extension(filename, file.get("extension")), bitrate=num("bitRate"),
                     is_vbr=bool(file.get("isVariableBitRate", False)), length_s=num("length"),
                     free_slot=bool(response.get("hasFreeUploadSlot", False)),
                     queue_length=int(response.get("queueLength", 0) or 0),
                     upload_speed=int(response.get("uploadSpeed", 0) or 0), title_score=0.0, artist_score=0.0,
                     bit_depth=num("bitDepth"), sample_rate=num("sampleRate"))


@dataclass
class Rejection:
    filename: str
    reason: str


def evaluate(
    track: Track,
    response: dict[str, Any],
    file: dict[str, Any],
    cfg: MatchConfig,
) -> Candidate | Rejection:
    """Check one file against hard filters; score it if it passes."""
    filename = str(file.get("filename", ""))
    ext = file_extension(filename, file.get("extension"))
    if ext not in cfg.allowed_formats:
        return Rejection(filename, f"format {ext or '?'} not allowed")

    size = file.get("size")
    if not isinstance(size, int) or size <= 0:
        return Rejection(filename, "no advertised size")

    free_slot = bool(response.get("hasFreeUploadSlot", False))
    queue = int(response.get("queueLength", 0) or 0)
    if cfg.require_free_slot and not free_slot:
        return Rejection(filename, "peer has no free upload slot")
    if queue > cfg.max_queue_length:
        return Rejection(filename, f"peer queue {queue} > {cfg.max_queue_length}")

    bitrate = file.get("bitRate")
    bitrate = int(bitrate) if isinstance(bitrate, (int, float)) and bitrate > 0 else None
    is_vbr = bool(file.get("isVariableBitRate", False))
    notes: list[str] = []
    if ext == "mp3":
        if bitrate is None:
            notes.append("bitrate unknown; verified after download")
        elif is_vbr and bitrate < cfg.min_vbr_bitrate_kbps:
            return Rejection(filename, f"VBR avg {bitrate} kbps < {cfg.min_vbr_bitrate_kbps}")
        elif not is_vbr and bitrate < cfg.min_mp3_bitrate_kbps:
            return Rejection(filename, f"{bitrate} kbps < {cfg.min_mp3_bitrate_kbps}")

    def _pos_int(key: str) -> int | None:
        v = file.get(key)
        return int(v) if isinstance(v, (int, float)) and v > 0 else None

    bit_depth = _pos_int("bitDepth")
    sample_rate = _pos_int("sampleRate")
    if ext in LOSSLESS:
        if bit_depth is not None and bit_depth < cfg.min_bit_depth:
            return Rejection(filename, f"{bit_depth}-bit < {cfg.min_bit_depth}-bit")
        if sample_rate is not None and sample_rate < cfg.min_sample_rate:
            return Rejection(filename, f"{sample_rate} Hz < {cfg.min_sample_rate} Hz")
        if bit_depth is None or sample_rate is None:
            notes.append("bit depth/sample rate unknown; verified after download")

    length = file.get("length")
    length = int(length) if isinstance(length, (int, float)) and length > 0 else None
    expected_s = track.duration_ms / 1000
    if length is not None:
        delta = abs(length - expected_s)
        # Soulseek lengths are whole seconds; allow one extra second of rounding.
        if delta > cfg.duration_tolerance_s + 1:
            return Rejection(filename, f"duration off by {delta:.0f}s")
    else:
        notes.append("duration unknown; verified after download")

    folded_path = fold(filename)
    _, basename = split_remote_path(filename)
    folded_base = fold(basename.rsplit(".", 1)[0])
    # Greek titles also match Latin-spelled filenames ("Polles Fores").
    title_score = max(float(fuzz.token_set_ratio(t, folded_base))
                      for t in spellings(clean_title(track.title)))
    artist_score = max(
        float(fuzz.token_set_ratio(a, folded_path))
        for artist in track.artists for a in spellings(artist)
    )
    if title_score < cfg.min_title_score:
        return Rejection(filename, f"title match {title_score:.0f} < {cfg.min_title_score:.0f}")
    if artist_score < cfg.min_artist_score:
        return Rejection(filename, f"artist match {artist_score:.0f} < {cfg.min_artist_score:.0f}")

    folded_title = fold(track.title)
    for word in VARIANT_WORDS:
        if re.search(rf"\b{word}\b", folded_base) and not re.search(rf"\b{word}\b", folded_title):
            return Rejection(filename, f"looks like a {word} version")

    cand = Candidate(
        username=str(response.get("username", "")),
        filename=filename,
        size=size,
        extension=ext,
        bitrate=bitrate,
        is_vbr=is_vbr,
        length_s=length,
        bit_depth=bit_depth,
        sample_rate=sample_rate,
        free_slot=free_slot,
        queue_length=queue,
        upload_speed=int(response.get("uploadSpeed", 0) or 0),
        title_score=title_score,
        artist_score=artist_score,
        notes=notes,
    )
    cand.score = score(cand, expected_s, cfg)
    return cand


def score(c: Candidate, expected_s: float, cfg: MatchConfig) -> float:
    """Higher is better. Roughly 0-100."""
    s = 0.4 * (c.title_score + c.artist_score) / 2  # up to 40
    if c.extension in LOSSLESS:
        s += 25 if cfg.prefer_lossless else 15
        if cfg.prefer_hires:
            # Up to +12: bit depth (24-bit = +6) and sample rate (>=96 kHz = +6).
            if c.bit_depth and c.bit_depth > 16:
                s += 6
            if c.sample_rate and c.sample_rate > 48000:
                s += 6 if c.sample_rate >= 96000 else 3
    else:
        s += 20 * min(c.bitrate or 0, 320) / 320 if c.bitrate else 5
        if not cfg.prefer_lossless:
            s += 5
    if c.length_s is not None:
        tol = cfg.duration_tolerance_s + 1
        s += 15 * max(0.0, 1 - abs(c.length_s - expected_s) / tol)
    if c.free_slot:
        s += 10
    s -= min(c.queue_length, 10)
    s += 10 * min(c.upload_speed / 1_000_000, 1.0)
    s += format_rank_bonus(c.extension, cfg)
    return round(s, 3)


def format_rank_bonus(ext: str, cfg: MatchConfig) -> float:
    """The user's format order. Quality first: a small tie-breaker (FLAC over an
    equal WAV). Strict: big steps, so an earlier format always wins."""
    order = [f for f in cfg.format_order if f in cfg.allowed_formats] or list(cfg.allowed_formats)
    if ext not in order:
        return 0.0
    steps_from_last = len(order) - 1 - order.index(ext)
    return steps_from_last * (1000.0 if cfg.format_priority == "strict" else 1.5)


def alias_track(track: Track, name: str) -> Track | None:
    """The user's own name for a song ("Artist - Title", or just a title) as a
    Track with the same length, so files named that way can match."""
    name = " ".join(str(name).split())
    if not name:
        return None
    if " - " in name:
        artist, title = (x.strip() for x in name.split(" - ", 1))
        if artist and title:
            return replace(track, artists=(artist,), title=title)
    return replace(track, title=name)


def rank_candidates(
    track: Track,
    responses: list[dict[str, Any]],
    cfg: MatchConfig,
    aliases: tuple[Track, ...] | list[Track] = (),
) -> tuple[list[Candidate], list[Rejection]]:
    """Evaluate every file in every response; return accepted candidates
    sorted best-first plus all rejections (for logging). ``aliases`` are the
    user's own names for the song: a file passes if it matches any of them."""
    accepted: dict[tuple[str, str], Candidate] = {}
    rejected: list[Rejection] = []
    for response in responses:
        for file in response.get("files", []) or []:
            result = evaluate(track, response, file, cfg)
            for alias in aliases:
                if not isinstance(result, Rejection):
                    break
                other = evaluate(alias, response, file, cfg)
                if not isinstance(other, Rejection):
                    result = other
            if isinstance(result, Rejection):
                rejected.append(result)
                continue
            key = (result.username, result.filename)
            if key not in accepted or accepted[key].score < result.score:
                accepted[key] = result
    ranked = sorted(accepted.values(), key=lambda c: (-c.score, c.username, c.filename))
    return ranked, rejected


def peer_penalty(stats: dict[str, Any] | None) -> float:
    """Score taken off for a peer that failed before (smoothed: one bad try
    costs little, a habit costs a lot). Up to 25 points."""
    if not stats:
        return 0.0
    bad = sum(int(stats.get(k) or 0) for k in ("transfer", "corrupt", "mismatch", "fake"))
    ok = int(stats.get("ok") or 0)
    return 25.0 * bad / (ok + bad + 3)
