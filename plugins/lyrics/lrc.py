"""LRC: "[mm:ss.xx]line" synced lyrics."""

from __future__ import annotations

import re

TIME_RE = re.compile(r"\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]")
TAG_RE = re.compile(r"^\[([a-z]+):(.*)\]\s*$", re.I)


def parse(text: str) -> list[tuple[float, str]]:
    """(seconds, text) for every timed line, in time order. ``[offset:+ms]``
    is applied; metadata lines ([ar:], [ti:] ...) are dropped."""
    lines: list[tuple[float, str]] = []
    offset = 0.0
    for raw in (text or "").splitlines():
        raw = raw.strip()
        stamps = TIME_RE.findall(raw)
        if not stamps:
            m = TAG_RE.match(raw)
            if m and m.group(1).lower() == "offset":
                try:
                    offset = int(m.group(2).strip()) / 1000.0
                except ValueError:
                    pass
            continue
        words = TIME_RE.sub("", raw).strip()
        for mm, ss in stamps:
            t = int(mm) * 60 + float(ss.replace(":", "."))
            lines.append((t, words))
    # A positive offset shows the lyrics earlier.
    return sorted(((max(0.0, t - offset), w) for t, w in lines), key=lambda x: x[0])


def stamp(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    return f"[{cs // 6000:02d}:{(cs // 100) % 60:02d}.{cs % 100:02d}]"


def render(lines: list[tuple[float, str]]) -> str:
    return "".join(f"{stamp(t)}{w}\n" for t, w in lines)


def retime(lines: list[tuple[float, str]], shift: float, stretch: float) -> list[tuple[float, str]]:
    return [(max(0.0, round(shift + stretch * t, 3)), w) for t, w in lines]
