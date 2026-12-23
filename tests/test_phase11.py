"""Phase 11: ready to publish (name, version, privacy scan, your own slskd, docs)."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import httpx

from plsync import __version__
from plsync.config import SlskdConfig
from plsync.credentials import SERVICES, CredentialChecker
from plsync.resolve.slskd_client import SlskdApi
from plsync.sync.db import StateDB
from plsync.web.app import CREDENTIAL_SERVICES

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("scan_private", ROOT / "scripts" / "scan_private.py")
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)  # type: ignore[union-attr]


def test_name_and_version() -> None:
    assert __version__ == "4.4.0"
    assert 'version = "4.4.0"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for p in (ROOT / "plsync" / "web" / "static").rglob("*"):
        if p.is_file() and p.suffix in (".html", ".js", ".css", ".json"):
            assert "spotsoulseek" not in p.read_text(encoding="utf-8").lower(), p


def test_private_files_stay_out() -> None:
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for entry in (".env", "deploy.env", "secrets/", "/data/", "private/", ".versions/", "*.7z", "HANDOFF*.md",
                  "instructions.md", "tests/fixtures/live/"):
        assert entry in ignore, entry
    assert "eol=lf" in (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert not (ROOT / "HANDOFF.md").exists() and not (ROOT / "instructions.md").exists()


def test_no_source_code_is_ignored() -> None:
    """A rule for the server's data/ once hid a folder of that name in the Android app: a clone didn't build."""
    rules = scan.ignored_patterns()
    code = [p.relative_to(ROOT).as_posix() for top in ("plsync", "clients/core", "clients/desktop", "clients/android")
            for p in (ROOT / top).glob("**/src/**/*" if top != "plsync" else "**/*")
            if p.suffix in (".py", ".js", ".rs", ".kt")]
    assert len(code) > 100
    assert [f for f in code if scan.is_ignored(f, rules)] == []


def test_scanner_finds_what_must_not_be_published() -> None:
    text = "\n".join([
        # built from pieces so this file itself passes the scan
        "contact me at someone.real" + "@" + "mailbox.org",
        "ssh pi" + "@" + ".".join(["100", "101", "102", "103"]),
        "C:" + "\\" + "Users" + "\\" + "somebody" + "\\" + "music",
        "API_KEY=" + "abcdefghijklmnopqrstuvwxyz0123",
        "WEB_AUTH_TOKEN=change-me-to-a-long-random-string",
        "server at 192.168.1.5 and http://127.0.0.1:8080, mail noreply@example.com",
        "-----BEGIN OPENSSH " + "PRIVATE KEY-----",
        "my laptop is called Moonbase",
    ])
    found = scan.scan_text(text, ["moonbase"])
    kinds = {n: what for n, what in found}
    assert "e-mail" in kinds[1] and "Tailscale" in kinds[2] and "home folder" in kinds[3]
    assert "secret" in kinds[4] and 5 not in kinds and 6 not in kinds
    assert kinds[7] == "private key" and "private word" in kinds[8]
    # an exception covers its own text and nothing else on the line
    words = ["moon", "!example.org/moonbase"]
    assert scan.scan_text("git clone https://example.org/moonbase.git", words) == []
    assert scan.scan_text("https://example.org/moonbase by moonwalker", words) == [(1, "private word 'moon'")]
    assert scan.is_ignored("data/worker/state.db", ["data/"])
    assert scan.is_ignored("x/HANDOFF_v2.md", ["HANDOFF*.md"]) and not scan.is_ignored("plsync/app.py", ["data/"])


def test_the_repository_is_clean() -> None:
    found = []
    for p in scan.files():
        try:
            found += [(p.name, n, w) for n, w in scan.scan_text(p.read_text(encoding="utf-8"), [])]
        except UnicodeDecodeError:
            continue
    assert found == []


def test_your_own_slskd() -> None:
    api = SlskdApi(SlskdConfig(base_url="http://slskd:5030", api_key="bundled"))
    assert api._client.base_url == httpx.URL("http://slskd:5030/api/v0/")
    assert api.reconfigure("http://192.168.1.5:5030/", "mine")
    assert api.config.base_url == "http://192.168.1.5:5030" and api.config.api_key == "mine"
    assert api._client.headers["X-API-Key"] == "mine" and str(api._client.base_url).startswith("http://192.168.1.5:5030")
    assert not api.reconfigure("http://192.168.1.5:5030", "mine")  # nothing changed
    api.close()
    assert "slskd" in SERVICES and "slskd" in CREDENTIAL_SERVICES


def test_slskd_login_check(settings, tmp_path: Path) -> None:
    db = StateDB(tmp_path / "c.db")
    store = {"slskd": ("http://my-slskd:5030", "good")}

    def handler(r: httpx.Request) -> httpx.Response:
        if r.headers.get("X-API-Key") != "good":
            return httpx.Response(401)
        return httpx.Response(200, json={"version": {"full": "0.25.1"}})
    checker = CredentialChecker(db, lambda: settings, lambda s: store.get(s, (None, None)),
                                client=httpx.Client(transport=httpx.MockTransport(handler)))
    r = checker.check("slskd")
    assert r["ok"] and "0.25.1" in r["message"]
    store["slskd"] = ("http://my-slskd:5030", "bad")
    assert "API key is not valid" in checker.check("slskd")["message"]
    store["slskd"] = ("my-slskd:5030", "good")
    assert "http://" in checker.check("slskd")["message"]
    db.close()


def test_publishing_documents() -> None:
    for name in ("README.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "docs/legal-checklist.md",
                 "docs/architecture.md", "docs/plugins.md", ".github/workflows/tests.yml"):
        assert (ROOT / name).is_file(), name
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Use it lawfully" in readme and "GNU General Public License" in readme
    for p in scan.files():
        text = p.read_text(encoding="utf-8", errors="ignore")
        assert not re.search("co-" + r"authored-by|generated with \[?" + "claude", text, re.I), p
