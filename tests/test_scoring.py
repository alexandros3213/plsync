from __future__ import annotations

import json
from dataclasses import replace

import pytest

from conftest import FIXTURES
from plsync.config import MatchConfig
from plsync.models import Track
from plsync.resolve.scoring import (
    Candidate,
    Rejection,
    build_queries,
    clean_title,
    evaluate,
    file_extension,
    fold,
    rank_candidates,
    split_remote_path,
    strip_feat,
)

RESPONSES = json.loads((FIXTURES / "slskd_responses.json").read_text(encoding="utf-8"))


def by_user(name: str) -> dict:
    return next(r for r in RESPONSES if r["username"] == name)


# ------------------------------------------------------------ text cleanup

@pytest.mark.parametrize("raw,expected", [
    ("Song (feat. Someone)", "Song"),
    ("Song [ft. A & B]", "Song"),
    ("Song (with Justin Bieber)", "Song"),
    ("Song - feat. X", "Song"),
    ("Song feat. X", "Song"),
    ("Song", "Song"),
])
def test_strip_feat(raw: str, expected: str) -> None:
    assert strip_feat(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("Here Comes The Sun - Remastered 2009", "Here Comes The Sun"),
    ("Here Comes The Sun - 2019 Remaster", "Here Comes The Sun"),
    ("Song (2011 Remaster)", "Song"),
    ("Song [Remastered]", "Song"),
    ("Song - Mono Version", "Song"),
    ("Song (feat. X) - Remastered", "Song"),
    ("Live Forever", "Live Forever"),
])
def test_clean_title(raw: str, expected: str) -> None:
    assert clean_title(raw) == expected


def test_fold_strips_accents_and_punctuation() -> None:
    assert fold("Beyoncé – Déjà Vu!") == "beyonce deja vu"
    assert fold("AC/DC") == "ac dc"
    assert fold("Simon & Garfunkel") == "simon and garfunkel"


def test_build_queries_are_ordered_and_unique() -> None:
    t = Track("4uLU6hMCjMI75M1A2tKUQC", ("Daft Punk", "Pharrell Williams"),
              "Get Lucky (feat. Pharrell Williams) - Radio Edit", None, 248000, 0)
    qs = build_queries(t)
    assert qs[0] == "Daft Punk Get Lucky (feat. Pharrell Williams) - Radio Edit"
    assert "Daft Punk Get Lucky - Radio Edit" in qs
    assert len({fold(q) for q in qs}) == len(qs)
    assert all("feat" not in q.lower() for q in qs[1:])


def test_build_queries_simple_title_dedupes() -> None:
    t = Track("4uLU6hMCjMI75M1A2tKUQC", ("Adele",), "Hello", None, 295000, 0)
    assert build_queries(t) == ["Adele Hello"]


def test_file_helpers() -> None:
    assert file_extension("a\\b\\c.FLAC") == "flac"
    assert file_extension("a\\b\\c", ".mp3") == "mp3"
    assert split_remote_path("@@x\\Artist\\Album\\01 - T.flac") == ("Album", "01 - T.flac")
    assert split_remote_path("T.flac") == ("", "T.flac")


# ------------------------------------------------------------ evaluation

def test_good_flac_accepted(track: Track) -> None:
    r = by_user("flacfan")
    result = evaluate(track, r, r["files"][0], MatchConfig())
    assert isinstance(result, Candidate)
    assert result.title_score >= 95 and result.artist_score >= 95


@pytest.mark.parametrize("user,reason", [
    ("lofi", "kbps"),
    ("extended", "duration"),
    ("remixer", "remix"),
    ("busy", "free upload slot"),
    ("wrongsong", "title match"),
])
def test_bad_candidates_rejected(track: Track, user: str, reason: str) -> None:
    r = by_user(user)
    result = evaluate(track, r, r["files"][0], MatchConfig())
    assert isinstance(result, Rejection), result
    assert reason in result.reason


def test_non_audio_rejected_by_format(track: Track) -> None:
    r = by_user("flacfan")
    result = evaluate(track, r, r["files"][1], MatchConfig())
    assert isinstance(result, Rejection) and "format" in result.reason


def test_mp3_only_config_rejects_flac(track: Track) -> None:
    r = by_user("flacfan")
    result = evaluate(track, r, r["files"][0], MatchConfig(allowed_formats=["mp3"]))
    assert isinstance(result, Rejection)


def test_vbr_v0_accepted_but_low_vbr_rejected(track: Track) -> None:
    resp = {"username": "v", "hasFreeUploadSlot": True, "queueLength": 0, "uploadSpeed": 1}
    f = {"filename": "Rick Astley\\Never Gonna Give You Up.mp3", "size": 7_000_000,
         "bitRate": 245, "isVariableBitRate": True, "length": 213}
    assert isinstance(evaluate(track, resp, f, MatchConfig()), Candidate)
    assert isinstance(evaluate(track, resp, {**f, "bitRate": 190}, MatchConfig()), Rejection)
    # the same 245 kbps as CBR is below the 256 floor
    assert isinstance(evaluate(track, resp, {**f, "isVariableBitRate": False}, MatchConfig()), Rejection)


def test_duration_boundary(track: Track) -> None:
    resp = {"username": "v", "hasFreeUploadSlot": True, "queueLength": 0}
    f = {"filename": "Rick Astley\\Never Gonna Give You Up.flac", "size": 1}
    expected = track.duration_ms / 1000  # 213.573
    assert isinstance(evaluate(track, resp, {**f, "length": 217}, MatchConfig()), Candidate)
    assert isinstance(evaluate(track, resp, {**f, "length": round(expected) + 5}, MatchConfig()), Rejection)


