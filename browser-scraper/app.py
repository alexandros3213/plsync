"""Reads a full public Spotify playlist by driving the real web player.

The page requests the playlist in pages of 25-50 items from Spotify's own
GraphQL endpoint as you scroll; this service captures those responses (no
login, no API key) and returns normalised tracks. Internal use only.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from fastapi import FastAPI, HTTPException
from playwright.async_api import async_playwright

ID_RE = re.compile(r"^[0-9A-Za-z]{22}$")
MAX_SECONDS = 150
app = FastAPI()
_lock = asyncio.Lock()  # one browser at a time: the Pi has limited RAM


def parse_items(pages: list[tuple[int, int, dict[str, Any]]]) -> tuple[list[dict], int]:
    """pages: (offset, arrival_order, PlaylistItemsPage). Returns (tracks, skipped)."""
    seen: set[str] = set()
    tracks: list[dict] = []
    skipped = 0
    for _off, _arr, page in sorted(pages, key=lambda p: (p[0], p[1])):
        for it in page.get("items") or []:
            uid = it.get("uid")
            if uid in seen:
                continue
            seen.add(uid)
            data = ((it.get("itemV2") or {}).get("data")) or {}
            uri = data.get("uri") or ""
            m = re.match(r"^spotify:track:([0-9A-Za-z]{22})$", uri)
            dur = (data.get("trackDuration") or {}).get("totalMilliseconds")
            artists = [
                (a.get("profile") or {}).get("name")
                for a in ((data.get("artists") or {}).get("items") or [])
            ]
            artists = [a for a in artists if a]
            if data.get("__typename") != "Track" or not m or not dur or not artists or not data.get("name"):
                skipped += 1
                continue
            tracks.append({
                "spotify_id": m.group(1),
                "title": data["name"],
                "artists": artists,
                "album": (data.get("albumOfTrack") or {}).get("name"),
                "duration_ms": int(dur),
                "track_number": data.get("trackNumber"),
                "disc_number": data.get("discNumber"),
            })
    return tracks, skipped


async def fetch_playlist(pid: str) -> dict[str, Any]:
    pages: list[tuple[int, int, dict[str, Any]]] = []
    meta: dict[str, Any] = {"name": None, "total": None}

    async def on_resp(r: Any) -> None:
        if "pathfinder/v2/query" not in r.url:
            return
        try:
            d = json.loads(await r.text())
            pl = (d.get("data") or {}).get("playlistV2") or {}
        except Exception:
            return
        if pl.get("__typename") == "Playlist" and pl.get("name") and not meta["name"]:
            meta["name"] = pl["name"]
        c = pl.get("content")
        if c and c.get("__typename") == "PlaylistItemsPage":
            try:
                offset = int(json.loads(r.request.post_data or "{}").get("variables", {}).get("offset", 0))
            except Exception:
                offset = 10**6
            meta["total"] = c.get("totalCount", meta["total"])
            pages.append((offset, len(pages), c))

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
        )
        try:
            ctx = await browser.new_context(viewport={"width": 1280, "height": 1600}, locale="en-US")
            page = await ctx.new_page()
            await page.route(
                "**/*",
                lambda route: route.abort()
                if route.request.resource_type in ("image", "media", "font")
                else route.continue_(),
            )
            page.on("response", lambda r: asyncio.ensure_future(on_resp(r)))
            await page.goto(f"https://open.spotify.com/playlist/{pid}",
                            wait_until="networkidle", timeout=60000)
            deadline = time.monotonic() + MAX_SECONDS
            stalled = 0
            last = -1
            while time.monotonic() < deadline:
                got = len({it.get("uid") for _, _, pg in pages for it in pg.get("items", [])})
                if meta["total"] is not None and got >= meta["total"]:
                    break
                stalled = stalled + 1 if got == last else 0
                if stalled >= 12:
                    break
                last = got
                await page.mouse.move(700, 800)
                await page.mouse.wheel(0, 1500)
                await page.wait_for_timeout(1200)
            if not meta["name"]:
                title = await page.title()
                meta["name"] = re.sub(r" - playlist by .*$", "", title) or pid
        finally:
            await browser.close()

    tracks, skipped = parse_items(pages)
    return {
        "playlist_id": pid,
        "name": meta["name"] or pid,
        "total": meta["total"],
        "skipped": skipped,
        "tracks": tracks,
    }


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/playlist/{pid}")
async def playlist(pid: str) -> dict[str, Any]:
    if not ID_RE.match(pid):
        raise HTTPException(400, "bad playlist id")
    async with _lock:
        try:
            return await asyncio.wait_for(fetch_playlist(pid), timeout=MAX_SECONDS + 90)
        except asyncio.TimeoutError:
            raise HTTPException(504, "browser scrape timed out")
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(502, f"browser scrape failed: {exc}")
