"""Phase 2: not-found handling (variants, last-resort lower quality and its
upgrade, held near-matches, upload, library file, skip), folder layouts."""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path, PurePosixPath

import pytest
from fastapi.testclient import TestClient
from mutagen.flac import FLAC

from conftest import make_flac, make_mp3
from plsync.config import Settings
from plsync.models import Track
from plsync.resolve.scoring import Candidate, evaluate, transliterate, variant_queries
from plsync.resolve.slskd_client import AudioInfo, HeldFile, ResolvedFile, ResolveError
from plsync.sync.db import StateDB
from plsync.sync.manager import ManualError, SyncManager
from plsync.tagging.normalize import library_relpath
from plsync.web.app import create_app
from test_library_index import tagged_flac
from test_sync_manager import IDS, PID, FakeScraper, tr

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}


def cand(user: str = "peer", name: str = "f.flac") -> Candidate:
    return Candidate(user, name, 1, "flac", None, False, 10, True, 0, 0, 100, 100)


class ScriptedResolver:
    """resolve() behaviour per call mode: 'normal' (default rules) and
    'fallback' (relaxed rules passed in ``match``)."""

    def __init__(self, staging: Path, hold: Path) -> None:
        self.staging, self.hold = staging, hold
        self.normal: dict[str, str] = {}    # sid -> "ok" | "missing" | "held"
        self.fallback: dict[str, str] = {}  # sid -> "ok" | "missing"
        self.calls: list[tuple[str, str, bool]] = []
        self.seconds = 10.0

    def _file(self, sid: str, ext: str = "flac") -> ResolvedFile:
        self.staging.mkdir(parents=True, exist_ok=True)
        if ext == "mp3":
            path = make_mp3(self.staging / f"{sid}.mp3", self.seconds)
            return ResolvedFile(path, cand(), AudioInfo("mp3", self.seconds, 320, False))
        path = make_flac(self.staging / f"{sid}.flac", self.seconds)
        return ResolvedFile(path, cand(), AudioInfo("flac", self.seconds, None, False, 16, 44100))

    def resolve(self, track: Track, on_status=None, *, match=None, variants=False,
                hold_dir=None, exclude=frozenset()):
        sid = track.spotify_id
        mode = "fallback" if match is not None else "normal"
        self.calls.append((sid, mode, variants))
        what = (self.fallback if match is not None else self.normal).get(sid, "missing")
        if what == "ok":
            return self._file(sid, "mp3" if mode == "fallback" else "flac")
        if what == "held" and hold_dir is not None and ("peer", "near.flac") not in exclude:
            hold_dir.mkdir(parents=True, exist_ok=True)
            path = make_flac(hold_dir / f"{sid}.flac", 25)
            raise ResolveError("all candidates failed", kind="mismatch", held=HeldFile(
                path, cand(name="near.flac"), AudioInfo("flac", 25.0, None, False, 16, 44100),
                "decoded length 25.0s vs expected 10.0s"))
        raise ResolveError("no acceptable search results", kind="not_found")


@pytest.fixture
def env(settings: Settings, tmp_path: Path):
    db = StateDB(settings.sync.db_path)
    scraper = FakeScraper()
    resolver = ScriptedResolver(tmp_path / "staging", settings.sync.db_path.parent / "held")
    mgr = SyncManager(settings, db, scraper, resolver)  # type: ignore[arg-type]
    mgr.add_playlist(PID)
    yield mgr, db, scraper, resolver, settings
    db.close()


def m3u(settings: Settings) -> str:
    path = settings.sync.music_dir / "My Mix.m3u8"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def with_quality(mgr: SyncManager, **kw) -> None:
    mgr.settings = replace(mgr.settings, quality=replace(mgr.settings.quality, **kw))
    mgr.settings_provider = None


# ------------------------------------------------------------------ search variants

