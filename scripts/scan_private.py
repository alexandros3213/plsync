"""Look for personal data and secrets before publishing the repository.

    python scripts/scan_private.py            # exit code 1 when something is found

Checks every file that is not ignored by .gitignore for: e-mail addresses,
Tailscale (100.64.0.0/10) and public IP addresses, home-folder paths, private
keys and long tokens next to words like "key" or "token". Add your own words
(your name, your server's name, ...) one per line to ``private/scan-words.txt``
(that folder is ignored, so the words themselves never get published). A line that
starts with ``!`` is an exception, such as ``!github.com/you/plsync`` when your
account name contains one of your words.
"""

from __future__ import annotations

import fnmatch
import ipaddress
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALWAYS_SKIP = {".git", "__pycache__", ".pytest_cache", ".venv", "node_modules", "target", ".gradle"}
BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".woff2", ".woff", ".flac", ".mp3", ".wav", ".7z", ".zip",
          ".aseprite", ".ico", ".pyc", ".db", ".sqlite"}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
KOTLIN_THIS = re.compile(r"(this|super)@[A-Z]\w*\.")  # this@MainActivity.title is code
EMAIL_OK = re.compile(r"@(example\.(com|org|net)|users\.noreply\.github\.com|raspberrypi\.local)$|^noreply@|^git@github\.com$",
                      re.I)
PLACEHOLDER = re.compile(r"change[-_]?me|your[-_]|example|placeholder|<[a-z _-]+>", re.I)
# Licence files name their authors (that has to stay); this scanner names the networks it looks for.
SKIP_FILES = re.compile(r"(^|/)(OFL-[^/]*\.txt|LICENSE[^/]*|scan_private\.py)$")
IPV4 = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])")
HOME = re.compile(r"([A-Za-z]:\\\\?Users\\\\?|/home/|/Users/)([A-Za-z0-9._-]+)")
HOME_OK = {"you", "me", "user", "username", "name", "runner", "<you>", "pi"}
SECRET = re.compile(r"(?i)(api[_-]?key|token|secret|password|passwd)\s*[:=]\s*['\"]?([A-Za-z0-9_\-+/=]{24,})")
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")


def ignored_patterns() -> list[str]:
    gi = ROOT / ".gitignore"
    if not gi.exists():
        return []
    return [line.strip() for line in gi.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#") and not line.startswith("!")]


def is_ignored(rel: str, patterns: list[str]) -> bool:
    parts = rel.split("/")
    for pat in patterns:
        p = pat.rstrip("/")
        if pat.endswith("/"):
            if any(fnmatch.fnmatch("/".join(parts[: i + 1]), p.lstrip("/")) or fnmatch.fnmatch(part, p)
                   for i, part in enumerate(parts[:-1])):
                return True
        elif fnmatch.fnmatch(rel, p.lstrip("/")) or fnmatch.fnmatch(parts[-1], p):
            return True
    return False


def files() -> list[Path]:
    patterns = ignored_patterns()
    out = []
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT).as_posix()
        if not p.is_file() or set(rel.split("/")) & ALWAYS_SKIP or p.suffix.lower() in BINARY \
                or SKIP_FILES.search(rel):
            continue
        if not is_ignored(rel, patterns):
            out.append(p)
    return sorted(out)


def scan_text(text: str, words: list[str]) -> list[tuple[int, str]]:
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        for m in EMAIL.finditer(line):
            if not EMAIL_OK.search(m.group(0)) and not KOTLIN_THIS.match(m.group(0)):
                found.append((n, f"e-mail address {m.group(0)}"))
        for m in IPV4.finditer(line):
            try:
                ip = ipaddress.ip_address(m.group(1))
            except ValueError:
                continue
            if ip in ipaddress.ip_network("100.64.0.0/10"):
                found.append((n, f"Tailscale address {ip}"))
            elif ip.is_global and str(ip) not in ("1.1.1.1", "8.8.8.8"):
                found.append((n, f"public IP address {ip}"))
        for m in HOME.finditer(line):
            if m.group(2).lower() not in HOME_OK:
                found.append((n, f"home folder path {m.group(0)}"))
        if PRIVATE_KEY.search(line):
            found.append((n, "private key"))
        for m in SECRET.finditer(line):
            if not PLACEHOLDER.search(m.group(2)):
                found.append((n, f"possible secret after {m.group(1)!r}"))
        low = line.lower()
        for w in words:
            if w.startswith("!"):
                low = low.replace(w[1:].lower(), " ")
        for w in words:
            if w and not w.startswith("!") and w.lower() in low:
                found.append((n, f"private word {w!r}"))
    return found


def main() -> int:
    words_file = ROOT / "private" / "scan-words.txt"
    words = [w.strip() for w in words_file.read_text(encoding="utf-8").splitlines()
             if w.strip() and not w.startswith("#")] if words_file.exists() else []
    total = 0
    for p in files():
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for n, what in scan_text(text, words):
            print(f"{p.relative_to(ROOT).as_posix()}:{n}: {what}")
            total += 1
    print(f"{total} finding(s) in {len(files())} file(s)" + ("" if words else
          " (add your own words to private/scan-words.txt for a closer check)"))
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
