"""Phase 10: mixtape export and Wrapped."""

from __future__ import annotations

import json
import time
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mutagen.flac import FLAC

from conftest import with_sync
from plsync import wrapped
from plsync.mixtape import MixtapeError, Mixtapes, safe_name
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.tagging.artwork import flac_picture
from plsync.web.app import create_app
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

TOKEN = "m" * 24
H = {"Authorization": f"Bearer {TOKEN}"}
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9"


@pytest.fixture
def env(settings, tmp_path: Path):
    settings = with_sync(settings, min_free_gb=0)
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0), tr(1, title="Song: 1?"), tr(2)])
    mgr.sync()
    db.set_excluded(PID, IDS[2], True)
    first = settings.sync.music_dir / db.track_row(IDS[0])["file_path"]
    f = FLAC(first)
    f.add_picture(flac_picture(JPEG))
    f.save()
    yield mgr, db, settings, tmp_path
    db.close()


def transcode(src: Path, dest: Path, codec: list[str]) -> None:
    dest.write_bytes(b"OggS" + " ".join(codec).encode())


def test_mixtape_of_original_files(env) -> None:
    mgr, db, settings, tmp = env
    mx = Mixtapes(db, lambda: settings.sync.music_dir, tmp / "mixtapes")
    job = mx.start(PID, "original", background=False)
    j = mx.jobs[job["id"]]
    assert j["state"] == "done" and j["total"] == 2 and j["size"] > 0  # the excluded song is left out
    with zipfile.ZipFile(mx.path(job["id"])) as z:
        names = z.namelist()
        assert "01 - Artist 0 - Song 0.flac" in names and "02 - Artist 1 - Song_ 1_.flac" in names
        m3u = z.read("My Mix.m3u8").decode()
        assert m3u.splitlines()[:3] == ["#EXTM3U", "#EXTINF:10,Artist 0 - Song 0", "01 - Artist 0 - Song 0.flac"]
        assert z.read("covers/01 - Artist 0 - Song 0.jpg") == JPEG
        readme = z.read("README.txt").decode()
        assert "2 songs (Original files)" in readme and "right to share" in readme
    assert mx.download_name(job["id"]) == "My Mix - mixtape (Original files).zip"


def test_mixtape_transcoded(env) -> None:
    mgr, db, settings, tmp = env
    mx = Mixtapes(db, lambda: settings.sync.music_dir, tmp / "mixtapes", transcode=transcode)
    job = mx.start(PID, "opus128", background=False)
    with zipfile.ZipFile(mx.path(job["id"])) as z:
        opus = [n for n in z.namelist() if n.endswith(".opus")]
        assert len(opus) == 2 and b"libopus" in z.read(opus[0]) and b"128k" in z.read(opus[0])
    assert not (tmp / "mixtapes" / job["id"]).exists()  # the work folder is cleaned up


def test_mixtape_refusals_and_pruning(env) -> None:
    mgr, db, settings, tmp = env
    mx = Mixtapes(db, lambda: settings.sync.music_dir, tmp / "mixtapes", min_free_gb=lambda: 10_000_000)
    with pytest.raises(MixtapeError, match="not enough free space"):
        mx.start(PID, "original", background=False)
    now = [datetime(2026, 11, 21, tzinfo=UTC)]
    mx = Mixtapes(db, lambda: settings.sync.music_dir, tmp / "mixtapes", clock=lambda: now[0])
    with pytest.raises(MixtapeError, match="format"):
        mx.start(PID, "wav", background=False)
    db.add_local_playlist("empty", "Empty", "discovery")
    with pytest.raises(MixtapeError, match="no playable songs"):
        mx.start("empty", "original", background=False)
    job = mx.start(PID, "original", background=False)
    now[0] += timedelta(hours=25)
    assert mx.list() == [] and not (tmp / "mixtapes" / f"{job['id']}.zip").exists()
    assert safe_name('a/b:c*"d') == "a_b_c_d"


def test_mixtape_routes(env) -> None:
    mgr, db, settings, tmp = env
    with TestClient(create_app(mgr, TOKEN)) as c:
        assert c.get("/api/mixtapes", headers=H).json()["formats"]["mp3v0"] == "MP3 V0"
        r = c.post(f"/api/playlists/{PID}/mixtape", json={"format": "original"}, headers=H)
        assert r.status_code == 202
        jid = r.json()["id"]
        for _ in range(100):
            st = c.get(f"/api/mixtapes/{jid}", headers=H).json()
            if st["state"] != "building":
                break
            time.sleep(0.05)
        assert st["state"] == "done"
        d = c.get(f"/api/mixtapes/{jid}/download", headers=H)
        assert d.status_code == 200 and d.content[:2] == b"PK" and "mixtape" in d.headers["content-disposition"]
        assert c.post(f"/api/playlists/{PID}/mixtape", json={"format": "x"}, headers=H).status_code == 422
        assert c.delete(f"/api/mixtapes/{jid}", headers=H).json() == {"deleted": True}
        assert c.get(f"/api/mixtapes/{jid}", headers=H).status_code == 404


# ------------------------------------------------------------------ Wrapped

def test_wrapped_numbers(env) -> None:
    mgr, db, settings, tmp = env
    db.add_local_playlist("discovery-a", "Discovery A", "discovery")
    db.set_membership("discovery-a", [tr(3), tr(4), tr(5)])
    db.update_track(IDS[0], year=1987)
    db.update_track(IDS[1], year=2004)
    with db.tx() as c:
        c.execute("""INSERT INTO library_files (path, size, mtime_ns, fmt, artists_json, title, scanned_at)
                     VALUES ('a.flac', 30000000, 1, 'flac', '["Artist 0"]', 'Song 0', 'x'),
                            ('b.mp3', 8000000, 1, 'mp3', '["Artist 0"]', 'B', 'x')""")
    from plsync.sync.weekly import song_key
    plays = {song_key("Artist 3", "Song 3"): 7, song_key("Artist 4", "Song 4"): 1}
    w = wrapped.compute(db, plays=plays)
    assert w["downloaded"] == 3 and w["discovered"] == 3
    assert w["hit_rate"] == round(1 / 3, 3) and w["top_discoveries"][0]["title"] == "Song 3"
    assert w["formats"]["flac"] == {"files": 1, "gb": 0.03} and w["decades"] == {"1980s": 1, "2000s": 1}
    assert w["top_artists"][0] == {"artist": "Artist 0", "songs": 2, "gb": 0.04}
    assert sum(d["songs"] for d in w["weekdays"]) == 3 and w["busiest_days"][0]["songs"] == 3
    assert wrapped.compute(db, plays=None)["hit_rate"] is None


def test_wrapped_route(env) -> None:
    mgr, db, settings, tmp = env

    def broken():
        raise OSError("Navidrome is down")
    with TestClient(create_app(mgr, TOKEN, song_plays=broken)) as c:
        w = c.get("/api/wrapped?days=30", headers=H).json()
        assert w["days"] == 30 and "couldn't be read" in w["note"] and w["downloaded"] == 3
    with TestClient(create_app(mgr, TOKEN, song_plays=lambda: {})) as c:
        assert c.get("/api/wrapped", headers=H).json()["note"] is None


def test_c90_has_wrapped_lines() -> None:
    lines = json.loads((Path(__file__).resolve().parents[1] / "plsync/web/static/js/mascot-lines.json").read_text(encoding="utf-8"))
    assert set(lines["wrapped"]) == {"calm", "edgy"} and all("{" in x for x in lines["wrapped"]["calm"])
