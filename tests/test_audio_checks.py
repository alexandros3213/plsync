"""v3.2 phase 4: audio checks and metadata. The fake-FLAC spectrum check on
generated audio, AcoustID, the Deezer metadata tier and peer reputation."""

from __future__ import annotations

import shutil
import subprocess
import wave
from dataclasses import replace
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from plsync.audio import verify
from plsync.audio.verify import Spectrum, analyse, check_acoustid, check_spectrum
from plsync.credentials import CredentialChecker
from plsync.discovery.sources import Deezer
from plsync.resolve.scoring import peer_penalty
from plsync.resolve.slskd_client import CandidateFake, ResolvedFile, peer_outcome
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager
from plsync.web.app import create_app
from test_phase3 import FakeMB
from test_slskd_client import FLAC_SIZE, TRACK, make_resolver, response
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

TOKEN = "t" * 32
H = {"Authorization": f"Bearer {TOKEN}"}
RNG = np.random.default_rng(7)


# ------------------------------------------------------------------ generated audio

def music(rate: int, seconds: float = 20.0, cutoff: float | None = None, slope_from: float | None = None) -> np.ndarray:
    """Noise shaped like music (falling ~3 dB/octave, so treble is quieter
    than mids), with an optional brick-wall cutoff (what an MP3 encoder
    leaves) or a gentle extra roll-off (an old, dull recording)."""
    n = int(rate * seconds)
    spec = np.fft.rfft(RNG.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / rate)
    gain = 1 / np.sqrt(np.maximum(f, 50) / 50)
    if slope_from:  # -12 dB/octave above slope_from: dull, but no hard edge
        gain = gain * np.where(f > slope_from, (slope_from / np.maximum(f, 1)) ** 2, 1)
    if cutoff:
        gain = gain * (f < cutoff)
    x = np.fft.irfft(spec * gain, n)
    x = x / np.abs(x).max() * 0.7
    # loud and quiet passages, like a song
    env = 0.6 + 0.4 * np.sin(np.linspace(0, 12 * np.pi, n)) ** 2
    return (x * env).astype(np.float32)


def write_wav(path: Path, x: np.ndarray, rate: int, width: int = 2) -> Path:
    ints = np.clip(x * (2 ** (8 * width - 1) - 1), -(2 ** (8 * width - 1)), 2 ** (8 * width - 1) - 1)
    if width == 2:
        data = ints.astype("<i2").tobytes()
    else:  # 24-bit
        i32 = ints.astype("<i4")
        data = np.frombuffer(i32.tobytes(), dtype=np.uint8).reshape(-1, 4)[:, :3].tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(data)
    return path


@pytest.mark.parametrize("rate,kw,verdict", [
    (44100, {}, "ok"),                                   # a real CD rip
    (44100, {"cutoff": 16000}, "lossy"),                 # 128 kbps MP3 made into FLAC
    (44100, {"cutoff": 19800}, "lossy"),                 # 320 kbps MP3
    (44100, {"slope_from": 5000}, "ok"),                 # dull old recording: a slope, not a wall
    (96000, {"cutoff": 22000}, "upsampled"),             # "hi-res" made from a CD
    (96000, {}, "ok"),                                   # real hi-res
])
def test_spectrum_verdicts(rate, kw, verdict) -> None:
    got = analyse(music(rate, **kw), rate)
    assert got.verdict == verdict, got
    if verdict == "lossy":
        assert abs(got.cutoff_hz - kw["cutoff"]) < 600 and "lossy" in got.label
    if verdict == "ok":
        assert got.label == ""


def test_spectrum_unknown_for_silence_and_short() -> None:
    assert analyse(np.zeros(44100 * 5, dtype=np.float32), 44100).verdict == "unknown"
    assert analyse(music(44100, seconds=0.2), 44100).verdict == "unknown"


def test_spectrum_from_wav_files(tmp_path: Path) -> None:
    real = write_wav(tmp_path / "real.wav", music(44100, 40), 44100)
    fake = write_wav(tmp_path / "fake.wav", music(44100, 40, cutoff=16000), 44100, width=3)
    assert check_spectrum(real, 40).verdict == "ok"
    got = check_spectrum(fake, 40)
    assert got.verdict == "lossy" and 15000 < got.cutoff_hz < 16600
    assert check_spectrum(tmp_path / "missing.wav", 40).verdict == "unknown"


