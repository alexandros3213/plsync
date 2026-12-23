"""Regenerate the synthetic HTML/JSON fixtures in this folder.

These fixtures mirror the structure of Spotify's pages as verified live on
2026-11-07 (embed ``__NEXT_DATA__`` -> props.pageProps.state.data.entity
.trackList; OpenGraph/music:* meta on public pages served to non-browser
user agents). They are synthetic so the repo carries no page dumps. To check
them against reality, run ``python scripts/capture_fixtures.py <url>`` and then
``pytest tests/test_live_fixtures.py``.

Run: python tests/fixtures/make_fixtures.py
"""

from __future__ import annotations

import json
import string
from pathlib import Path

HERE = Path(__file__).parent


def fake_id(n: int) -> str:
    alphabet = string.ascii_letters + string.digits
    out = []
    for i in range(22):
        out.append(alphabet[(n * 7 + i * 13) % len(alphabet)])
    return "".join(out)


def embed_html(name: str, track_list: list[dict], entity_extra: dict | None = None) -> str:
    entity = {
        "type": "playlist",
        "name": name,
        "uri": "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M",
        "id": "37i9dQZF1DXcBWIGoYBM5M",
        "subtitle": "Spotify",
        "trackList": track_list,
    }
    entity.update(entity_extra or {})
    data = {
        "props": {"pageProps": {"state": {"data": {"entity": entity, "embeded_entity_uri": entity["uri"]},
                                          "settings": {"rtl": False}}}},
        "page": "/embed/[type]/[id]",
        "query": {"type": "playlist", "id": entity["id"]},
        "buildId": "fixture",
    }
    return (
        "<!DOCTYPE html><html><head><title>Spotify Embed</title></head><body>"
        '<div id="__next"></div>'
        f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data, ensure_ascii=False)}</script>'
        "</body></html>"
    )


def item(track_id: str, title: str, subtitle: str, duration: int) -> dict:
    return {
        "uri": f"spotify:track:{track_id}",
        "uid": track_id[:16],
        "title": title,
        "subtitle": subtitle,
        "isExplicit": False,
        "isPlayable": True,
        "duration": duration,
        "audioPreview": {"url": "https://p.scdn.co/mp3-preview/x"},
    }


SMALL_TRACKS = [
    item("4uLU6hMCjMI75M1A2tKUQC", "Never Gonna Give You Up", "Rick Astley", 213573),
    item("0VjIjW4GlUZAMYd2vXMi3b", "Blinding Lights", "The Weeknd", 200040),
    item("7KXjTSCq5nL1LoYtL7XAwS", "HUMBLE.", "Kendrick Lamar", 177000),
    item("2Fxmhks0bxGSBdJ92vM42m", "bad guy (with Justin Bieber)",
         "Billie Eilish, Justin Bieber", 194840),
    item("6habFhsOp2NvshLv26DqMb", "Earfquake", "Tyler, The Creator", 190066),
]


def playlist_page(name: str, songs: int, ids: list[str]) -> str:
    # Real pages list only the first 30 music:song entries but give the exact
    # total in music:song_count.
    metas = "".join(
        f'<meta name="music:song" content="https://open.spotify.com/track/{i}"/>'
        f'<meta name="music:song:disc" content="1"/>'
        f'<meta name="music:song:track" content="{n + 1}"/>'
        for n, i in enumerate(ids[:30])
    )
    return (
        "<!DOCTYPE html><html><head>"
        f"<title>{name} | Spotify Playlist</title>"
        f'<meta property="og:title" content="{name}"/>'
        '<meta property="og:description" content="A fixture playlist. Cover: Nobody"/>'
        '<meta property="og:type" content="music.playlist"/>'
        '<meta name="music:creator" content="https://open.spotify.com/user/fixture"/>'
        f"{metas}"
        f'<meta name="music:song_count" content="{songs}"/>'
        "</head><body><div id='main'></div></body></html>"
    )