def test_greek_variants_and_latin_filenames_match() -> None:
    t = Track("x" * 22, ("Μαίρη Λίντα",), "Πολλές Φορές", "Τα Τραγούδια", 200_000, 0)
    assert transliterate("Πολλές Φορές") == "polles fores"
    assert transliterate("Λίντα", by_sound=False) == "linta"
    qs = variant_queries(t)
    assert "mairi lida polles fores" in qs and "mairi linta polles fores" in qs
    file = {"filename": "Music\\Mairi Linta\\03 - Polles Fores.flac", "size": 1000, "length": 200,
            "bitDepth": 16, "sampleRate": 44100}
    from plsync.config import MatchConfig
    assert isinstance(evaluate(t, {"username": "u", "hasFreeUploadSlot": True}, file, MatchConfig()),
                      Candidate)


def test_variants_only_from_the_second_attempt(env) -> None:
    mgr, db, scraper, resolver, _ = env
    with_quality(mgr, fallback="off")
    scraper.set([tr(0)])
    mgr.sync()
    db.update_track(IDS[0], next_attempt_at=None)
    mgr.sync()
    assert [c[2] for c in resolver.calls] == [False, True]


# ------------------------------------------------------------------ last-resort quality

def test_fallback_only_after_the_set_attempts_then_upgraded(env) -> None:
    mgr, db, scraper, resolver, settings = env
    with_quality(mgr, fallback_after_attempts=2, upgrade_interval_hours=24)
    resolver.fallback[IDS[0]] = "ok"
    scraper.set([tr(0)])
    mgr.sync()  # attempt 1: normal only
    assert [c[1] for c in resolver.calls] == ["normal"]
    assert db.track_row(IDS[0])["status"] == "failed"
    db.update_track(IDS[0], next_attempt_at=None)
    report = mgr.sync()  # attempt 2: normal, then the last resort
    row = db.track_row(IDS[0])
    assert [c[1] for c in resolver.calls[1:]] == ["normal", "fallback"]
    assert report.fallback == 1 and row["status"] == "done" and row["quality_tier"] == "fallback"
    assert row["quality"].startswith("mp3") and row["upgrade_at"]
    old = settings.sync.music_dir / row["file_path"]
    assert old.suffix == ".mp3" and str(PurePosixPath(row["file_path"])) in m3u(settings)
    events = db.run_events(report.run_id)
    assert events[0]["outcome"] == "fallback"

    # Not due yet: no upgrade search.
    resolver.normal[IDS[0]] = "ok"
    assert mgr.sync().upgraded == 0
    # Due: replaced by a full-quality file, the MP3 is deleted.
    db.update_track(IDS[0], upgrade_at="2000-01-01T00:00:00+00:00")
    report = mgr.sync()
    row = db.track_row(IDS[0])
    assert report.upgraded == 1 and row["quality_tier"] is None and row["file_path"].endswith(".flac")
    assert not old.exists() and (settings.sync.music_dir / row["file_path"]).exists()


def test_fallback_off_never_relaxes(env) -> None:
    mgr, db, scraper, resolver, _ = env
    with_quality(mgr, fallback="off", fallback_after_attempts=1)
    resolver.fallback[IDS[0]] = "ok"
    scraper.set([tr(0)])
    mgr.sync()
    assert all(c[1] == "normal" for c in resolver.calls)


def test_user_can_ask_for_lower_quality_now(env) -> None:
    mgr, db, scraper, resolver, _ = env
    with_quality(mgr, fallback_after_attempts=50)
    resolver.fallback[IDS[0]] = "ok"
    scraper.set([tr(0)])
    mgr.sync()
    assert mgr.retry_track(IDS[0], lower_quality=True)["done"]
    mgr.sync()
    assert db.track_row(IDS[0])["quality_tier"] == "fallback"


# ------------------------------------------------------------------ held near-matches

