"""Source for C-90's props in v4.1 (vision5): the "click for more" arrow in
the speech bubble and the cassette deck C-90 rides in while a sync runs.

    python assets/aseprite/ui_sprites_src.py      # writes ui_sprites_data.lua
    aseprite -b --script assets/aseprite/export_ui_sprites.lua   # from the project root

Each sprite is one row of 4 frames (CSS steps through it, like mascot.png).
"""

from __future__ import annotations

from pathlib import Path

# Same palette family as the mascot (mascot_src.py).
PALETTE: dict[str, tuple[int, int, int, int]] = {
    "o": (11, 12, 18, 255),     # outline
    "d": (28, 30, 44, 255),     # deck body, dark
    "D": (44, 47, 68, 255),     # deck body
    "h": (86, 92, 132, 255),    # rim light
    "w": (8, 9, 14, 255),       # door window / display
    "g": (154, 160, 180, 255),  # metal
    "G": (104, 110, 132, 255),  # metal shade
    "c": (59, 240, 255, 255),   # cyan LED
    "C": (25, 70, 82, 255),     # cyan LED, off
    "y": (255, 200, 69, 255),   # amber
    "Y": (82, 64, 24, 255),     # amber, off
    "r": (255, 56, 100, 255),   # red
    "R": (84, 26, 40, 255),     # red, off
    "l": (232, 226, 204, 255),  # label
    "s": (59, 240, 255, 120),   # glass sheen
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


def box(g: Grid, x0: int, y0: int, x1: int, y1: int, edge: str, inside: str | None = None) -> None:
    if inside:
        fill(g, x0 + 1, y0 + 1, x1 - 1, y1 - 1, inside)
    for x in range(x0, x1 + 1):
        put(g, x, y0, edge)
        put(g, x, y1, edge)
    for y in range(y0, y1 + 1):
        put(g, x0, y, edge)
        put(g, x1, y, edge)


def stamp(g: Grid, x: int, y: int, rows: tuple[str, ...]) -> None:
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch != ".":
                put(g, x + dx, y + dy, ch)


# ------------------------------------------------------------------ "click for more"
NW, NH = 9, 9
ARROW = (  # a 9-wide down triangle with an outline, centred
    "ooooooooo",
    "olllllllo",
    ".occccco.",
    "..occco..",
    "...oco...",
    "....o....",
)


def next_arrow() -> list[Grid]:
    """A bouncing down arrow: "click for the next bubble"."""
    out = []
    for dy in (0, 1, 2, 1):
        g = blank(NW, NH)
        stamp(g, 0, dy + 1, ARROW)
        out.append(g)
    return out


# ------------------------------------------------------------------ the deck
DW, DH = 64, 44
# 3x5 digits for the tape counter
DIGITS = {
    "0": ("yyy", "y.y", "y.y", "y.y", "yyy"), "1": (".y.", "yy.", ".y.", ".y.", "yyy"),
    "2": ("yyy", "..y", "yyy", "y..", "yyy"), "3": ("yyy", "..y", ".yy", "..y", "yyy"),
    "4": ("y.y", "y.y", "yyy", "..y", "..y"), "5": ("yyy", "y..", "yyy", "..y", "yyy"),
    "6": ("yyy", "y..", "yyy", "y.y", "yyy"), "7": ("yyy", "..y", ".y.", ".y.", ".y."),
    "8": ("yyy", "y.y", "yyy", "y.y", "yyy"), "9": ("yyy", "y.y", "yyy", "..y", "yyy"),
}
VU_ON, VU_OFF = "cccccccyyyrr", "CCCCCCCYYYRR"


def vu(g: Grid, y: int, level: int) -> None:
    """12 steps, drawn as 6 LED segments with a gap between them."""
    for i, (on, off) in enumerate(zip(VU_ON, VU_OFF, strict=True)):
        if i % 2 == 0:
            fill(g, 47 + i, y, 47 + i, y + 1, on if i < level else off)
        else:
            fill(g, 47 + i, y, 47 + i, y + 1, "d")


def knob(g: Grid, x: int, y: int, mark: tuple[int, int]) -> None:
    stamp(g, x, y, (".ggg.", "ggggG", "ggggG", "ggggG", ".GGG."))
    put(g, x + mark[0], y + mark[1], "o")


def deck_frame(i: int) -> Grid:
    g = blank(DW, DH)
    # body with a rim light, and two feet
    box(g, 0, 2, 63, 41, "o", "D")
    fill(g, 1, 3, 62, 3, "h")
    fill(g, 1, 4, 1, 12, "h")
    fill(g, 1, 38, 62, 40, "d")
    fill(g, 4, 42, 10, 43, "o")
    fill(g, 53, 42, 59, 43, "o")
    # the door: C-90 sits in this window (the page puts the cassette over it)
    box(g, 4, 7, 43, 35, "G", "w")
    box(g, 3, 6, 44, 36, "o")
    for k in range(4):  # a little glass sheen in the corner
        put(g, 6 + k, 13 - k, "s")
    # transport keys under the door; the play key lights up
    for n in range(6):
        x = 5 + n * 6
        play = n == 1
        fill(g, x, 37, x + 4, 38, "c" if play and i % 2 == 0 else ("C" if play else "g"))
        fill(g, x, 39, x + 4, 39, "G")
    # right panel: a label, two VU meters, the tape counter, two knobs, the power LED
    fill(g, 47, 6, 58, 7, "l")
    put(g, 52, 7, "o")
    put(g, 55, 6, "o")
    levels = ((9, 7), (11, 10), (6, 8), (12, 11))[i]
    vu(g, 11, levels[0])
    vu(g, 14, levels[1])
    box(g, 46, 18, 59, 26, "o", "w")
    for k, ch in enumerate(f"{90 + i:03d}"):
        stamp(g, 48 + k * 4, 20, DIGITS[ch])
    knob(g, 47, 29, ((2, 1), (3, 1), (3, 2), (3, 1))[i])
    knob(g, 54, 29, (1, 1))
    fill(g, 57, 36, 58, 37, "r" if i % 2 == 0 else "R")
    return g


def deck() -> list[Grid]:
    return [deck_frame(i) for i in range(4)]


SPRITES = (("next", NW, NH, next_arrow, 6), ("deck", DW, DH, deck, 8))


def main() -> None:
    lines = ["return {", "  palette={"]
    for ch, (r, g, b, a) in PALETTE.items():
        lines.append(f'    ["{ch}"]={{{r},{g},{b},{a}}},')
    lines.append("  },")
    lines.append("  sprites={")
    for name, w, h, make, fps in SPRITES:
        frames = make()
        for fr in frames:
            assert len(fr) == h and all(len(r) == w for r in fr), name
            assert {c for r in fr for c in r} <= set(PALETTE) | {"."}, name
        lines.append(f'    {{name="{name}", w={w}, h={h}, fps={fps}, frames={{')
        for fr in frames:
            lines.append("      {" + ",".join('"' + "".join(r) + '"' for r in fr) + "},")
        lines.append("    }},")
    lines.append("  },")
    lines.append("}")
    Path(__file__).with_name("ui_sprites_data.lua").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(", ".join(f"{n} {w}x{h}" for n, w, h, _m, _f in SPRITES))


if __name__ == "__main__":
    main()
