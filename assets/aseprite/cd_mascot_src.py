"""Source for the CD-mascot plugin's sprites (vision5 item 9): a compact disc
with a face, a tall wall-mounted six-disc player with a glass front (in the
spirit of the classic Danish design, without any brand), and a CD tower.

    python assets/aseprite/cd_mascot_src.py      # writes cd_mascot_data.lua
    aseprite -b --script assets/aseprite/export_cd_mascot.lua   # from the project root

Sheets go to plugins/cd-mascot/static/ (one row per animation, 4 frames).
"""

from __future__ import annotations

import math
from pathlib import Path

PALETTE: dict[str, tuple[int, int, int, int]] = {
    "o": (11, 12, 18, 255),     # outline, pupils
    "g": (198, 203, 216, 255),  # disc silver
    "G": (140, 146, 166, 255),  # disc rim / shade
    "W": (246, 248, 252, 255),  # highlight, glint
    "h": (176, 184, 204, 150),  # clear hub ring
    "c": (59, 240, 255, 255),   # sheen: cyan
    "v": (150, 112, 255, 255),  # sheen: violet
    "m": (255, 43, 214, 255),   # sheen: magenta
    "y": (255, 220, 90, 255),   # sheen: yellow
    "r": (255, 56, 100, 255),   # mouth
    "p": (255, 143, 163, 255),  # cheeks
    "a": (182, 188, 202, 255),  # aluminium
    "A": (118, 124, 142, 255),  # aluminium shade
    "s": (170, 220, 240, 60),   # glass
    "S": (210, 240, 250, 120),  # glass reflection
    "k": (36, 38, 52, 255),     # carriage, shelf
    "K": (56, 60, 82, 255),     # shelf light
    "l": (232, 226, 204, 255),  # case label
    "n": (120, 220, 170, 255),  # spine: green
    "b": (80, 140, 255, 255),   # spine: blue
}

Grid = list[list[str]]


def blank(w: int, h: int) -> Grid:
    return [["."] * w for _ in range(h)]


def put(g: Grid, x: int, y: int, ch: str) -> None:
    if 0 <= y < len(g) and 0 <= x < len(g[0]):
        g[y][x] = ch


def fill(g: Grid, x0: int, y0: int, x1: int, y1: int, ch: str) -> None:
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            put(g, x, y, ch)


def stamp(g: Grid, x: int, y: int, rows: tuple[str, ...]) -> None:
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != ".":
                put(g, x + dx, y + dy, ch)


SHEEN = "cvmy"


def disc(g: Grid, cx: float, cy: float, r: float, angle: float, *, hub: float = 0.3, sheen: bool = True) -> None:
    """A CD: outline, silver with a rim, two rainbow wedges at ``angle``
    (degrees) and its opposite, a clear hub and the hole."""
    for y in range(len(g)):
        for x in range(len(g[0])):
            dx, dy = x - cx, y - cy
            d = math.hypot(dx, dy)
            if d > r + 1:
                continue
            if d > r:
                put(g, x, y, "o")
                continue
            hole, ring = r * hub * 0.45, r * hub
            if d <= hole:
                put(g, x, y, ".")
                continue
            if d <= ring:
                put(g, x, y, "h")
                continue
            if d <= ring + 1:
                put(g, x, y, "G")
                continue
            ch = "G" if d > r - 1 else "g"
            if sheen and r * 0.42 < d < r - 1:
                a = (math.degrees(math.atan2(dy, dx)) - angle) % 180
                if a < 28:
                    ch = SHEEN[min(3, int((d - r * 0.42) / ((r - 1 - r * 0.42) / 4)))]
                elif a < 34:
                    ch = "W"
            put(g, x, y, ch)


# ------------------------------------------------------------------ the CD character
CW = CH = 32


def face(g: Grid, kind: str, dy: int = 0, mouth: str = "smile") -> None:
    for ex in (8, 22):
        if kind == "open":
            fill(g, ex, 13 + dy, ex + 1, 15 + dy, "o")
            put(g, ex, 13 + dy, "W")
        elif kind == "blink":
            fill(g, ex, 15 + dy, ex + 1, 15 + dy, "o")
        elif kind == "happy":  # ^ ^
            put(g, ex, 14 + dy, "o")
            put(g, ex + 1, 13 + dy, "o")
            put(g, ex + 2, 14 + dy, "o")
        elif kind == "dash":  # spinning too fast to see
            fill(g, ex - 1, 14 + dy, ex + 2, 14 + dy, "o")
    put(g, 6, 17 + dy, "p")
    put(g, 25, 17 + dy, "p")
    if mouth == "smile":
        stamp(g, 13, 22 + dy, ("o....o", ".oooo."))
    elif mouth == "open":
        stamp(g, 13, 21 + dy, (".oooo.", "orrrro", ".oooo."))
    elif mouth == "o":
        stamp(g, 14, 21 + dy, (".oo.", "orro", ".oo."))


def cd_frame(angle: float, eyes: str, mouth: str, dy: int = 0, sparkle: int = -1, streaks: bool = False) -> Grid:
    g = blank(CW, CH)
    disc(g, 15.5, 15.5 + dy, 13.5, angle, hub=0.36)
    face(g, eyes, dy, mouth)
    if streaks:  # motion arcs around the spinning disc
        for x, y in ((1, 9), (1, 10), (2, 8), (30, 22), (30, 21), (29, 23)):
            put(g, x, y, "W")
    if sparkle >= 0:
        for k, (x, y) in enumerate(((2, 3), (28, 4), (29, 27), (3, 28))):
            if (k + sparkle) % 2 == 0:
                stamp(g, x - 1, y - 1, (".W.", "WWW", ".W."))
    return g


