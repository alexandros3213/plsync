"""Phase B (vision3 item 2): WAV support (converted to FLAC losslessly) and the
format order / priority mode."""

from __future__ import annotations

import math
import shutil
import wave
from dataclasses import replace
from pathlib import Path

import pytest
from mutagen.flac import FLAC

from plsync.config import MatchConfig
from plsync.models import Track
from plsync.resolve.scoring import Candidate, evaluate, score
from plsync.resolve.slskd_client import audio_quality, check_audio, inspect_audio
from plsync.settings_store import DEFS_BY_KEY, SettingsError, coerce
from plsync.tagging.convert import ConversionError, is_wav, wav_to_flac
from plsync.tagging.normalize import install
from test_sync_manager import tr

HAS_ENCODER = bool(shutil.which("flac") or shutil.which("ffmpeg"))
needs_encoder = pytest.mark.skipif(not HAS_ENCODER, reason="needs the flac or ffmpeg tool")


def make_wav(path: Path, seconds: float = 2.0, rate: int = 44100, bits: int = 16) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(seconds * rate)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(bits // 8)
        w.setframerate(rate)
        peak = 2 ** (bits - 1) - 1
        frames = bytearray()
        for i in range(n):
            v = int(peak * 0.3 * math.sin(2 * math.pi * 440 * i / rate))
            sample = v.to_bytes(bits // 8, "little", signed=True)
            frames += sample + sample
        w.writeframes(bytes(frames))
    return path


# ------------------------------------------------------------------ reading and checking WAV

def test_wav_is_read_and_checked_like_flac(tmp_path: Path) -> None:
    w = make_wav(tmp_path / "a.wav", 2.0, 48000, 24)
    assert is_wav(w) and not is_wav(tmp_path / "missing.wav")
    info = inspect_audio(w)
    assert info.fmt == "wav" and info.bit_depth == 24 and info.sample_rate == 48000
    assert abs(info.length_s - 2.0) < 0.01
    assert audio_quality(info) == "flac 24-bit/48 kHz (from WAV)"
    t = replace(tr(0), duration_ms=2000)
    check_audio(info, t, MatchConfig(allowed_formats=["flac", "wav"], min_bit_depth=16))
    with pytest.raises(Exception, match="24-bit"):
        check_audio(replace(info, bit_depth=16), t, MatchConfig(allowed_formats=["wav"], min_bit_depth=24))


@needs_encoder
def test_wav_converts_to_identical_flac(tmp_path: Path) -> None:
    w = make_wav(tmp_path / "song.wav", 1.5, 44100, 16)
    out = wav_to_flac(w)
    assert out.suffix == ".flac" and not w.exists()
    info = FLAC(out).info
    assert info.sample_rate == 44100 and info.channels == 2 and info.total_samples == int(1.5 * 44100)


def test_conversion_failure_keeps_the_wav(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = make_wav(tmp_path / "song.wav", 0.5)
    monkeypatch.setattr("plsync.tagging.convert._encoder", lambda: None)
    with pytest.raises(ConversionError, match="no FLAC encoder"):
        wav_to_flac(w)
    assert w.exists()


@needs_encoder
def test_install_turns_a_wav_into_a_tagged_flac(tmp_path: Path) -> None:
    staged = make_wav(tmp_path / "staging" / "x.wav", 1.0)
    rel = install(staged, tr(0), tmp_path / "music")
    assert str(rel) == "Artist 0/Album 0/01 - Song 0.flac"
    f = FLAC(tmp_path / "music" / rel)
    assert f["TITLE"] == ["Song 0"] and f["SPOTIFY_TRACK_ID"] == [tr(0).spotify_id]
    assert not staged.exists()


# ------------------------------------------------------------------ format order and priority

def cand(ext: str, *, bit_depth: int | None = 16, rate: int | None = 44100, bitrate: int | None = None) -> Candidate:
    c = Candidate("u", f"f.{ext}", 1, ext, bitrate, False, 200, True, 0, 0, 100, 100,
                  bit_depth=bit_depth, sample_rate=rate)
    return c


def test_quality_first_uses_the_order_only_to_break_ties() -> None:
    cfg = MatchConfig(allowed_formats=["flac", "wav", "mp3"])
    flac, wav = score(cand("flac"), 200, cfg), score(cand("wav"), 200, cfg)
    assert flac > wav and flac - wav < 5  # a tie-breaker, not a wall
    hires_wav = score(cand("wav", bit_depth=24, rate=96000), 200, cfg)
    assert hires_wav > flac  # better audio wins
    swapped = replace(cfg, format_order=["wav", "flac", "mp3"])
    assert score(cand("wav"), 200, swapped) > score(cand("flac"), 200, swapped)


def test_strict_order_always_prefers_the_earlier_format() -> None:
    cfg = MatchConfig(allowed_formats=["flac", "wav", "mp3"], format_priority="strict",
                      format_order=["mp3", "flac", "wav"])
    mp3 = score(cand("mp3", bit_depth=None, rate=None, bitrate=320), 200, cfg)
    hires = score(cand("flac", bit_depth=24, rate=192000), 200, cfg)
    assert mp3 > hires
    assert score(cand("flac"), 200, cfg) > score(cand("wav", bit_depth=24, rate=96000), 200, cfg)


def test_wav_search_results_pass_the_lossless_filters() -> None:
    t = Track("x" * 22, ("Rick Astley",), "Never Gonna Give You Up", None, 213000, 0)
    file = {"filename": "Music\\Rick Astley\\01 Never Gonna Give You Up.wav", "size": 40_000_000,
            "length": 213, "bitDepth": 16, "sampleRate": 44100}
    ok = evaluate(t, {"username": "u", "hasFreeUploadSlot": True}, file,
                  MatchConfig(allowed_formats=["flac", "wav"]))
    assert isinstance(ok, Candidate)
    low = evaluate(t, {"username": "u", "hasFreeUploadSlot": True}, {**file, "bitDepth": 16},
                   MatchConfig(allowed_formats=["wav"], min_bit_depth=24))
    assert not isinstance(low, Candidate)
    no_wav = evaluate(t, {"username": "u", "hasFreeUploadSlot": True}, file, MatchConfig(allowed_formats=["flac"]))
    assert not isinstance(no_wav, Candidate)


def test_format_order_setting_validation() -> None:
    d = DEFS_BY_KEY["match.format_order"]
    assert coerce(d, ["mp3", "flac", "wav"]) == ["mp3", "flac", "wav"]
    with pytest.raises(SettingsError):
        coerce(d, ["flac", "flac", "mp3"])
    with pytest.raises(SettingsError):
        coerce(d, ["flac"])
    assert coerce(DEFS_BY_KEY["match.allowed_formats"], ["wav", "flac"]) == ["flac", "wav"]
