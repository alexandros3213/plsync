"""Serve the real plsync UI against a seeded, throwaway state for UI work.

    python scripts/dev_ui.py [--port 8765] [--dir <scratch dir>]

Uses fake Spotify/slskd stand-ins (no network), a temporary music folder with
a few synthetic FLACs (some "owned"), and runs a handful of syncs so the
dashboard, logs and review queue have data. For local development only: it
adds the auth header itself so a browser can open it without a login prompt.
"""

from __future__ import annotations

import argparse
import random
import struct
import sys
import tempfile
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn  # noqa: E402
from cryptography.fernet import Fernet  # noqa: E402
from mutagen.flac import FLAC  # noqa: E402

from plsync.ingest.spotify import SpotifyScraper  # noqa: E402
from plsync.discovery.engine import Clients, Discovery  # noqa: E402
from plsync.discovery.sources import Deezer  # noqa: E402
from plsync.config import (  # noqa: E402
    MatchConfig, NavidromeConfig, Settings, SlskdConfig, SpotifyConfig, SyncConfig, WebConfig,
)
from plsync.models import ScrapeResult, Track  # noqa: E402
from plsync.resolve.scoring import Candidate  # noqa: E402
from plsync.resolve.slskd_client import AudioInfo, HeldFile, ResolvedFile, ResolveError  # noqa: E402
from plsync.resolve.slskd_config import PushResult  # noqa: E402
from plsync.settings_store import SettingsStore  # noqa: E402
from plsync.sync.db import StateDB  # noqa: E402
from plsync.sync.manager import SyncManager  # noqa: E402
from plsync.vault import Vault  # noqa: E402
from plsync.web.app import create_app  # noqa: E402

TOKEN = "dev-token-0123456789"
SONGS = [
    ("Kostantis Pistiolis", "Xenitemena"), ("Vasilis Papakonstadinou", "Den Iparho"), ("Magic De Spell", "Dromos"),
    ("Herra Ylppö", "Sata vuotta"), ("Amanda Lear", "Follow Me"), ("Bryan Ferry", "Valentine"),
    ("Nick Cave & The Bad Seeds", "Red Right Hand - 2011 Remaster"), ("CASIOPEA", "タイム・リミット"),
    ("Orange Sector", "Farben"), ("Ottawan", "Crazy Music"), ("The Stranglers", "Strange Little Girl"),
    ("Michael Jackson", "Chicago"), ("A Flock Of Seagulls", "Him"), ("Eric Burdon & the Animals", "The Night"),
    ("Cho Yong Pil", "Red Dragonfly"), ("Scotch", "Pictures"), ("Rick Astley", "Never Gonna Give You Up"),
    ("Toto", "Africa"), ("Talking Heads", "This Must Be the Place"), ("Kate Bush", "Running Up That Hill"),
]


def sid(n: int) -> str:
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    return "".join(alphabet[(n * 7 + i * 11) % len(alphabet)] for i in range(22))