@pytest.mark.skipif(not shutil.which("ffmpeg") and not shutil.which("flac"), reason="needs ffmpeg or flac")
def test_spectrum_from_flac(tmp_path: Path) -> None:
    wav = write_wav(tmp_path / "x.wav", music(44100, 40, cutoff=19000), 44100)
    out = tmp_path / "x.flac"
    if shutil.which("flac"):
        subprocess.run(["flac", "-s", "-f", "-o", str(out), str(wav)], check=True)
    else:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), str(out)], check=True)
    assert check_spectrum(out, 40).verdict == "lossy"


# ------------------------------------------------------------------ the resolver

LOSSY = Spectrum("lossy", 16000, "content up to 16.0 kHz, drop 60 dB")


def fake_for(monkeypatch, users: set[str]) -> None:
    """Files from these peers look like MP3s converted to FLAC."""
    def check(path: Path, length_s: float) -> Spectrum:
        return LOSSY if any(u in str(path) for u in users) else Spectrum("ok", 21900, "fine")
    monkeypatch.setattr(verify, "check_spectrum", check)


def test_fake_flac_is_rejected_and_next_peer_tried(tmp_path: Path, monkeypatch) -> None:
    fake_for(monkeypatch, {"faker"})
    resolver, api, staging = make_resolver(tmp_path, [
        response("faker", "@@a\\faker\\Rick Astley - Never Gonna Give You Up.flac", FLAC_SIZE),
        response("honest", "@@b\\honest\\Rick Astley - Never Gonna Give You Up.flac", FLAC_SIZE),
    ], {})
    seen: list[tuple[str, str]] = []
    resolver.on_peer = lambda u, o: seen.append((u, o))
    got = resolver.resolve(TRACK)
    assert got.candidate.username == "honest" and got.spectrum.verdict == "ok"
    assert ("faker", "fake") in seen and ("honest", "ok") in seen
    assert not any(p.name.endswith(".flac") and "faker" in str(p) for p in staging.rglob("*"))  # cleaned up


def test_fake_flac_kept_as_lower_quality(tmp_path: Path, monkeypatch) -> None:
    fake_for(monkeypatch, {"faker"})
    resolver, api, staging = make_resolver(tmp_path, [
        response("faker", "@@a\\faker\\Rick Astley - Never Gonna Give You Up.flac", FLAC_SIZE)], {})
    resolver.match = replace(resolver.match, fake_check="keep")
    got = resolver.resolve(TRACK)
    assert got.spectrum.verdict == "lossy"
    resolver.match = replace(resolver.match, fake_check="off")
    called = []
    monkeypatch.setattr(verify, "check_spectrum", lambda *a: called.append(1))
    assert resolver.resolve(TRACK).spectrum is None and not called


def test_kept_fake_is_lower_quality_in_the_library(settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    resolver = FakeResolver(tmp_path / "staging")
    orig = resolver.resolve

    def resolve(track, on_status=None, **kw):
        got = orig(track, on_status, **kw)
        return ResolvedFile(got.path, got.candidate, got.audio, spectrum=LOSSY)
    resolver.resolve = resolve
    mgr = SyncManager(settings, db, FakeScraper(), resolver)
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0)])
    mgr.sync()
    row = db.track_row(IDS[0])
    assert row["quality_tier"] == "fallback" and row["upgrade_at"]
    assert row["verdict"] == "lossy" and row["cutoff_hz"] == 16000
    assert "made from a lossy file" in row["quality"]
    db.close()


# ------------------------------------------------------------------ peer reputation

def test_peer_stats_penalty_and_cooldown(settings) -> None:
    db = StateDB(settings.sync.db_path)
    db.record_peer("flaky", "transfer")
    assert peer_penalty(db.peer_map()["flaky"]) == pytest.approx(25 / 4)
    db.record_peer("flaky", "ok")  # a success resets the streak
    db.record_peer("flaky", "fake")
    db.record_peer("flaky", "corrupt")
    assert db.peer_map()["flaky"]["cooldown_until"] is None
    db.record_peer("flaky", "mismatch")  # third in a row
    st = db.peer_map()["flaky"]
    assert st["cooldown_until"] and st["streak"] == 0 and st["fake"] == 1
    db.record_peer("good", "ok")
    db.record_peer("x", "bogus")  # ignored
    assert [r["username"] for r in db.worst_peers()] == ["flaky"]
    assert peer_penalty(None) == 0 and peer_penalty(db.peer_map()["good"]) == 0
    assert db.reset_peers() == 2 and db.peer_map() == {}
    db.close()