def cd_rows() -> list[tuple[str, int, list[Grid]]]:
    return [
        ("idle", 3, [cd_frame(a, e, "smile", dy) for a, e, dy in ((118, "open", 0), (124, "open", -1), (130, "open", 0), (124, "blink", 0))]),
        ("spin", 14, [cd_frame(a, "dash", "o", 0, streaks=i % 2 == 0) for i, a in enumerate((0, 45, 90, 135))]),
        ("talk", 8, [cd_frame(124, "open", m, dy) for m, dy in (("open", 0), ("smile", -1), ("open", 0), ("o", -1))]),
        ("happy", 6, [cd_frame(116 + i * 6, "happy", "open", (0, -2, 0, -1)[i], sparkle=i) for i in range(4)]),
    ]


# ------------------------------------------------------------------ the wall-mounted player
PW, PH = 34, 132
SLOTS = 6
EMPTY = 3          # the CD mascot's own slot (0-based, from the top)


def slot_y(i: int) -> int:
    return 14 + i * 21


def player_frame(i: int) -> Grid:
    g = blank(PW, PH)
    # wall mounts, frame, glass
    fill(g, 13, 0, 20, 1, "A")
    fill(g, 13, PH - 2, 20, PH - 1, "A")
    fill(g, 1, 2, PW - 2, PH - 3, "o")
    fill(g, 2, 3, PW - 3, PH - 4, "a")
    fill(g, 2, PH - 6, PW - 3, PH - 4, "A")
    fill(g, 4, 5, PW - 5, PH - 7, "s")
    # discs, each held by a little clamp on the left
    for k in range(SLOTS):
        y = slot_y(k)
        fill(g, 4, y - 1, 6, y + 1, "A")
        if k == EMPTY:
            fill(g, 9, y, 22, y, "S")  # an empty place, waiting
            continue
        sub = blank(PW, PH)
        disc(sub, 15.5, y, 8.5, 30 + (i * 15 if k == 1 else 0) + k * 37, hub=0.4)
        for yy in range(len(sub)):
            for xx in range(PW):
                if sub[yy][xx] != ".":
                    put(g, xx, yy, sub[yy][xx])
    # the carriage on its rail, at the empty slot, its light blinking
    fill(g, PW - 6, 6, PW - 6, PH - 8, "A")
    cy = slot_y(EMPTY)
    fill(g, PW - 8, cy - 3, PW - 5, cy + 3, "k")
    put(g, PW - 7, cy, "c" if i % 2 == 0 else "v")
    # a reflection sliding over the glass
    for k in range(10):
        put(g, 6 + k, 30 + i * 22 + k * 2, "S")
        put(g, 6 + k, 31 + i * 22 + k * 2, "S")
    return g


# ------------------------------------------------------------------ the CD tower
TW, TH = 26, 70
SPINES = "rcybmnvlrcbym"


def tower_frame(i: int) -> Grid:
    g = blank(TW, TH)
    fill(g, 0, 0, TW - 1, TH - 1, "o")
    fill(g, 1, 1, TW - 2, TH - 2, "k")
    fill(g, 1, 1, 1, TH - 2, "K")
    fill(g, 2, TH - 5, TW - 3, TH - 2, "K")  # base
    pulled = (2, 6, 9, 4)[i]
    for k, col in enumerate(SPINES):
        y = 3 + k * 5
        if y + 3 >= TH - 5:
            break
        out = 3 if k == pulled else 0
        fill(g, 3 - out, y, TW - 4 - out, y + 3, "G")
        fill(g, 4 - out, y + 1, TW - 6 - out, y + 2, col)
        put(g, 6 - out, y + 1, "l")
        put(g, 7 - out, y + 1, "l")
    return g


SHEETS = (
    ("cd", CW, CH, cd_rows),
    ("player", PW, PH, lambda: [("play", 4, [player_frame(i) for i in range(4)])]),
    ("tower", TW, TH, lambda: [("browse", 2, [tower_frame(i) for i in range(4)])]),
)


def main() -> None:
    lines = ["return {", "  palette={"]
    for ch, (r, g, b, a) in PALETTE.items():
        lines.append(f'    ["{ch}"]={{{r},{g},{b},{a}}},')
    lines += ["  },", "  sheets={"]
    for name, w, h, make in SHEETS:
        lines.append(f'    {{name="{name}", w={w}, h={h}, rows={{')
        for tag, fps, frames in make():
            assert len(frames) == 4, (name, tag)
            for fr in frames:
                assert len(fr) == h and all(len(r) == w for r in fr), (name, tag)
                assert {c for r in fr for c in r} <= set(PALETTE) | {"."}, (name, tag)
            lines.append(f'      {{tag="{tag}", fps={fps}, frames={{')
            for fr in frames:
                lines.append("        {" + ",".join('"' + "".join(r) + '"' for r in fr) + "},")
            lines.append("      }},")
        lines.append("    }},")
    lines += ["  },", "}"]
    Path(__file__).with_name("cd_mascot_data.lua").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(", ".join(f"{n} {w}x{h}" for n, w, h, _m in SHEETS))


if __name__ == "__main__":
    main()
