from __future__ import annotations

import httpx
import pytest

from conftest import read_fixture
from plsync.config import SpotifyConfig
from plsync.ingest.spotify import (
    ScrapeError,
    ScrapeStructureError,
    ScrapeValidationError,
    SpotifyScraper,
    assess_completeness,
    extract_next_data,
    normalize_playlist_id,
    parse_album_page,
    parse_count,
    parse_embed_next_data,
    parse_playlist_page,
    parse_track_page,
    split_artists,
    validate_tracks,
)
from plsync.models import Track

PID = "37i9dQZF1DXcBWIGoYBM5M"


# ------------------------------------------------------------ id normalization

@pytest.mark.parametrize("value", [
    PID,
    f"spotify:playlist:{PID}",
    f"spotify:user:someone:playlist:{PID}",
    f"https://open.spotify.com/playlist/{PID}",
    f"https://open.spotify.com/playlist/{PID}?si=abc123&pt=x",
    f"https://open.spotify.com/intl-de/playlist/{PID}",
    f"https://open.spotify.com/embed/playlist/{PID}?utm_source=generator",
    f"  open.spotify.com/playlist/{PID}  ",
])
def test_normalize_playlist_id_accepts_all_forms(value: str) -> None:
    assert normalize_playlist_id(value) == PID


@pytest.mark.parametrize("value", [
    "", "hello", f"https://open.spotify.com/album/{PID}", "spotify:track:4uLU6hMCjMI75M1A2tKUQC",
    "37i9dQZF1DXcBWIGoYBM5", "https://example.com/playlist/" + PID,
])
def test_normalize_playlist_id_rejects_garbage(value: str) -> None:
    with pytest.raises(ValueError):
        normalize_playlist_id(value)


# ------------------------------------------------------------ embed parsing

def test_parse_embed_small() -> None:
    parsed = parse_embed_next_data(extract_next_data(read_fixture("embed_small.html")))
    assert parsed.name == "Fixture Mix"
    assert parsed.raw_count == 5 and not parsed.skipped
    first = parsed.tracks[0]
    assert first.spotify_id == "4uLU6hMCjMI75M1A2tKUQC"
    assert first.artists == ("Rick Astley",)
    assert first.duration_ms == 213573
    assert first.album is None  # the embed has no album names
    assert [t.position for t in parsed.tracks] == [0, 1, 2, 3, 4]


def test_nbsp_artist_separator_keeps_comma_names_intact() -> None:
    parsed = parse_embed_next_data(extract_next_data(read_fixture("embed_small.html")))
    by_title = {t.title: t for t in parsed.tracks}
    assert by_title["bad guy (with Justin Bieber)"].artists == ("Billie Eilish", "Justin Bieber")
    # The playlist uses the NBSP convention, so a plain ", " is not a separator.
    assert by_title["Earfquake"].artists == ("Tyler, The Creator",)


def test_split_artists_fallback_without_nbsp() -> None:
    assert split_artists("A, B") == ["A", "B"]
    assert split_artists("A, B") == ["A", "B"]
    assert split_artists("Tyler, The Creator", nbsp_mode=True) == ["Tyler, The Creator"]


def test_embed_local_files_are_skipped_and_counted() -> None:
    parsed = parse_embed_next_data(extract_next_data(read_fixture("embed_local_file.html")))
    assert len(parsed.tracks) == 2
    assert parsed.raw_count == 3
    assert len(parsed.skipped) == 1 and "local" in parsed.skipped[0]
    # positions keep the original index (the local file was at index 2)
    assert [t.position for t in parsed.tracks] == [0, 1]


def test_embed_structure_change_raises() -> None:
    with pytest.raises(ScrapeStructureError, match="trackList"):
        parse_embed_next_data(extract_next_data(read_fixture("embed_changed.html")))


def test_missing_next_data_raises() -> None:
    with pytest.raises(ScrapeStructureError, match="__NEXT_DATA__"):
        extract_next_data(read_fixture("embed_no_next_data.html"))