def test_near_match_is_held_then_accepted(env) -> None:
    mgr, db, scraper, resolver, settings = env
    with_quality(mgr, fallback="off")
    resolver.normal[IDS[0]] = "held"
    scraper.set([tr(0)])
    report = mgr.sync()
    assert report.held == 1 and db.track_row(IDS[0])["status"] == "held"
    assert mgr.audio_path(IDS[0], "held") is not None
    assert [r["spotify_id"] for r in db.attention(5)["held"]] == [IDS[0]]
    mgr.sync()  # held tracks are not searched again automatically
    assert len(resolver.calls) == 1
    assert mgr.held_decision(IDS[0], "accept")["done"]
    row = db.track_row(IDS[0])
    assert row["status"] == "done" and row["file_path"] in m3u(settings)
    assert db.held_file(IDS[0]) is None


def test_rejected_near_match_is_never_offered_again(env) -> None:
    mgr, db, scraper, resolver, _ = env
    with_quality(mgr, fallback="off")
    resolver.normal[IDS[0]] = "held"
    scraper.set([tr(0)])
    mgr.sync()
    mgr.held_decision(IDS[0], "reject")
    assert db.track_row(IDS[0])["status"] == "pending"
    assert ("peer", "near.flac") in db.rejected_files(IDS[0])
    mgr.sync()
    assert db.track_row(IDS[0])["status"] == "failed"  # searched again, file excluded


# ------------------------------------------------------------------ manual actions

def test_upload_checks_length_then_installs(env, tmp_path: Path) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0)])
    mgr.sync()
    wrong = make_flac(tmp_path / "wrong.flac", 60)
    with pytest.raises(ManualError, match="60s long"):
        mgr.use_upload(IDS[0], wrong)
    right = make_flac(tmp_path / "mine.flac", 10)
    assert mgr.use_upload(IDS[0], right, original_name="mine.flac")["done"]
    row = db.track_row(IDS[0])
    assert row["status"] == "done" and row["source"] == "upload" and row["managed"] == 1
    assert row["file_path"] in m3u(settings) and not right.exists()
    assert FLAC(settings.sync.music_dir / row["file_path"])["SPOTIFY_TRACK_ID"] == [IDS[0]]
    forced = make_flac(tmp_path / "long.flac", 60)
    assert mgr.use_upload(IDS[0], forced, force=True)["done"]


def test_use_a_library_file_skip_and_retry(env) -> None:
    mgr, db, scraper, resolver, settings = env
    tagged_flac(settings.sync.music_dir / "Elsewhere" / "x.flac", "Other", "Someone", 10)
    scraper.set([tr(0), tr(1)])
    mgr.sync()
    with pytest.raises(ManualError):
        mgr.use_library_file(IDS[0], "../outside.flac")
    assert mgr.use_library_file(IDS[0], "Elsewhere/x.flac")["done"]
    row = db.track_row(IDS[0])
    assert row["status"] == "owned" and row["managed"] == 0 and row["source"] == "library"
    assert "Elsewhere/x.flac" in m3u(settings)
    mgr.skip_track(IDS[1], "not on Soulseek")
    assert db.track_row(IDS[1])["status"] == "skipped"
    mgr.sync()
    assert db.track_row(IDS[1])["status"] == "skipped"  # not searched
    assert mgr.retry_track(IDS[1])["done"] and db.track_row(IDS[1])["status"] == "pending"
    outcomes = {e["outcome"] for r in db.recent_runs() for e in db.run_events(r["id"])}
    assert {"skipped", "owned"} <= outcomes


def test_actions_during_a_sync_are_queued(env, tmp_path: Path) -> None:
    mgr, db, scraper, resolver, settings = env
    scraper.set([tr(0)])
    mgr.sync()
    mgr._lock.acquire()
    try:
        r = mgr.skip_track(IDS[0], "later")
        assert r["done"] is False and "applied as soon as it finishes" in r["message"]
        assert db.track_row(IDS[0])["status"] == "failed"
    finally:
        mgr._lock.release()
    mgr.sync()
    assert db.track_row(IDS[0])["status"] == "skipped"


# ------------------------------------------------------------------ layouts