def test_unknown_length_allowed_with_note(track: Track) -> None:
    resp = {"username": "v", "hasFreeUploadSlot": True, "queueLength": 0}
    f = {"filename": "Rick Astley\\Never Gonna Give You Up.flac", "size": 1}
    result = evaluate(track, resp, f, MatchConfig())
    assert isinstance(result, Candidate) and any("duration unknown" in n for n in result.notes)


def test_live_title_allows_live_file() -> None:
    t = Track("4uLU6hMCjMI75M1A2tKUQC", ("Nirvana",), "Lake of Fire - Live", None, 175000, 0)
    resp = {"username": "v", "hasFreeUploadSlot": True, "queueLength": 0}
    f = {"filename": "Nirvana\\Unplugged\\Lake of Fire (Live).flac", "size": 1, "length": 175}
    assert isinstance(evaluate(t, resp, f, MatchConfig()), Candidate)


def test_featured_artist_match_counts() -> None:
    t = Track("4uLU6hMCjMI75M1A2tKUQC", ("Billie Eilish", "Justin Bieber"),
              "bad guy (with Justin Bieber)", None, 194840, 0)
    resp = {"username": "v", "hasFreeUploadSlot": True, "queueLength": 0}
    f = {"filename": "Justin Bieber\\Singles\\bad guy.mp3", "size": 1, "bitRate": 320, "length": 195}
    assert isinstance(evaluate(t, resp, f, MatchConfig()), Candidate)


# ------------------------------------------------------------ ranking

def test_rank_prefers_flac_then_mp3(track: Track) -> None:
    ranked, rejected = rank_candidates(track, RESPONSES, MatchConfig())
    assert [c.username for c in ranked] == ["flacfan", "mp3peer"]
    assert len(rejected) == 6


def test_rank_prefers_mp3_when_lossless_not_preferred(track: Track) -> None:
    cfg = MatchConfig(prefer_lossless=False)
    # make both peers equally fast so only format/bitrate decides
    responses = [replace_speed(r, 1_000_000) for r in RESPONSES]
    ranked, _ = rank_candidates(track, responses, cfg)
    assert ranked[0].username == "mp3peer"


def replace_speed(r: dict, speed: int) -> dict:
    return {**r, "uploadSpeed": speed}


def test_rank_is_deterministic(track: Track) -> None:
    a, _ = rank_candidates(track, RESPONSES, MatchConfig())
    b, _ = rank_candidates(track, list(reversed(RESPONSES)), MatchConfig())
    assert [(c.username, c.filename) for c in a] == [(c.username, c.filename) for c in b]


def test_rank_empty() -> None:
    t = Track("4uLU6hMCjMI75M1A2tKUQC", ("X",), "Y", None, 1000, 0)
    assert rank_candidates(t, [], MatchConfig()) == ([], [])


def test_track_fixture_unchanged(track: Track) -> None:
    # guard: tests above rely on this duration
    assert replace(track).duration_ms == 213573


# ------------------------------------------------------------ hi-res rules

def test_flac_floors_reject_and_hires_scores_higher(track: Track) -> None:
    r = by_user("flacfan")
    base = r["files"][0]
    assert base["extension"] == "flac"
    cfg = MatchConfig(allowed_formats=["flac"], min_bit_depth=24, min_sample_rate=96000)
    low = evaluate(track, r, {**base, "bitDepth": 16, "sampleRate": 44100}, cfg)
    assert isinstance(low, Rejection) and "bit" in low.reason
    low_sr = evaluate(track, r, {**base, "bitDepth": 24, "sampleRate": 48000}, cfg)
    assert isinstance(low_sr, Rejection) and "Hz" in low_sr.reason

    cfg = MatchConfig(allowed_formats=["flac"], min_bit_depth=16, min_sample_rate=44100)
    cd = evaluate(track, r, {**base, "bitDepth": 16, "sampleRate": 44100}, cfg)
    hi = evaluate(track, r, {**base, "bitDepth": 24, "sampleRate": 96000}, cfg)
    assert isinstance(cd, Candidate) and isinstance(hi, Candidate)
    assert hi.score > cd.score
    off = replace(cfg, prefer_hires=False)
    assert evaluate(track, r, {**base, "bitDepth": 24, "sampleRate": 96000}, off).score == \
        evaluate(track, r, {**base, "bitDepth": 16, "sampleRate": 44100}, off).score


def test_parse_browser_payload() -> None:
    from plsync.ingest.spotify import parse_browser_payload
    name, tracks, total, skipped = parse_browser_payload({
        "name": "Mix", "total": 3, "skipped": 1,
        "tracks": [
            {"spotify_id": "a" * 22, "title": "T1", "artists": ["A"], "album": "Al",
             "duration_ms": 1000, "track_number": 2, "disc_number": 1},
            {"spotify_id": "b" * 22, "title": "T2", "artists": ["A", "B"], "album": None,
             "duration_ms": 2000, "track_number": None, "disc_number": None},
        ],
    })
    assert (name, total, skipped) == ("Mix", 3, 1)
    assert [t.position for t in tracks] == [0, 1]
    assert tracks[1].artists == ("A", "B") and tracks[0].track_number == 2