def test_reputation_reorders_and_skips_peers(tmp_path: Path, settings) -> None:
    db = StateDB(settings.sync.db_path)
    resolver, api, staging = make_resolver(tmp_path, [
        response("cooling", "@@a\\c\\Rick Astley - Never Gonna Give You Up.flac", FLAC_SIZE),
        response("shaky", "@@b\\s\\Rick Astley - Never Gonna Give You Up.flac", FLAC_SIZE),
        response("fresh", "@@c\\f\\Rick Astley - Never Gonna Give You Up.mp3", 5000, bitRate=320),
    ], {})
    for _ in range(3):
        db.record_peer("cooling", "transfer")
    db.record_peer("shaky", "corrupt")
    resolver.peer_info = db.peer_map
    ranked = resolver.find_candidates(TRACK)
    names = [c.username for c in ranked]
    assert "cooling" not in names and "shaky" in names
    shaky = next(c for c in ranked if c.username == "shaky")
    assert any("peer failed before" in n for n in shaky.notes)
    db.close()


@pytest.mark.parametrize("exc,outcome", [
    (CandidateFake("x"), "fake"),
    (Exception("size mismatch: advertised 1"), "corrupt"),
    (Exception("mutagen cannot read file: x"), "corrupt"),
    (Exception("stalled for 30s"), "transfer"),
])
def test_peer_outcome(exc, outcome) -> None:
    assert peer_outcome(exc) == outcome


# ------------------------------------------------------------------ AcoustID

def acoustid_transport(results: list[dict], status: str = "ok", error: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.acoustid.org"
        body = {"status": status, "results": results}
        if error:
            body["error"] = error
        return httpx.Response(200, json=body)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_check_acoustid(tmp_path: Path, monkeypatch) -> None:
    f = tmp_path / "a.flac"
    f.write_bytes(b"x")
    monkeypatch.setattr(verify, "fingerprint", lambda p: (200, "AQAA"))
    ok = acoustid_transport([{"score": 0.9, "recordings": [{"id": "rec-1"}]}])
    assert check_acoustid(f, "rec-1", "key", ok)[0] == "verified"
    other = acoustid_transport([{"score": 0.95, "recordings": [{"id": "rec-2"}]}])
    assert check_acoustid(f, "rec-1", "key", other)[0] == "different"
    weak = acoustid_transport([{"score": 0.4, "recordings": [{"id": "rec-2"}]}])
    assert check_acoustid(f, "rec-1", "key", weak)[0] == "unknown"
    bad = acoustid_transport([], status="error", error={"code": 4, "message": "invalid API key"})
    assert check_acoustid(f, "rec-1", "key", bad) == ("unknown", "AcoustID: invalid API key")
    assert check_acoustid(f, None, "key", ok)[0] == "unknown"
    monkeypatch.setattr(verify, "fingerprint", lambda p: None)
    assert check_acoustid(f, "rec-1", "key", ok)[1] == "fpcalc isn't installed"


def test_acoustid_different_recording_is_held(settings, tmp_path: Path, monkeypatch) -> None:
    from test_phase3 import MATCH

    db = StateDB(settings.sync.db_path)
    mb = FakeMB({IDS[0]: MATCH, IDS[1]: replace(MATCH, recording_id="rec-2")})
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"),
                      metadata_factory=lambda s: mb, acoustid_key=lambda: "k" * 10)
    mgr.add_playlist(PID)
    verdicts = {"rec-1": ("verified", "matches"), "rec-2": ("different", "a different recording")}
    monkeypatch.setattr(verify, "check_acoustid", lambda path, rec, key, client=None: verdicts[rec])
    mgr.scraper.set([tr(0), tr(1)])
    report = mgr.sync()
    a, b = db.track_row(IDS[0]), db.track_row(IDS[1])
    assert a["status"] == "done" and a["acoustid"] == "verified"
    assert b["status"] == "held" and b["acoustid"] == "different" and report.held == 1
    held = db.held_file(IDS[1])
    assert Path(held["path"]).is_file() and "AcoustID" in held["reason"]
    # switched off: not asked
    monkeypatch.setattr(verify, "check_acoustid", lambda *a, **k: pytest.fail("asked"))
    mgr.settings = replace(settings, match=replace(settings.match, acoustid_check=False))
    mgr.settings_provider = None
    assert not mgr._acoustid_hold(mgr.db.row_to_track(a), None, report)  # type: ignore[arg-type]
    db.close()


def test_acoustid_key_check() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        good = b"client=good" in request.content
        return httpx.Response(200, json={"status": "error", "error": {
            "code": 3 if good else 4, "message": "invalid fingerprint" if good else "invalid API key"}})
    checker = CredentialChecker.__new__(CredentialChecker)
    checker._client = httpx.Client(transport=httpx.MockTransport(handler))
    checker._http = lambda: checker._client
    assert checker._check_acoustid("", "good")[0] is True
    assert checker._check_acoustid("", "bad") == (False, "AcoustID says the API key is not valid")


