"""Checks the parsers against real Spotify pages captured with
``python scripts/capture_fixtures.py <playlist-url>``. Skipped when no capture
exists (the captures are git-ignored). Run after Spotify changes something."""

from __future__ import annotations

import pytest

from conftest import FIXTURES
from plsync.ingest.spotify import (
    extract_next_data,
    parse_embed_next_data,
    parse_playlist_page,
    parse_track_page,
    validate_tracks,
)

LIVE = FIXTURES / "live"
pytestmark = pytest.mark.skipif(not (LIVE / "embed.html").exists(), reason="no live capture")


def _read(name: str) -> str:
    return (LIVE / name).read_text(encoding="utf-8")


def test_live_embed_parses_and_validates() -> None:
    parsed = parse_embed_next_data(extract_next_data(_read("embed.html")))
    assert parsed.name and parsed.tracks
    validate_tracks(parsed.tracks)


def test_live_page_has_count_and_songs() -> None:
    page = parse_playlist_page(_read("page.html"))
    assert page.name
    assert page.expected_total is not None, "music:song_count missing: completeness check is blind"
    assert page.track_ids


def test_live_track_page_has_enrichment_fields() -> None:
    info = parse_track_page(_read("track.html"))
    assert info.title and info.artists and info.duration_ms
    assert info.album_id and info.album_name, "album metadata missing: enrichment will fail"
    assert info.track_number


def test_live_embed_and_page_agree_on_first_track() -> None:
    embed = parse_embed_next_data(extract_next_data(_read("embed.html")))
    page = parse_playlist_page(_read("page.html"))
    assert embed.tracks[0].spotify_id == page.track_ids[0]