def test_layouts() -> None:
    t = tr(0)
    assert str(library_relpath(t, "flac")) == "Artist 0/Album 0/01 - Song 0.flac"
    assert str(library_relpath(t, "flac", "album")) == "Artist 0 - Album 0/01 - Song 0.flac"
    assert str(library_relpath(t, "flac", "artist")) == "Artist 0/Song 0.flac"
    assert str(library_relpath(t, "flac", "playlist", "My Mix")) == "My Mix/Artist 0 - Song 0.flac"
    assert str(library_relpath(t, "flac", "playlist", None)) == "Artist 0/Album 0/01 - Song 0.flac"


def test_changing_the_layout_moves_downloads_but_not_owned_files(env) -> None:
    mgr, db, scraper, resolver, settings = env
    mine = tagged_flac(settings.sync.music_dir / "XENITEMENA" / "Song 1.flac", "Song 1", "Artist 1", 10)
    resolver.normal[IDS[0]] = "ok"
    scraper.set([tr(0), tr(1)])
    mgr.sync()
    assert db.track_row(IDS[0])["file_path"] == "Artist 0/Album 0/01 - Song 0.flac"
    mgr.settings = replace(mgr.settings, library=replace(mgr.settings.library, layout="playlist"))
    mgr.sync()
    assert db.track_row(IDS[0])["file_path"] == "My Mix/Artist 0 - Song 0.flac"
    assert mine.exists() and db.track_row(IDS[1])["file_path"] == "XENITEMENA/Song 1.flac"
    assert "My Mix/Artist 0 - Song 0.flac" in m3u(settings)


# ------------------------------------------------------------------ web

def test_web_upload_attention_audio_and_search(env, tmp_path: Path) -> None:
    mgr, db, scraper, resolver, settings = env
    tagged_flac(settings.sync.music_dir / "Lib" / "Song Zero.flac", "Song Zero", "Artist 0", 10)
    with_quality(mgr, fallback="off")
    scraper.set([tr(0), tr(2)])
    mgr.sync()
    with TestClient(create_app(mgr, TOKEN)) as c:
        a = c.get("/api/attention", headers=H).json()
        assert a["counts"]["failed"] == 2 and {"held", "fallback", "skipped", "owned"} <= set(a)
        found = c.get("/api/library/search", params={"q": "song zero"}, headers=H).json()
        assert [f["path"] for f in found] == ["Lib/Song Zero.flac"]
        body = make_flac(tmp_path / "u.flac", 10).read_bytes()
        r = c.put(f"/api/tracks/{IDS[2]}/upload", params={"filename": "u.flac"}, content=body, headers=H)
        assert r.status_code == 200 and r.json()["done"], r.text
        bad = c.put(f"/api/tracks/{IDS[0]}/upload", params={"filename": "x.wav"}, content=b"x", headers=H)
        assert bad.status_code == 422
        long = make_flac(tmp_path / "l.flac", 50).read_bytes()
        r = c.put(f"/api/tracks/{IDS[0]}/upload", params={"filename": "l.flac"}, content=long, headers=H)
        assert r.status_code == 422 and "use anyway" in r.json()["detail"]
        assert not list((settings.sync.db_path.parent / "uploads").glob("*"))  # cleaned up
        audio = c.get(f"/api/tracks/{IDS[2]}/audio", headers=H)
        assert audio.status_code == 200 and audio.content[:4] == b"fLaC"
        assert c.get(f"/api/tracks/{IDS[0]}/audio", headers=H).status_code == 404
        assert c.post(f"/api/tracks/{IDS[0]}/skip", json={"reason": "x"}, headers=H).json()["done"]
        assert c.post(f"/api/tracks/{IDS[0]}/retry", json={"lower_quality": True}, headers=H).status_code == 200
        assert c.get(f"/api/tracks/{IDS[0]}/preview", headers=H).status_code == 404
    for _ in range(100):
        if not mgr.busy:
            break
        time.sleep(0.02)