def test_next_data_wrong_path_raises() -> None:
    with pytest.raises(ScrapeStructureError, match="missing key path"):
        parse_embed_next_data({"props": {"pageProps": {}}})


# ------------------------------------------------------------ public pages

def test_parse_playlist_page() -> None:
    page = parse_playlist_page(read_fixture("playlist_page.html"))
    assert page.name == "Fixture Mix"
    assert page.expected_total == 5
    assert len(page.track_ids) == 5


def test_parse_playlist_page_large_count() -> None:
    page = parse_playlist_page(read_fixture("playlist_page_250.html"))
    assert page.expected_total == 250
    assert len(page.track_ids) == 30  # the page itself is also truncated


@pytest.mark.parametrize("text,expected", [
    ("Playlist · User · 87 songs · 5 saves", 87),
    ("Playlist · User · 1,234 songs", 1234),
    ("Playlist · User · 1 song", 1),
    ("Playlist · 12 items", 12),
    ("Playlist · Spotify", None),
])
def test_parse_count(text: str, expected: int | None) -> None:
    assert parse_count(text) == expected


def test_parse_track_page() -> None:
    info = parse_track_page(read_fixture("track_page.html"))
    assert info.title == "Never Gonna Give You Up"
    assert info.artists == ["Rick Astley"]
    assert info.duration_ms == 214000
    assert info.album_id == "6N9PS4QXF1D0OWPk0Sxtb4"
    assert info.album_name == "Whenever You Need Somebody"
    assert info.track_number == 1 and info.disc_number == 1


@pytest.mark.parametrize("page_title,artists", [
    ("X - Song, Lyrics, and Music Video by A, B | Spotify", ["A", "B"]),
    ("X - song and lyrics by Solo | Spotify", ["Solo"]),
])
def test_parse_track_page_title_fallback(page_title: str, artists: list[str]) -> None:
    html = f"<html><head><title>{page_title}</title></head></html>"
    info = parse_track_page(html)
    assert info.artists == artists and info.title == "X"


def test_parse_album_page() -> None:
    assert parse_album_page(read_fixture("album_page.html")) == "Whenever You Need Somebody"


# ------------------------------------------------------------ validation

def _t(pos: int, **kw: object) -> Track:
    base = dict(spotify_id="4uLU6hMCjMI75M1A2tKUQC", artists=("A",), title="T", album=None,
                duration_ms=1000, position=pos)
    base.update(kw)
    return Track(**base)  # type: ignore[arg-type]


def test_validate_accepts_good_tracks() -> None:
    validate_tracks([_t(0), _t(1)])


@pytest.mark.parametrize("bad", [
    {"spotify_id": "short"},
    {"artists": ()},
    {"artists": ("",)},
    {"title": ""},
    {"duration_ms": 0},
])
def test_validate_rejects_bad_tracks(bad: dict[str, object]) -> None:
    with pytest.raises(ScrapeValidationError):
        validate_tracks([_t(0, **bad)])


def test_validate_rejects_non_increasing_positions() -> None:
    with pytest.raises(ScrapeValidationError, match="not after"):
        validate_tracks([_t(1), _t(1)])


# ------------------------------------------------------------ completeness

def test_complete_when_counts_match() -> None:
    complete, warnings = assess_completeness(5, 0, 5, 100)
    assert complete and not warnings


def test_incomplete_when_truncated() -> None:
    complete, warnings = assess_completeness(100, 0, 250, 100)
    assert not complete and "100 of 250" in warnings[0]


def test_unknown_total_at_limit_assumed_truncated() -> None:
    complete, _ = assess_completeness(100, 0, None, 100)
    assert not complete


def test_unknown_total_below_limit_is_trusted_with_warning() -> None:
    complete, warnings = assess_completeness(42, 0, None, 100)
    assert complete and "unverified" in warnings[0]


