"""Save live Spotify pages for a playlist so parser changes can be checked
against reality. Output goes to tests/fixtures/live/ (git-ignored).

    python scripts/capture_fixtures.py https://open.spotify.com/playlist/<id>

Then run:  pytest tests/test_live_fixtures.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from plsync.config import SpotifyConfig  # noqa: E402
from plsync.ingest.spotify import (  # noqa: E402
    EMBED_URL, PAGE_URL, TRACK_URL, extract_next_data, normalize_playlist_id, parse_embed_next_data,
)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    pid = normalize_playlist_id(sys.argv[1])
    out = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "live"
    out.mkdir(parents=True, exist_ok=True)
    cfg = SpotifyConfig()
    with httpx.Client(headers={"User-Agent": cfg.user_agent, "Accept-Language": "en-US,en;q=0.9"},
                      follow_redirects=True, timeout=cfg.timeout_s) as client:
        embed = client.get(EMBED_URL.format(id=pid)).raise_for_status().text
        (out / "embed.html").write_text(embed, encoding="utf-8")
        (out / "page.html").write_text(
            client.get(PAGE_URL.format(id=pid)).raise_for_status().text, encoding="utf-8")
        first = parse_embed_next_data(extract_next_data(embed)).tracks[0]
        (out / "track.html").write_text(
            client.get(TRACK_URL.format(id=first.spotify_id)).raise_for_status().text, encoding="utf-8")
    print(f"saved to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