def main() -> None:
    (HERE / "embed_small.html").write_text(embed_html("Fixture Mix", SMALL_TRACKS), encoding="utf-8")

    big = [item(fake_id(n), f"Song {n}", f"Artist {n % 7}", 180000 + n) for n in range(100)]
    (HERE / "embed_truncated.html").write_text(embed_html("Big List", big), encoding="utf-8")

    with_local = SMALL_TRACKS[:2] + [{
        "uri": "spotify:local:Some+Artist:Some+Album:Local+Song:241",
        "uid": "local0001", "title": "Local Song", "subtitle": "Some Artist", "duration": 241000,
    }]
    (HERE / "embed_local_file.html").write_text(embed_html("Has Local", with_local), encoding="utf-8")

    # Structure Spotify might move to: no trackList under entity.
    changed = embed_html("Changed", [], {"trackList": None, "items": {"tracks": SMALL_TRACKS}})
    (HERE / "embed_changed.html").write_text(changed, encoding="utf-8")

    (HERE / "embed_no_next_data.html").write_text(
        "<!DOCTYPE html><html><head><title>Spotify</title></head><body><div id='root'></div>"
        "<script src='/app.js'></script></body></html>",
        encoding="utf-8",
    )

    small_ids = [t["uri"].split(":")[-1] for t in SMALL_TRACKS]
    (HERE / "playlist_page.html").write_text(playlist_page("Fixture Mix", 5, small_ids), encoding="utf-8")
    (HERE / "playlist_page_250.html").write_text(
        playlist_page("Big List", 250, [fake_id(n) for n in range(30)]), encoding="utf-8")

    (HERE / "track_page.html").write_text(
        "<!DOCTYPE html><html><head>"
        "<title>Never Gonna Give You Up - Song, Lyrics, and Music Video by Rick Astley | Spotify</title>"
        '<meta property="og:title" content="Never Gonna Give You Up"/>'
        '<meta property="og:description" content="Rick Astley · Whenever You Need Somebody · Song · 1987"/>'
        '<meta property="og:type" content="music.song"/>'
        '<meta name="music:duration" content="214"/>'
        '<meta name="music:album" content="https://open.spotify.com/album/6N9PS4QXF1D0OWPk0Sxtb4"/>'
        '<meta name="music:album:track" content="1"/>'
        '<meta name="music:album:disc" content="1"/>'
        '<meta name="music:musician" content="https://open.spotify.com/artist/0gxyHStUsqpMadRV0Di1Qt"/>'
        '<meta name="music:musician_description" content="Rick Astley"/>'
        '<meta name="music:release_date" content="1987-11-12"/>'
        "</head><body></body></html>",
        encoding="utf-8",
    )
    (HERE / "album_page.html").write_text(
        "<!DOCTYPE html><html><head>"
        '<meta property="og:title" content="Whenever You Need Somebody"/>'
        '<meta property="og:description" content="Rick Astley · album · 1987 · 10 songs"/>'
        "</head><body></body></html>",
        encoding="utf-8",
    )

    responses = [
        {   # good FLAC, free slot
            "username": "flacfan", "hasFreeUploadSlot": True, "queueLength": 0, "uploadSpeed": 2_500_000,
            "files": [
                {"filename": "@@music\\Rick Astley\\Whenever You Need Somebody (1987)\\01 - Never Gonna Give You Up.flac",
                 "size": 31_000_000, "bitDepth": 16, "sampleRate": 44100, "length": 214, "extension": "flac"},
                {"filename": "@@music\\Rick Astley\\Whenever You Need Somebody (1987)\\cover.jpg",
                 "size": 120_000, "extension": "jpg"},
            ],
        },
        {   # 320 MP3, free slot, slower
            "username": "mp3peer", "hasFreeUploadSlot": True, "queueLength": 1, "uploadSpeed": 400_000,
            "files": [
                {"filename": "Music\\Rick Astley - Never Gonna Give You Up.mp3", "size": 8_600_000,
                 "bitRate": 320, "isVariableBitRate": False, "length": 213, "extension": "mp3"},
            ],
        },
        {   # 128 kbps -> rejected
            "username": "lofi", "hasFreeUploadSlot": True, "queueLength": 0, "uploadSpeed": 900_000,
            "files": [
                {"filename": "stuff\\rick astley - never gonna give you up.mp3", "size": 3_400_000,
                 "bitRate": 128, "isVariableBitRate": False, "length": 213, "extension": "mp3"},
            ],
        },
        {   # wrong duration (extended mix) -> rejected
            "username": "extended", "hasFreeUploadSlot": True, "queueLength": 0, "uploadSpeed": 900_000,
            "files": [
                {"filename": "12inch\\Rick Astley\\Never Gonna Give You Up (Cake Mix).flac", "size": 60_000_000,
                 "length": 345, "extension": "flac"},
            ],
        },
        {   # remix -> rejected even though duration is plausible
            "username": "remixer", "hasFreeUploadSlot": True, "queueLength": 0, "uploadSpeed": 900_000,
            "files": [
                {"filename": "Remixes\\Rick Astley\\Never Gonna Give You Up (Remix).flac", "size": 30_000_000,
                 "length": 215, "extension": "flac"},
            ],
        },
        {   # no free slot -> rejected
            "username": "busy", "hasFreeUploadSlot": False, "queueLength": 40, "uploadSpeed": 5_000_000,
            "files": [
                {"filename": "Rick Astley\\Whenever You Need Somebody\\01 Never Gonna Give You Up.flac",
                 "size": 31_000_000, "length": 214, "extension": "flac"},
            ],
        },
        {   # wrong song by same artist -> rejected
            "username": "wrongsong", "hasFreeUploadSlot": True, "queueLength": 0, "uploadSpeed": 900_000,
            "files": [
                {"filename": "Rick Astley\\Whenever You Need Somebody\\02 Whenever You Need Somebody.flac",
                 "size": 31_000_000, "length": 214, "extension": "flac"},
            ],
        },
    ]
    (HERE / "slskd_responses.json").write_text(json.dumps(responses, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
