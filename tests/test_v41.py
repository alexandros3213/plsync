"""v4.1 (vision5): files carry song metadata only, Clean tags, schema 12,
quality labels for your own files, weekly copy names."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from mutagen.flac import FLAC, MetadataBlock, Picture
from mutagen.id3 import APIC, COMM, ID3, TENC, TSSE, TXXX, USLT

from conftest import make_flac, make_mp3, with_sync
from plsync.sync.db import SCHEMA_VERSION, StateDB
from plsync.sync.manager import SyncManager
from plsync.tagging.normalize import NEUTRAL_VENDOR, install, write_tags
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

FLAC_ALLOWED = {"artist", "albumartist", "title", "album", "tracknumber", "discnumber", "date",
                "spotify_track_id", "musicbrainz_trackid", "musicbrainz_albumid",
                "musicbrainz_releasegroupid", "musicbrainz_artistid"}


def dirty_flac(path: Path) -> Path:
    make_flac(path, 2)
    a = FLAC(path)
    a["COMMENT"] = ["ripped by someuser for the crew"]
    a["ENCODED_BY"] = ["someuser"]
    a["LYRICS"] = ["the uploader's lyrics"]
    a["REPLAYGAIN_TRACK_GAIN"] = ["-6.1 dB"]
    a["SOURCE_PATH"] = ["D:/rips/someuser/a.flac"]
    a.tags.vendor = "someuser's encoder 9000"
    for kind, desc in ((3, "front"), (4, "back of the case, scanned by someuser"), (0, "other")):
        pic = Picture()
        pic.type, pic.mime, pic.desc, pic.data = kind, "image/png", desc, b"\x89PNG\r\n\x1a\n" + bytes([kind]) * 32
        a.add_picture(pic)
    app = MetadataBlock(b"riprlog-data-from-someuser")
    app.code = 2  # APPLICATION
    a.metadata_blocks.append(app)
    a.save()
    return path


def dirty_mp3(path: Path) -> Path:
    make_mp3(path, 2)
    t = ID3()
    t.add(COMM(encoding=3, lang="eng", desc="", text=["ripped by someuser"]))
    t.add(TENC(encoding=3, text=["someuser"]))
    t.add(TSSE(encoding=3, text=["LAME 3.100 -V0"]))
    t.add(TXXX(encoding=3, desc="SOURCE_PATH", text=["D:/rips/someuser/a.mp3"]))
    t.add(USLT(encoding=3, lang="eng", desc="", text="the uploader's lyrics"))
    t.add(APIC(encoding=3, mime="image/png", type=3, desc="front", data=b"\x89PNG\r\n\x1a\n" + b"\x03" * 32))
    t.add(APIC(encoding=3, mime="image/png", type=4, desc="back, by someuser", data=b"\x89PNG\r\n\x1a\n" + b"\x04" * 32))
    t.save(path)
    return path


def test_install_keeps_only_song_metadata(tmp_path: Path) -> None:
    lib = tmp_path / "lib"
    rel = install(dirty_flac(tmp_path / "a.flac"), tr(0), lib)
    a = FLAC(lib.joinpath(*rel.parts))
    assert set(a.tags.keys()) <= FLAC_ALLOWED
    assert a.tags.vendor == NEUTRAL_VENDOR
    assert [(p.type, p.desc) for p in a.pictures] == [(3, "Cover")]  # the front cover, re-described
    assert not any(getattr(b, "code", None) == 2 for b in a.metadata_blocks)
    assert b"someuser" not in lib.joinpath(*rel.parts).read_bytes()

    rel = install(dirty_mp3(tmp_path / "b.mp3"), tr(1), lib)
    path = lib.joinpath(*rel.parts)
    t = ID3(path)
    assert {k.split(":")[0] for k in t.keys()} <= {"TPE1", "TPE2", "TIT2", "TALB", "TRCK", "TPOS", "TDRC",
                                                    "TXXX", "UFID", "APIC"}
    assert [f.desc for f in t.getall("TXXX")] == ["SPOTIFY_TRACK_ID"]
    assert [(f.type, f.desc) for f in t.getall("APIC")] == [(3, "Cover")]
    assert b"someuser" not in path.read_bytes()


def test_fetched_cover_replaces_every_picture(tmp_path: Path) -> None:
    cover = b"\xff\xd8\xff\xe0" + b"\x00" * 64
    f = dirty_flac(tmp_path / "a.flac")
    write_tags(f, tr(0), cover)
    pics = FLAC(f).pictures
    assert len(pics) == 1 and pics[0].data == cover and pics[0].type == 3


@pytest.fixture
def mgr(settings, tmp_path: Path):
    s = with_sync(settings)
    db = StateDB(s.sync.db_path)
    m = SyncManager(s, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
    yield m, db, s
    db.close()


def test_new_downloads_are_marked_clean(mgr) -> None:
    m, db, _ = mgr
    m.add_playlist(PID)
    m.scraper.set([tr(0)])
    m.sync()
    row = db.track_row(IDS[0])
    assert row["status"] == "done" and row["tags_clean"] and row["lyrics_by"] is None
    assert m.clean_tags_status()["todo"] == 0


def test_clean_tags_job_rewrites_old_files(mgr) -> None:
    m, db, s = mgr
    m.add_playlist(PID)
    m.scraper.set([tr(0), tr(1)])
    m.sync()
    # as if downloaded before v4.1: dirty tags, an upgrade note, plugin lyrics on one
    for i in (0, 1):
        path = m._abs(db.track_row(IDS[i])["file_path"])
        a = FLAC(path)
        a["COMMENT"] = ["plsync:upgraded 2026-11-20"] if i == 0 else ["from someuser"]
        a["LYRICS"] = [f"lyrics {i}"]
        a.save()
    with sqlite3.connect(s.sync.db_path) as c:
        c.execute("UPDATE tracks SET tags_clean=NULL")
    db.plugin_put("lyrics", f"song:{IDS[1]}", json.dumps({"written": ["lrc", "tag"]}))
    assert m.clean_tags_status()["todo"] == 2
    rows = db.query("SELECT * FROM tracks WHERE tags_clean IS NULL")  # what start_clean_tags() does, without a thread
    m._clean_job = {"running": True, "done": 0, "total": len(rows), "failed": 0, "message": None}
    m._clean_tags(rows)
    assert m.clean_tags_status()["todo"] == 0 and m._clean_job["failed"] == 0
    a0 = FLAC(m._abs(db.track_row(IDS[0])["file_path"]))
    a1 = FLAC(m._abs(db.track_row(IDS[1])["file_path"]))
    assert "COMMENT" not in a0 and "LYRICS" not in a0          # uploader's lyrics: gone
    assert a1["LYRICS"] == ["lyrics 1"]                          # the lyrics plugin's: kept
    assert db.track_row(IDS[0])["upgraded_at"] == "2026-11-20"  # the note moved into the database
    assert db.track_row(IDS[1])["lyrics_by"] == "lyrics"


def test_schema_12_migration_sets_fast_for_discover(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    db = StateDB(path)
    db.add_local_playlist("discovery-a", "Discovery A", "discovery")
    db.close()
    with sqlite3.connect(path) as c:  # back to an 11 database without the new columns
        c.execute("ALTER TABLE playlists DROP COLUMN fast")
        c.execute("INSERT INTO playlists (id, url, name, added_at, kind) VALUES ('sp1', 'u', 'Mine', 'x', 'spotify')")
        c.execute("PRAGMA user_version = 11")
    db = StateDB(path)
    try:
        assert db.schema_version == SCHEMA_VERSION >= 12
        fast = {r["id"]: r["fast"] for r in db.playlists()}
        assert fast == {"discovery-a": 1, "sp1": 0}
    finally:
        db.close()


# ------------------------------------------------------------------ fast playlists

class RecordingResolver(FakeResolver):
    """Returns an MP3 when asked with fast rules (mp3 first), else FLAC."""

    def __init__(self, staging: Path) -> None:
        super().__init__(staging)
        self.matches: dict[str, object] = {}

    def resolve(self, track, on_status=None, **opts):
        from plsync.resolve.scoring import Candidate
        from plsync.resolve.slskd_client import AudioInfo, ResolvedFile
        self.matches[track.spotify_id] = opts.get("match")
        m = opts.get("match")
        if m is not None and m.format_order[0] == "mp3":
            self.staging.mkdir(parents=True, exist_ok=True)
            path = make_mp3(self.staging / f"{track.spotify_id}.mp3", 10)
            cand = Candidate("u", "f.mp3", 1, "mp3", 320, False, 10, True, 0, 0, 100, 100)
            return ResolvedFile(path, cand, AudioInfo("mp3", 10.0, 320, False))
        return super().resolve(track, on_status, **opts)


def test_fast_playlist_takes_mp3_first_and_marks_it_for_upgrade(settings, tmp_path: Path) -> None:
    s = with_sync(settings)
    db = StateDB(s.sync.db_path)
    try:
        res = RecordingResolver(tmp_path / "staging")
        m = SyncManager(s, db, FakeScraper(), res)
        m.add_playlist(PID)                                   # a normal playlist: songs 0 and 1
        m.scraper.set([tr(0), tr(1)])
        db.add_local_playlist("discovery-a", "Discovery A", "discovery")  # fast by default
        assert db.playlist("discovery-a")["fast"] == 1 and db.playlist(PID)["fast"] == 0
        db.set_membership("discovery-a", [tr(1), tr(2)])      # song 1 is in both
        m.sync()
        assert res.matches[IDS[0]] is None                     # normal
        assert res.matches[IDS[1]] is None                     # also in a normal playlist: full quality
        fast = res.matches[IDS[2]]
        assert fast is not None and fast.format_order[0] == "mp3" and fast.fake_check == "off"
        row = db.track_row(IDS[2])
        assert row["status"] == "done" and row["quality_tier"] == "fallback" and row["upgrade_at"]
        assert db.track_row(IDS[0])["quality_tier"] is None
    finally:
        db.close()


def test_fast_switch_route(settings, tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from plsync.web.app import create_app
    s = with_sync(settings)
    db = StateDB(s.sync.db_path)
    try:
        m = SyncManager(s, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
        m.add_playlist(PID)
        with TestClient(create_app(m, "t" * 20)) as c:
            h = {"Authorization": "Bearer " + "t" * 20}
            assert c.post(f"/api/playlists/{PID}/fast", json={"fast": True}, headers=h).json()["fast"] is True
            assert db.playlist(PID)["fast"] == 1
            assert c.post("/api/playlists/nope/fast", json={"fast": True}, headers=h).status_code == 404
            pl = c.get("/api/playlists", headers=h).json()[0]
            assert pl["fast"] == 1 and "owned_review" in pl
    finally:
        db.close()


# ------------------------------------------------------------------ C-90: messages, sides

def test_count_unread_slskd_messages() -> None:
    from plsync.resolve.slskd_client import count_unread
    assert count_unread([]) == 0
    assert count_unread([{"username": "a", "unAcknowledgedMessageCount": 2},
                         {"username": "b", "unAcknowledgedMessageCount": 0},
                         {"username": "c", "hasUnAcknowledgedMessages": True}]) == 3
    assert count_unread([{"username": "d", "messages": [{"acknowledged": False, "direction": "In"},
                                                        {"acknowledged": False, "direction": "Out"},
                                                        {"acknowledged": True}]}]) == 1
    assert count_unread({"x": {"unAcknowledgedMessageCount": 1}}) == 1
    assert count_unread("nonsense") == 0


def test_messages_route_and_tape_side(settings, tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from plsync.web.app import create_app
    s = with_sync(settings)
    db = StateDB(s.sync.db_path)
    try:
        m = SyncManager(s, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
        h = {"Authorization": "Bearer " + "t" * 20}
        with TestClient(create_app(m, "t" * 20, slskd_messages=lambda: 4)) as c:
            assert c.get("/api/slskd/messages", headers=h).json()["unread"] == 4
            assert c.get("/api/mascot", headers=h).json()["state"]["side"] == "A"
            r = c.post("/api/mascot/event", json={"kind": "flip"}, headers=h).json()
            assert r["state"]["side"] == "B" and r["state"]["flips"] == 1
            assert c.post("/api/mascot/event", json={"kind": "flip"}, headers=h).json()["state"]["side"] == "A"

        def down() -> int:
            raise OSError("slskd is down")
        with TestClient(create_app(m, "t" * 20, slskd_messages=down)) as c:
            assert c.get("/api/slskd/messages", headers=h).json()["unread"] is None
    finally:
        db.close()


# ------------------------------------------------------------------ UI plugins, the bundled plugins

def test_bundled_plugins_load_and_ui_plugins_are_listed(settings, tmp_path: Path) -> None:
    import shutil
    from fastapi.testclient import TestClient
    from plsync.plugins import PluginHost
    from plsync.web.app import create_app
    root = Path(__file__).resolve().parents[1]
    s = with_sync(settings)
    db = StateDB(s.sync.db_path)
    try:
        plugins_dir = tmp_path / "plugins"
        for name in ("cd-mascot", "my-plugin"):
            shutil.copytree(root / "plugins" / name, plugins_dir / name)
        host = PluginHost(db, plugins_dir, tmp_path / "plugin-data", music_dir=lambda: s.sync.music_dir)
        host.start()
        for name in ("cd-mascot", "my-plugin"):
            d = host.set_enabled(name, True)
            assert d["state"] == "on" and d["has_ui"] and not d["problems"], d
        m = SyncManager(s, db, FakeScraper(), FakeResolver(tmp_path / "staging"))
        h = {"Authorization": "Bearer " + "t" * 20}
        with TestClient(create_app(m, "t" * 20, plugins=host)) as c:
            ui = c.get("/api/plugins/ui", headers=h).json()
            assert {p["id"] for p in ui} == {"cd-mascot", "my-plugin"}
            assert next(p for p in ui if p["id"] == "cd-mascot")["settings"]["talk_to_c90"] is True
            assert c.get("/api/plugins/cd-mascot/static/cd.json", headers=h).json()["tags"]["spin"]["row"] == 1
            assert c.get("/api/plugins/my-plugin/r/status", headers=h).json() == {"count": 0, "last": None}
            guide = c.get("/api/plugins/guide.md", headers=h)
            assert guide.status_code == 200 and "static/ui.js" in guide.text
            z = c.get("/api/plugins/template.zip", headers=h)
            import io
            import zipfile
            names = set(zipfile.ZipFile(io.BytesIO(z.content)).namelist())
            assert {"my-plugin/plugin.json", "my-plugin/plugin.py", "my-plugin/static/ui.js", "my-plugin/GUIDE.md"} <= names
            host.set_enabled("cd-mascot", False)
            assert [p["id"] for p in c.get("/api/plugins/ui", headers=h).json()] == ["my-plugin"]
        host.stop()
    finally:
        db.close()


# ------------------------------------------------------------------ your own slskd (no bundled one)

def test_slskd_check_needs_its_downloads_folder(settings, tmp_path: Path) -> None:
    import httpx
    from plsync.credentials import CredentialChecker
    db = StateDB(tmp_path / "c.db")
    folder = tmp_path / "downloads"
    checker = CredentialChecker(
        db, lambda: settings, lambda s: ("http://slskd:5030", "good") if s == "slskd" else (None, None),
        client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"version": {"full": "0.25.1"}}))),
        staging_dir=lambda: folder)
    r = checker.check("slskd")
    assert not r["ok"] and "SLSKD_DOWNLOADS_PATH" in r["message"]
    folder.mkdir()
    assert checker.check("slskd")["ok"]
    db.close()


def test_slskd_ready_without_slskd_and_without_soulseek_login(settings, monkeypatch) -> None:
    from dataclasses import replace
    from plsync import main
    no_key = replace(settings, slskd=replace(settings.slskd, api_key=""))
    ok, why = main._slskd_ready(no_key)
    assert not ok and "Credentials > slskd" in why

    class FakeClient:
        def __init__(self, cfg) -> None: ...
        def server_state(self): return {"isLoggedIn": False, "state": "Disconnected"}
        def connect(self, **_): raise AssertionError("no web login: plsync must not try to log slskd in")
        def close(self): ...
    monkeypatch.setattr(main, "SlskdConfigClient", FakeClient)
    keyed = replace(settings, slskd=replace(settings.slskd, api_key="k" * 20, web_user="", web_password=""))
    ok, why = main._slskd_ready(keyed)
    assert not ok and "slskd's own settings" in why


def test_retag_in_place_keeps_the_files_own_cover(tmp_path: Path) -> None:
    """Regression (found on the Pi): retags write a ".retag" temp copy, and the
    file's own cover was looked up by the file name, so it was dropped."""
    from plsync.tagging.normalize import retag_in_place
    flac = dirty_flac(tmp_path / "a.flac")
    mp3 = dirty_mp3(tmp_path / "b.mp3")
    retag_in_place(flac, tr(0))
    retag_in_place(mp3, tr(1))
    pics = FLAC(flac).pictures
    assert [(p.type, p.desc) for p in pics] == [(3, "Cover")] and pics[0].data.endswith(bytes([3]) * 32)
    apic = ID3(mp3).getall("APIC")
    assert [(f.type, f.desc) for f in apic] == [(3, "Cover")] and apic[0].data.endswith(b"\x03" * 32)
