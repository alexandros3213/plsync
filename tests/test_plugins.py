"""Phase 6: the plugin system and the lyrics plugin."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from conftest import make_flac, make_mp3
from plsync.plugins import PluginHost
from plsync.plugins.api import PermissionDenied
from plsync.plugins.manifest import ManifestError, load_manifest
from plsync.plugins.tags import write_lyrics
from plsync.sync.db import StateDB
from plsync.sync.manager import SyncManager, move_song_file, remove_song_file
from plsync.tagging.normalize import write_tags
from plsync.web.app import create_app
from test_sync_manager import IDS, PID, FakeResolver, FakeScraper, tr

REPO = Path(__file__).resolve().parents[1]
LYRICS_SRC = REPO / "plugins" / "lyrics"
TOKEN = "p" * 24
H = {"Authorization": f"Bearer {TOKEN}"}

sys.path.insert(0, str(LYRICS_SRC))
import align  # noqa: E402  (the lyrics plugin's own modules, for unit tests)
import lrc  # noqa: E402
from lrclib import Lookup  # noqa: E402


def manifest(pid: str = "demo", **kw) -> dict:
    base = {"id": pid, "name": "Demo", "version": "0.1", "api_version": 1,
            "permissions": {"network": ["example.org"], "music": "write"},
            "settings": [{"key": "greeting", "type": "text", "label": "Greeting", "default": "hi"},
                         {"key": "times", "type": "int", "label": "Times", "default": 2, "min": 1, "max": 5}]}
    base.update(kw)
    return base


DEMO = '''
def register(api):
    seen = []
    api.seen = seen

    @api.on("sync_started")
    def started(run_id, trigger, **_):
        seen.append(("started", trigger))

    @api.on("track_installed")
    def installed(song, **_):
        seen.append(("installed", song["id"], song["managed"], song["path"]))
        if api.setting("greeting") == "boom":
            raise ValueError("kaboom")

    @api.on("sync_finished")
    def finished(status, **_):
        seen.append(("finished", status))

    @api.route("echo", methods=("GET", "POST"))
    def echo(query, body):
        if query.get("fail"):
            raise api.Error(409, "not now")
        return {"query": query, "body": body, "greeting": api.setting("greeting"), "stored": api.get("n", 0)}

    @api.route("count", methods=("POST",))
    def count(query, body):
        api.put("n", api.get("n", 0) + 1)
        return {"n": api.get("n")}

    @api.every(30)
    def tick():
        seen.append(("tick",))
'''


def write_plugin(root: Path, pid: str = "demo", code: str = DEMO, **kw) -> Path:
    folder = root / pid
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "plugin.json").write_text(json.dumps(manifest(pid, **kw)), encoding="utf-8")
    (folder / "plugin.py").write_text(code, encoding="utf-8")
    return folder


@pytest.fixture
def env(settings, tmp_path: Path):
    db = StateDB(settings.sync.db_path)
    plugins_dir = tmp_path / "plugins"
    host = PluginHost(db, plugins_dir, tmp_path / "plugin-data", music_dir=lambda: settings.sync.music_dir)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging"))

    def on_event(event, data):
        if event == "track_installed":
            data = {"song": host.song(data["song_id"])}
        host.emit(event, data)
    mgr.on_event = on_event
    yield host, mgr, db, plugins_dir
    host.stop()
    db.close()


# ------------------------------------------------------------------ manifest

def test_manifest_ok(tmp_path: Path) -> None:
    m = load_manifest(write_plugin(tmp_path))
    assert (m.id, m.name, m.api_version, m.music) == ("demo", "Demo", 1, "write")
    assert m.defaults() == {"greeting": "hi", "times": 2}
    assert m.allows_host("example.org") and m.allows_host("api.example.org") and not m.allows_host("evil.org")
    assert not m.allows_host("example.org.evil.com")


def test_manifest_problems_are_all_listed(tmp_path: Path) -> None:
    folder = tmp_path / "broken"
    folder.mkdir()
    (folder / "plugin.json").write_text(json.dumps({
        "id": "Other", "version": "1", "api_version": 2, "permissions": {"network": ["http://x"], "music": "all"},
        "settings": [{"key": "n", "type": "int", "default": 9, "max": 5}, {"key": "Bad Key", "type": "bool"}]}))
    with pytest.raises(ManifestError) as err:
        load_manifest(folder)
    text = " | ".join(err.value.problems)
    for bit in ('"id"', '"name" is missing', "api_version", "permissions.network", "permissions.music",
                "default doesn't fit", '"key"', "plugin.py is missing"):
        assert bit in text, bit
    with pytest.raises(ManifestError, match="missing"):
        load_manifest(tmp_path / "nothing-here")


# ------------------------------------------------------------------ host

def test_hooks_run_for_a_sync(env) -> None:
    host, mgr, db, plugins_dir = env
    write_plugin(plugins_dir)
    host.start()
    assert host.list()[0]["state"] == "off" and not host.loaded
    host.set_enabled("demo", True)
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0), tr(1)])
    mgr.sync()
    assert host.wait_idle()
    seen = host.loaded["demo"].api.seen
    assert seen[0] == ("started", "manual") and seen[-1] == ("finished", "ok")
    installed = [s for s in seen if s[0] == "installed"]
    assert {s[1] for s in installed} == {IDS[0], IDS[1]}
    assert all(s[2] is True and Path(s[3]).is_file() for s in installed)
    d = host.describe("demo")
    assert d["hooks"] == ["sync_finished", "sync_started", "track_installed"] and d["jobs"] == [30.0]


def test_enabled_plugins_load_at_start_and_safe_mode(env) -> None:
    host, _mgr, db, plugins_dir = env
    write_plugin(plugins_dir)
    db.set_plugin_state("demo", enabled=1)
    host.start()
    assert "demo" in host.loaded
    safe = PluginHost(db, plugins_dir, plugins_dir.parent / "pd", music_dir=lambda: plugins_dir, safe_mode=True)
    safe.start()
    assert not safe.loaded and safe.list()[0]["id"] == "demo"
    with pytest.raises(ValueError, match="PLSYNC_PLUGINS=off"):
        safe.set_enabled("demo", True)
    safe.stop()


def test_errors_switch_a_plugin_off(env) -> None:
    host, _mgr, db, plugins_dir = env
    write_plugin(plugins_dir)
    host.start()
    host.set_enabled("demo", True)
    host.set_settings("demo", {"greeting": "boom"})
    song = {"id": "x", "managed": True, "path": None}
    for _ in range(4):
        host.emit("track_installed", {"song": song})
    assert host.wait_idle() and "demo" in host.loaded
    assert "ValueError: kaboom (plugin.py:" in db.plugin_state("demo")["last_error"]
    host.emit("track_installed", {"song": song})
    assert host.wait_idle()
    assert "demo" not in host.loaded
    d = host.describe("demo")
    assert d["state"] == "error" and "5 errors in a row" in d["disabled_reason"]
    assert any("kaboom" in r["message"] for r in db.plugin_log("demo"))
    host.set_settings("demo", {"greeting": "hi"})
    assert host.set_enabled("demo", True)["state"] == "on"  # switching on again clears it


def test_a_broken_plugin_does_not_start(env) -> None:
    host, _mgr, db, plugins_dir = env
    write_plugin(plugins_dir, code="def register(api):\n    raise RuntimeError('no config')\n")
    write_plugin(plugins_dir, "noreg", code="x = 1\n")
    (plugins_dir / "junk").mkdir()
    host.start()
    with pytest.raises(RuntimeError, match="no config"):
        host.set_enabled("demo", True)
    assert db.plugin_state("demo")["enabled"] == 0 and host.describe("demo")["state"] == "error"
    with pytest.raises(RuntimeError, match="no register"):
        host.set_enabled("noreg", True)
    junk = host.describe("junk")
    assert junk["state"] == "invalid" and "plugin.json is missing" in junk["problems"]
    with pytest.raises(ValueError):
        host.set_enabled("junk", True)


def test_settings_are_checked(env) -> None:
    host, _mgr, _db, plugins_dir = env
    write_plugin(plugins_dir)
    host.start()
    with pytest.raises(ValueError, match="at most 5"):
        host.set_settings("demo", {"times": 9})
    with pytest.raises(ValueError, match="not a setting"):
        host.set_settings("demo", {"nope": 1})
    host.set_settings("demo", {"times": "4"})
    assert host.settings_for("demo") == {"greeting": "hi", "times": 4}


def test_network_permission(env) -> None:
    host, _mgr, _db, plugins_dir = env
    asked = []
    host.http_transport = httpx.MockTransport(lambda r: asked.append(str(r.url)) or httpx.Response(200, json={"ok": 1}))
    write_plugin(plugins_dir)
    host.start()
    host.set_enabled("demo", True)
    api = host.loaded["demo"].api
    assert api.http.get("https://api.example.org/x").json() == {"ok": 1}
    assert "plsync/" in api.http._client.headers["user-agent"] and "@" not in api.http._client.headers["user-agent"]
    with pytest.raises(PermissionDenied):
        api.http.get("https://evil.org/steal")
    assert asked == ["https://api.example.org/x"]


def test_music_permissions_and_own_files(env, settings) -> None:
    host, mgr, db, plugins_dir = env
    write_plugin(plugins_dir)
    write_plugin(plugins_dir, "reader", permissions={"network": [], "music": "read"})
    host.start()
    host.set_enabled("demo", True)
    host.set_enabled("reader", True)
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0)])
    mgr.sync()
    api, reader = host.loaded["demo"].api, host.loaded["reader"].api
    song = api.song(IDS[0])
    lrc_path = api.write_sidecar(song, ".lrc", "[00:01.00]hello\n")
    assert lrc_path == Path(song["path"]).with_suffix(".lrc") and lrc_path.read_text() == "[00:01.00]hello\n"
    with pytest.raises(ValueError):
        api.write_sidecar(song, ".sh", "rm -rf /")
    with pytest.raises(PermissionDenied):
        reader.write_sidecar(song, ".lrc", "x")
    assert reader.songs()[0]["id"] == IDS[0]
    db.update_track(IDS[0], managed=0)  # now it is "your own file"
    with pytest.raises(PermissionDenied, match="never your own files"):
        api.write_lyrics(IDS[0], plain="la la")


# ------------------------------------------------------------------ sidecar files follow their song

def test_sidecars_move_and_go_with_the_song(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    song = make_flac(tmp_path / "a" / "Song.flac", 1)
    song.with_suffix(".lrc").write_text("x")
    dest = tmp_path / "b" / "New name.flac"
    dest.parent.mkdir()
    move_song_file(song, dest)
    assert dest.is_file() and dest.with_suffix(".lrc").read_text() == "x" and not song.with_suffix(".lrc").exists()
    remove_song_file(dest)
    assert not dest.exists() and not dest.with_suffix(".lrc").exists()


def test_removed_song_takes_its_lyrics_file(env, settings, tmp_path: Path) -> None:
    from conftest import with_sync
    _host, _mgr, db, _plugins_dir = env
    settings = with_sync(settings, delete_removed=True)
    mgr = SyncManager(settings, db, FakeScraper(), FakeResolver(tmp_path / "staging2"))
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(i) for i in range(5)])
    mgr.sync()
    path = settings.sync.music_dir / db.track_row(IDS[0])["file_path"]
    path.with_suffix(".lrc").write_text("[00:01.00]x\n")
    mgr.scraper.set([tr(i) for i in range(1, 5)])
    mgr.sync()
    if not settings.sync.delete_removed:
        pytest.skip("this configuration keeps removed files")
    assert not path.exists() and not path.with_suffix(".lrc").exists()


def test_plsync_retag_keeps_plugin_lyrics_only(tmp_path: Path) -> None:
    """A plugin's lyrics survive plsync's retags (keep_lyrics, set when a
    plugin wrote them); lyrics that came with a download do not (v4.1)."""
    flac = make_flac(tmp_path / "s.flac", 2)
    mp3 = make_mp3(tmp_path / "s.mp3", 2)
    for f in (flac, mp3):
        write_lyrics(f, lrc="[00:01.00]one\n", synced=[(1.0, "one")])
        write_tags(f, tr(0), keep_lyrics=True)  # plsync rewrites all its tags (a move or new metadata)
    from mutagen.flac import FLAC
    from mutagen.id3 import ID3
    assert FLAC(flac)["LYRICS"] == ["[00:01.00]one\n"] and FLAC(flac)["TITLE"] == ["Song 0"]
    id3 = ID3(mp3)
    assert id3.getall("USLT")[0].text == "[00:01.00]one\n" and id3.getall("SYLT")[0].text == [("one", 1000)]
    for f in (flac, mp3):
        write_tags(f, tr(0))  # lyrics no plugin wrote: dropped
    assert "LYRICS" not in FLAC(flac) and ID3(mp3).getall("USLT") == [] and ID3(mp3).getall("SYLT") == []


# ------------------------------------------------------------------ web

def test_plugin_routes(env, settings) -> None:
    host, mgr, db, plugins_dir = env
    write_plugin(plugins_dir)
    write_plugin(plugins_dir, "panelled")
    (plugins_dir / "panelled" / "static").mkdir()
    (plugins_dir / "panelled" / "static" / "panel.js").write_text("export default () => {};")
    host.start()
    with TestClient(create_app(mgr, TOKEN, plugins=host)) as c:
        assert c.get("/api/plugins").status_code == 401
        body = c.get("/api/plugins", headers=H).json()
        assert [p["id"] for p in body["plugins"]] == ["demo", "panelled"] and body["api_version"] == 1
        assert c.get("/api/plugins/demo/r/echo", headers=H).status_code == 404  # off
        r = c.post("/api/plugins/demo/enabled", json={"enabled": True}, headers=H)
        assert r.status_code == 200 and r.json()["state"] == "on"
        r = c.post("/api/plugins/demo/r/echo?a=1", json={"x": [1, 2]}, headers=H)
        assert r.json() == {"query": {"a": "1"}, "body": {"x": [1, 2]}, "greeting": "hi", "stored": 0}
        assert c.post("/api/plugins/demo/r/count", headers=H).json() == {"n": 1}
        r = c.get("/api/plugins/demo/r/echo?fail=1", headers=H)
        assert r.status_code == 409 and r.json()["detail"] == "not now"
        assert c.delete("/api/plugins/demo/r/count", headers=H).status_code == 404
        r = c.put("/api/plugins/demo/settings", json={"values": {"times": 99}}, headers=H)
        assert r.status_code == 422 and "at most 5" in r.json()["detail"]
        assert c.put("/api/plugins/demo/settings", json={"values": {"greeting": "yo"}}, headers=H).json()["settings"][0]["value"] == "yo"
        assert any("started" in line["message"] for line in c.get("/api/plugins/demo/log", headers=H).json())
        assert c.get("/api/plugins/panelled/static/panel.js", headers=H).status_code == 200
        assert c.get("/api/plugins/panelled/static/..%2fplugin.py", headers=H).status_code == 404
        assert c.get("/api/plugins/nope/log", headers=H).status_code == 404
        (plugins_dir / "late").mkdir()
        assert "late" in [p["id"] for p in c.post("/api/plugins/rescan", headers=H).json()["plugins"]]
        assert c.post("/api/plugins/demo/enabled", json={"enabled": False}, headers=H).json()["state"] == "off"


# ------------------------------------------------------------------ the lyrics plugin

def test_lrc_parse_render_retime() -> None:
    text = "[ar:Someone]\n[offset:+500]\n[00:12.50]first\n[00:05.00][01:00.25]chorus\n[00:20.00]\n"
    lines = lrc.parse(text)
    assert lines == [(4.5, "chorus"), (12.0, "first"), (19.5, ""), (59.75, "chorus")]
    assert lrc.render([(4.5, "a"), (61.257, "b")]) == "[00:04.50]a\n[01:01.26]b\n"
    assert lrc.retime([(10.0, "x")], 1.5, 1.01) == [(11.6, "x")]


def test_lrclib_lookup_prefers_synced_and_close_duration() -> None:
    asked = []

    def handler(r: httpx.Request) -> httpx.Response:
        asked.append(r.url.path)
        if r.url.path == "/api/get":
            return httpx.Response(404, json={"message": "not found"})
        return httpx.Response(200, json=[
            {"id": 1, "duration": 200, "plainLyrics": "plain", "syncedLyrics": None},
            {"id": 2, "duration": 260, "syncedLyrics": "[00:01.00]far"},
            {"id": 3, "duration": 203, "syncedLyrics": "[00:01.00]good"},
        ])
    from plsync.plugins.api import PluginHTTP
    from plsync.plugins.manifest import load_manifest as lm
    http = PluginHTTP(lm(LYRICS_SRC), httpx.MockTransport(handler))
    hit = Lookup(http, min_interval=0).find("Artist", "Title", "Album", 201)
    assert hit["id"] == 3 and asked == ["/api/get", "/api/search"]


RATE = 11025


def bursts(times, length, seed=0, distractors=15):
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 0.01, int(length * RATE)).astype(np.float32)
    n = int(0.45 * RATE)
    tt = np.arange(n) / RATE
    for t in list(times) + list(rng.uniform(0, length, distractors)):
        i = int(t * RATE)
        if 0 <= i and i + n < len(x):
            f = rng.uniform(300, 900)
            x[i:i + n] += (0.4 * (np.sin(2 * np.pi * f * tt) + 0.5 * np.sin(4 * np.pi * f * tt))
                           * np.exp(-tt * 4) * (1 - np.exp(-tt * 200))).astype(np.float32)
    return x


@pytest.mark.parametrize("seed, shift, stretch", [(1, 2.3, 1.012), (2, -3.1, 0.985), (3, 0.4, 1.0)])
def test_alignment_recovers_shift_and_stretch(seed, shift, stretch) -> None:
    rng = np.random.default_rng(seed)
    lyrics = np.cumsum(rng.uniform(2.5, 8.0, 32)) + 6
    audio = bursts(shift + stretch * lyrics, 240, seed)
    fit = align.fit(audio, RATE, list(lyrics), stretch0=1.0)
    predicted = fit.shift + fit.stretch * lyrics
    assert np.abs(predicted - (shift + stretch * lyrics)).mean() < 0.08
    assert fit.confidence > 3.5
    # lyrics of another song on this audio: no confident fit
    other = np.cumsum(rng.uniform(2.5, 8.0, 32)) + 6
    assert align.fit(audio, RATE, list(other), 1.0).confidence < 2.5
    assert align.fit(audio, RATE, [1.0, 2.0], 1.0) is None  # too few lines


def lrclib_transport(synced: str, duration: float = 200.0, asked: list | None = None) -> httpx.MockTransport:
    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.host == "lrclib.net"
        if asked is not None:
            asked.append(r.url.path)
        return httpx.Response(200, json={"id": 77, "trackName": "Song 0", "artistName": "Artist 0", "albumName": "Album 0",
                                         "duration": duration, "instrumental": False,
                                         "plainLyrics": "one\ntwo", "syncedLyrics": synced})
    return httpx.MockTransport(handler)


@pytest.fixture
def lyrics_env(env, settings, monkeypatch):
    host, mgr, db, plugins_dir = env
    shutil.copytree(LYRICS_SRC, plugins_dir / "lyrics", ignore=shutil.ignore_patterns("__pycache__"))
    rng = np.random.default_rng(7)
    lines = np.cumsum(rng.uniform(2.5, 8.0, 30)) + 6
    synced = "".join(f"{lrc.stamp(t)}line {i}\n" for i, t in enumerate(lines))
    truth = (1.7, 1.0)
    host._decoder = lambda path, rate: bursts(truth[0] + truth[1] * lines, 200, 7)
    asked: list[str] = []
    host.http_transport = lrclib_transport(synced, 200.0, asked)
    monkeypatch.setattr("time.sleep", lambda s: None)
    host.start()
    host.set_enabled("lyrics", True)
    return host, mgr, db, lines, truth, asked


def test_lyrics_for_a_new_song(lyrics_env, settings) -> None:
    from mutagen.flac import FLAC
    host, mgr, db, lines, truth, asked = lyrics_env
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0)])
    mgr.sync()
    assert host.wait_idle(30)
    api = host.loaded["lyrics"].api
    rec = api.get(f"song:{IDS[0]}")
    assert rec["status"] == "synced" and abs(rec["shift"] - truth[0]) < 0.08 and rec["written"] == ["lrc", "tag"]
    path = settings.sync.music_dir / db.track_row(IDS[0])["file_path"]
    lrc_text = path.with_suffix(".lrc").read_text(encoding="utf-8")
    first = lrc.parse(lrc_text)[0][0]
    assert abs(first - (truth[0] + lines[0])) < 0.1
    assert FLAC(path)["LYRICS"] == [lrc_text]
    assert asked == ["/api/get"]
    # the panel's routes
    listing = host.call_route("lyrics", "GET", "songs", {}, None)
    assert listing["counts"] == {"synced": 1} and listing["songs"][0]["id"] == IDS[0]
    one = host.call_route("lyrics", "GET", "song", {"id": IDS[0]}, None)
    assert len(one["lines"]) == 30 and one["source"]["id"] == 77
    saved = host.call_route("lyrics", "POST", "save", {}, {"id": IDS[0], "shift": 2.0, "stretch": 1.001})
    assert saved["checked"] and saved["shift"] == 2.0 and saved["stretch"] == 1.001
    assert abs(lrc.parse(path.with_suffix(".lrc").read_text())[0][0] - (2.0 + 1.001 * lines[0])) < 0.01
    with pytest.raises(Exception, match="stretch within"):
        host.call_route("lyrics", "POST", "save", {}, {"id": IDS[0], "shift": 0, "stretch": 2})


def test_lyrics_unsure_fit_is_marked(lyrics_env) -> None:
    host, mgr, _db, *_ = lyrics_env
    host._decoder = lambda path, rate: np.random.default_rng(1).normal(0, 0.1, 200 * RATE).astype(np.float32)
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0)])
    mgr.sync()
    assert host.wait_idle(30)
    rec = host.loaded["lyrics"].api.get(f"song:{IDS[0]}")
    assert rec["status"] == "needs_check" and rec["shift"] == 0.0 and rec["written"] == ["lrc", "tag"]


def test_lyrics_backfill_and_own_files(lyrics_env) -> None:
    host, mgr, db, *_ = lyrics_env
    host.set_settings("lyrics", {"auto": False})
    mgr.add_playlist(PID)
    mgr.scraper.set([tr(0), tr(1)])
    mgr.sync()
    assert host.wait_idle(30)
    api = host.loaded["lyrics"].api
    assert api.keys("song:") == []  # auto is off
    db.update_track(IDS[1], managed=0)
    assert host.call_route("lyrics", "POST", "backfill", {}, None) == {"queued": True}
    assert host.wait_idle(30)
    assert api.keys("song:") == [f"song:{IDS[0]}"]  # only files plsync downloaded