def flac(path: Path, seconds: float, title: str | None = None, artist: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    total = int(seconds * 44100)
    packed = (44100 << 44) | (1 << 41) | (23 << 36) | total  # 24-bit stereo
    info = struct.pack(">HH", 4096, 4096) + b"\x00" * 6 + packed.to_bytes(8, "big") + b"\x00" * 16
    path.write_bytes(b"fLaC" + bytes([0x80]) + len(info).to_bytes(3, "big") + info)
    if title:
        a = FLAC(path)
        a["TITLE"], a["ARTIST"] = [title], [artist or ""]
        a.save()
    return path


class FakeScraper:
    """The two seeded playlists are fake; any playlist added in the UI is read
    from the real public Spotify pages (read-only), so scraping can be tried."""

    def __init__(self, tracks: list[Track]) -> None:
        self.tracks = tracks
        self.seeded = {sid(900), sid(901)}
        self.seeded_tracks = {t.spotify_id for t in tracks}
        self.real = SpotifyScraper(SpotifyConfig(request_delay_s=0.3))

    def scrape(self, playlist: str, on_progress=None) -> ScrapeResult:
        if playlist not in self.seeded:
            return self.real.scrape(playlist, on_progress=on_progress)
        name = "XENITEMENA" if playlist == sid(900) else "Night Drive"
        chosen = self.tracks if playlist == sid(900) else self.tracks[12:]
        return ScrapeResult(playlist, name, [replace(t, position=i) for i, t in enumerate(chosen)],
                            "embed", len(chosen), True)

    def enrich_track(self, track: Track) -> Track:
        if track.spotify_id in self.seeded_tracks or track.cover_url is not None:
            return track
        return self.real.enrich_track(track)


class FakeResolver:
    def __init__(self, staging: Path, rng: random.Random) -> None:
        self.staging, self.rng = staging, rng
        self.delay = 0.0  # set after seeding so live progress can be watched
        self.on_event = None  # the manager sets this, like on the real Resolver

    def _emit(self, **ev) -> None:
        if self.on_event:
            self.on_event(ev)

    def resolve(self, track: Track, on_status=None, *, match=None, hold_dir=None, **_opts) -> ResolvedFile:
        """Random outcomes; a relaxed ``match`` (last resort) finds a 16-bit
        file, and some mismatches are near misses that get held for review.
        Emits the same progress events as the real resolver."""
        if on_status:
            on_status("searching", None)
        query = f"{track.primary_artist} {track.title}"
        self._emit(type="search", query=query, index=1, of=4)
        time.sleep(self.delay)
        files = self.rng.randint(20, 400)
        self._emit(type="search_result", query=query, index=1, of=4, peers=files // 4, files=files,
                   passed=self.rng.randint(1, 30))
        if on_status:
            on_status("downloading", f"flacfan: {track.title}.flac")
        size = self.rng.randint(18, 60) * 1024 * 1024
        self._emit(type="candidate", peer="flacfan", file=f"{track.title}.flac", size=size,
                   quality="flac 24-bit/96 kHz", attempt=1, of=3, queue_length=0, free_slot=True)
        steps = 6
        for i in range(1, steps + 1):
            time.sleep(self.delay / steps)
            self._emit(type="transfer", state="InProgress", bytes=size * i // steps, size=size,
                       percent=round(100 * i / steps, 1), speed=2_400_000,
                       eta_s=round(size * (steps - i) / steps / 2_400_000), queue=None, peer="flacfan")
        roll = self.rng.random()
        if roll < 0.12:
            raise ResolveError("no acceptable search results", kind="not_found")
        if match is not None and roll < 0.2:
            roll = 0.9  # the last resort finds something
        if roll < 0.16 and hold_dir is not None:
            hold_dir.mkdir(parents=True, exist_ok=True)
            secs = track.duration_ms / 1000 + 12
            path = flac(hold_dir / f"{track.spotify_id}.flac", secs)
            raise ResolveError("all candidates failed", kind="mismatch", held=HeldFile(
                path, Candidate("tapeking", f"Music\{track.title} (Radio Edit).flac", 1, "flac", None,
                                False, 0, True, 0, 0, 100, 100),
                AudioInfo("flac", secs, None, False, 16, 44100),
                f"decoded length {secs:.1f}s vs expected {secs - 12:.1f}s (tolerance 3.0s)"))
        if roll < 0.2:
            raise ResolveError("all candidates failed: peer: decoded length 241.0s vs expected 198.0s",
                               kind="mismatch")
        path = flac(self.staging / f"{track.spotify_id}.flac", track.duration_ms / 1000)
        hires = self.rng.random() < 0.4 and match is None
        return ResolvedFile(path, Candidate("flacfan", "f.flac", 1, "flac", None, False, 0, True, 0, 0, 100, 100),
                            AudioInfo("flac", track.duration_ms / 1000, None, False,
                                      24 if hires else 16, 96000 if hires else 44100))


def build(base: Path) -> tuple[SyncManager, SettingsStore, Vault]:
    rng = random.Random(7)
    music, data = base / "music", base / "data"
    tracks = [Track(sid(i), (a,), t, f"Album {i % 6}", 180_000 + i * 1000, i, i % 12 + 1)
              for i, (a, t) in enumerate(SONGS)]
    # The user's own files (two get matched as "owned").
    for i in (1, 7):
        flac(music / "XENITEMENA" / f"{SONGS[i][1]}.flac", tracks[i].duration_ms / 1000, SONGS[i][1], SONGS[i][0])
    flac(music / "Loose" / "Some Band - Unrelated.flac", 200)
    settings = Settings(
        spotify=SpotifyConfig(request_delay_s=0), slskd=SlskdConfig(api_key="x" * 20, staging_dir=base / "staging"),
        match=MatchConfig(allowed_formats=["flac"], min_bit_depth=16), sync=SyncConfig(db_path=data / "state.db", music_dir=music),
        navidrome=NavidromeConfig(), web=WebConfig(auth_token=TOKEN),
    )
    db = StateDB(settings.sync.db_path)
    vault = Vault(db, Fernet.generate_key(), "docker-secret")
    store = SettingsStore(db, settings, vault)
    mgr = SyncManager(settings, db, FakeScraper(tracks), FakeResolver(base / "staging", rng),
                      settings_provider=store.effective)
    mgr.db.add_playlist(sid(900), "https://open.spotify.com/playlist/x")
    mgr.db.add_playlist(sid(901), "https://open.spotify.com/playlist/y")
    for _ in range(3):
        mgr.sync(trigger="scheduled")
    # Spread event times over the last weeks so the charts have shape.
    events = db.query("SELECT id FROM run_events")
    with db.tx() as c:
        for e in events:
            when = datetime.now(UTC) - timedelta(days=rng.randint(0, 27), hours=rng.randint(0, 23))
            c.execute("UPDATE run_events SET at=? WHERE id=?", (when.isoformat(timespec="seconds"), e["id"]))
    # Phase 4 examples: audio checks and peers that failed before
    done = [r["spotify_id"] for r in db.query("SELECT spotify_id FROM tracks WHERE status='done' ORDER BY spotify_id")]
    for k, (verdict, cutoff, acoustid) in enumerate([("lossy", 16100, None), ("upsampled", 22050, "verified"),
                                                     ("ok", 21900, "verified")]):
        if k < len(done):
            db.update_track(done[k], verdict=verdict, cutoff_hz=cutoff, acoustid=acoustid)
    for user, outcomes in (("slowpoke", ["transfer"] * 3), ("mp3maker", ["fake", "ok", "fake"]), ("glitchy", ["corrupt"])):
        for o in outcomes:
            db.record_peer(user, o)
    mgr.resolver.delay = 2.0
    return mgr, store, vault


def dev_plugins(base: Path, mgr: SyncManager, store: SettingsStore):
    """The lyrics plugin, switched on, with a stand-in LRCLIB (no network) and
    stand-in audio whose "singing" starts where the lyrics say (shifted 1.2 s)."""
    import shutil

    import httpx
    import numpy as np

    from plsync.plugins import PluginHost

    plugins_dir = base / "data" / "plugins"
    for name in ("lyrics", "cd-mascot", "my-plugin"):  # the plugins that come with plsync
        if not (plugins_dir / name).exists():
            shutil.copytree(Path(__file__).resolve().parents[1] / "plugins" / name, plugins_dir / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
    times = [6 + 4.3 * i + (i % 3) * 0.9 for i in range(30)]
    words = ["Tape hiss and a kitchen light", "we wrote the names in pencil", "rewind it with a biro",
             "side B was always better", "the label peeled, the songs stayed", "play it one more time"]
    synced = "".join(f"[{int(t // 60):02d}:{t % 60:05.2f}]{words[i % len(words)]}\n" for i, t in enumerate(times))

    def lrclib(request: httpx.Request) -> httpx.Response:
        title = request.url.params.get("track_name", "")
        if "Farben" in title:
            return httpx.Response(404, json={}) if request.url.path.endswith("/get") else httpx.Response(200, json=[])
        return httpx.Response(200, json={"id": 1, "trackName": title, "artistName": request.url.params.get("artist_name"),
                                         "duration": 160, "instrumental": False, "plainLyrics": "\n".join(words),
                                         "syncedLyrics": synced})

    def decode(path: Path, rate: int):
        rng = np.random.default_rng(len(path.name))
        x = rng.normal(0, 0.01, 160 * rate).astype(np.float32)
        n = int(0.4 * rate)
        tt = np.arange(n) / rate
        shift = 1.2 if len(path.name) % 4 else 0.0
        for t in times:
            i = int((t + shift) * rate)
            x[i:i + n] += (0.4 * np.sin(2 * np.pi * 500 * tt) * np.exp(-tt * 4)).astype(np.float32)
        return x

    host = PluginHost(mgr.db, plugins_dir, base / "data" / "plugin-data",
                      music_dir=lambda: store.effective().sync.music_dir,
                      http_transport=httpx.MockTransport(lrclib), decoder=decode)
    host.start()
    for name in ("lyrics", "cd-mascot"):
        if name not in host.loaded:
            host.set_enabled(name, True)
    host.submit("lyrics", "backfill", lambda: host.call_route("lyrics", "POST", "backfill", {}, None))

    def on_event(event: str, data: dict) -> None:
        if event == "track_installed":
            song = host.song(data["song_id"])
            if song is None:
                return
            data = {"song": song}
        host.emit(event, data)
    mgr.on_event = on_event
    return host


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--dir", type=Path, default=None)
    args = ap.parse_args()
    base = args.dir or Path(tempfile.mkdtemp(prefix="plsync-dev-"))
    mgr, store, vault = build(base)
    def sync_now(pid: str) -> None:
        import threading
        threading.Thread(target=lambda: mgr.sync(playlist_id=pid, blocking=True), daemon=True).start()

    discovery = Discovery(mgr.db, store.effective, on_new_playlist=sync_now,
                          clients=lambda s: Clients(deezer=Deezer()))  # real Deezer, no account
    import httpx

    from plsync.common.logging_setup import configure_logging
    from plsync.credentials import CredentialChecker

    log_file = base / "logs" / "worker.log"
    configure_logging("INFO", log_file=log_file)

    def fake_services(request: httpx.Request) -> httpx.Response:  # dev only: never call real services
        url = str(request.url)
        if "/rest/ping" in url:
            return httpx.Response(200, json={"subsonic-response": {"status": "ok", "serverVersion": "dev"}})
        if "validate-token" in url:
            return httpx.Response(200, json={"valid": False})
        return httpx.Response(200, json={"user": {"name": request.url.params.get("user", "dev")}})

    def stored(svc: str) -> tuple[str | None, str | None]:
        return vault.get(f"{svc}.username"), vault.get(f"{svc}.password")

    checker = CredentialChecker(mgr.db, store.effective, stored, slskd_state=lambda: {"isLoggedIn": True},
                                client=httpx.Client(transport=httpx.MockTransport(fake_services)))
    from plsync.notify import Notifier

    # dev only: notifications "succeed" without leaving the machine
    notifier = Notifier(vault, mgr.db, client=httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"ok": True}))))
    mgr.notify = lambda event, title, message: notifier.event(event, title, message)
    plugins = dev_plugins(base, mgr, store)
    app = create_app(mgr, TOKEN, store=store, vault=vault, discovery=discovery, sync_playlist=sync_now,
                     slskd_push=lambda u, p: PushResult(True, "Connected, LoggedIn", "logged in (dev stub)"),
                     checker=checker, log_file=log_file, notifier=notifier,
                     slskd_shares=lambda: {"directories": 0, "files": 0}, plugins=plugins)

    async def with_auth(scope, receive, send):  # dev only: inject the token
        if scope["type"] == "http":
            scope = dict(scope)
            scope["headers"] = [*scope["headers"], (b"authorization", f"Bearer {TOKEN}".encode())]
        await app(scope, receive, send)

    print(f"plsync dev UI on http://127.0.0.1:{args.port}  (state in {base})", flush=True)
    uvicorn.run(with_auth, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