def test_zero_tracks_unknown_total_is_incomplete() -> None:
    assert assess_completeness(0, 0, None, 100)[0] is False


def test_empty_playlist_with_known_zero_total_is_complete() -> None:
    assert assess_completeness(0, 0, 0, 100)[0] is True


def test_skipped_items_make_it_incomplete() -> None:
    complete, warnings = assess_completeness(3, 1, 3, 100)
    assert not complete and any("local files" in w for w in warnings)


# ------------------------------------------------------------ scraper (mocked HTTP)

def _scraper(routes: dict[str, httpx.Response]) -> SpotifyScraper:
    def handler(request: httpx.Request) -> httpx.Response:
        for prefix, response in routes.items():
            if str(request.url).startswith(prefix):
                return response
        return httpx.Response(404)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return SpotifyScraper(SpotifyConfig(request_delay_s=0), client)


def test_scrape_embed_happy_path() -> None:
    s = _scraper({
        f"https://open.spotify.com/embed/playlist/{PID}": httpx.Response(200, text=read_fixture("embed_small.html")),
        f"https://open.spotify.com/playlist/{PID}": httpx.Response(200, text=read_fixture("playlist_page.html")),
    })
    result = s.scrape(f"https://open.spotify.com/playlist/{PID}?si=x")
    assert result.complete and result.source == "embed"
    assert result.expected_total == 5 and len(result.tracks) == 5
    assert result.warnings == []  # missing album names are normal (enriched later), not a warning


def test_scrape_truncated_embed_is_marked_incomplete() -> None:
    s = _scraper({
        f"https://open.spotify.com/embed/playlist/{PID}": httpx.Response(200, text=read_fixture("embed_truncated.html")),
        f"https://open.spotify.com/playlist/{PID}": httpx.Response(200, text=read_fixture("playlist_page_250.html")),
    })
    result = s.scrape(PID)
    assert not result.complete
    assert len(result.tracks) == 100 and result.expected_total == 250


def test_scrape_falls_back_to_page_when_embed_changes() -> None:
    s = _scraper({
        f"https://open.spotify.com/embed/playlist/{PID}": httpx.Response(200, text=read_fixture("embed_changed.html")),
        f"https://open.spotify.com/playlist/{PID}": httpx.Response(200, text=read_fixture("playlist_page.html")),
        "https://open.spotify.com/track/": httpx.Response(200, text=read_fixture("track_page.html")),
        "https://open.spotify.com/album/": httpx.Response(200, text=read_fixture("album_page.html")),
    })
    result = s.scrape(PID)
    assert result.source == "page" and result.complete
    assert len(result.tracks) == 5
    assert result.tracks[0].album == "Whenever You Need Somebody"


def test_scrape_fails_loudly_when_everything_breaks() -> None:
    s = _scraper({
        f"https://open.spotify.com/embed/playlist/{PID}": httpx.Response(200, text=read_fixture("embed_no_next_data.html")),
        f"https://open.spotify.com/playlist/{PID}": httpx.Response(404),
    })
    with pytest.raises(ScrapeError):
        s.scrape(PID)


def test_enrich_track_fills_album() -> None:
    s = _scraper({
        "https://open.spotify.com/track/": httpx.Response(200, text=read_fixture("track_page.html")),
    })
    t = _t(0, spotify_id="4uLU6hMCjMI75M1A2tKUQC")
    enriched = s.enrich_track(t)
    assert enriched.album == "Whenever You Need Somebody" and enriched.track_number == 1


def test_scrape_result_json_roundtrip() -> None:
    import json
    s = _scraper({
        f"https://open.spotify.com/embed/playlist/{PID}": httpx.Response(200, text=read_fixture("embed_small.html")),
        f"https://open.spotify.com/playlist/{PID}": httpx.Response(200, text=read_fixture("playlist_page.html")),
    })
    data = json.loads(s.scrape(PID).to_json())
    assert Track.from_dict(data["tracks"][3]).artists == ("Billie Eilish", "Justin Bieber")
