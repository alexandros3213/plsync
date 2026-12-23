from __future__ import annotations

import struct
import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from plsync.config import (  # noqa: E402
    MatchConfig, NavidromeConfig, Settings, SlskdConfig, SpotifyConfig, SyncConfig, WebConfig,
)
from plsync.models import Track  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- audio files

_MP3_HEADERS = {128: (b"\xff\xfb\x90\x00", 417), 320: (b"\xff\xfb\xe0\x00", 1044)}


def make_mp3(path: Path, seconds: float, bitrate: int = 320) -> Path:
    """Write a CBR MPEG-1 Layer III file of silence-ish frames that mutagen
    can parse (no encoder needed)."""
    header, frame_len = _MP3_HEADERS[bitrate]
    n_frames = int(seconds * 44100 / 1152) + 1
    frame = header + b"\x00" * (frame_len - 4)
    path.write_bytes(frame * n_frames)
    return path


def make_flac(path: Path, seconds: float, sample_rate: int = 44100) -> Path:
    """Write a FLAC with only a STREAMINFO block; mutagen reads length from it."""
    total = int(seconds * sample_rate)
    packed = (sample_rate << 44) | ((2 - 1) << 41) | ((16 - 1) << 36) | total
    streaminfo = struct.pack(">HH", 4096, 4096) + b"\x00" * 6 + packed.to_bytes(8, "big") + b"\x00" * 16
    assert len(streaminfo) == 34
    block_header = bytes([0x80]) + len(streaminfo).to_bytes(3, "big")
    path.write_bytes(b"fLaC" + block_header + streaminfo)
    return path


# ---------------------------------------------------------------- settings

@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        spotify=SpotifyConfig(request_delay_s=0),
        slskd=SlskdConfig(api_key="x" * 20, staging_dir=tmp_path / "staging",
                          search_poll_interval_s=0, transfer_poll_interval_s=0),
        match=MatchConfig(),
        sync=SyncConfig(db_path=tmp_path / "data" / "state.db", music_dir=tmp_path / "music"),
        navidrome=NavidromeConfig(),
        web=WebConfig(auth_token="t" * 20),
    )


def with_sync(settings: Settings, **kw: object) -> Settings:
    return replace(settings, sync=replace(settings.sync, **kw))


@pytest.fixture
def track() -> Track:
    return Track(
        spotify_id="4uLU6hMCjMI75M1A2tKUQC",
        artists=("Rick Astley",),
        title="Never Gonna Give You Up",
        album="Whenever You Need Somebody",
        duration_ms=213573,
        position=0,
        track_number=1,
    )