# ------------------------------------------------------------------ Deezer metadata

def deezer_client(tracks: list[dict], details: dict[int, dict]) -> Deezer:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.deezer.com"
        if request.url.path == "/search/track":
            return httpx.Response(200, json={"data": tracks})
        tid = int(request.url.path.rsplit("/", 1)[1])
        return httpx.Response(200, json=details[tid])
    return Deezer(httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)


DZ_TRACK = {"id": 11, "title": "Song 1", "duration": 10, "artist": {"name": "Artist 1"},
            "album": {"title": "Deezer Album", "cover_xl": "https://cdn-images.dzcdn.net/images/cover/x/1000x1000.jpg"}}
DZ_DETAIL = {"id": 11, "track_position": 4, "disk_number": 1, "release_date": "2021-05-07", "isrc": "GRX",
             "album": DZ_TRACK["album"]}


def test_deezer_track_metadata() -> None:
    dz = deezer_client([{**DZ_TRACK, "id": 10, "duration": 200}, DZ_TRACK], {11: DZ_DETAIL})
    got = dz.track_metadata("Artist 1", "Song 1", 10)
    assert got == {"album": "Deezer Album", "track_number": 4, "disc_number": 1, "year": 2021, "isrc": "GRX",
                   "cover_url": DZ_TRACK["album"]["cover_xl"]}
    assert dz.track_metadata("Someone Else", "Song 1", 10) is None


def test_deezer_fills_in_after_a_musicbrainz_miss(settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    from test_phase3 import MATCH

    mb = FakeMB({IDS[0]: MATCH})
    asked: list[str] = []

    def factory():
        dz = deezer_client([DZ_TRACK], {11: DZ_DETAIL})
        orig = dz.track_metadata
        dz.track_metadata = lambda a, t, *r: asked.append(t) or orig(a, t, *r)
        return dz
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"),
                      metadata_factory=lambda s: mb, deezer_factory=factory)
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0), tr(1)])
    mgr.sync()
    a, b = db.track_row(IDS[0]), db.track_row(IDS[1])
    assert a["meta_source"] == "musicbrainz" and asked == ["Song 1"]  # only the miss goes to Deezer
    assert b["meta_source"] == "deezer" and b["album"] == "Deezer Album" and b["year"] == 2021
    assert b["track_number"] == 4 and b["dz_checked"] and b["mb_cover_url"].startswith("https://cdn-images")
    mgr.sync()
    assert asked == ["Song 1"]  # not asked twice
    db.close()


def test_deezer_backlog_for_earlier_misses(settings, tmp_path: Path) -> None:
    db = StateDB(settings.sync.db_path)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"),
                      metadata_factory=lambda s: FakeMB({}))
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(1)])
    mgr.sync()  # before Deezer existed: MusicBrainz missed it
    assert db.track_row(IDS[1])["mb_checked"] and db.track_row(IDS[1])["meta_source"] != "deezer"
    mgr.deezer_factory = lambda: deezer_client([DZ_TRACK], {11: DZ_DETAIL})
    mgr.sync()
    assert db.track_row(IDS[1])["meta_source"] == "deezer"
    mgr.settings = replace(settings, sources=replace(settings.sources, deezer_fallback=False))
    mgr.settings_provider = None
    db.update_track(IDS[1], dz_checked=None, meta_source=None)
    mgr.deezer_factory = lambda: pytest.fail("Deezer is switched off")
    mgr.sync()
    db.close()


# ------------------------------------------------------------------ settings and routes

def test_phase4_settings_and_routes(settings, tmp_path: Path) -> None:
    from plsync.settings_store import DEFS

    keys = {d.key: d for d in DEFS}
    assert keys["match.fake_check"].choices == ("reject", "keep", "off")
    assert {"match.acoustid_check", "sources.deezer_fallback"} <= set(keys)
    db = StateDB(settings.sync.db_path)
    db.record_peer("flaky", "fake")
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    with TestClient(create_app(mgr, TOKEN)) as c:
        peers = c.get("/api/peers", headers=H).json()
        assert peers[0]["username"] == "flaky" and peers[0]["bad"] == 1
        assert c.delete("/api/peers", headers=H).json() == {"reset": 1}
        assert c.get("/api/peers", headers=H).json() == []
    db.close()
    from plsync.credentials import SERVICES
    from plsync.web.app import CREDENTIAL_SERVICES

    assert "acoustid" in SERVICES and "acoustid" in CREDENTIAL_SERVICES
