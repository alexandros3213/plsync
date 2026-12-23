"""Source for the four "How Discover works" illustrations (64x36, 2 layers).

Each scene is a grid of characters: '#' = ink layer, '+' = accent layer,
'.' = empty. Both layers are exported as alpha masks, so the page colours
them with the theme (ink = muted text colour, accent = primary colour).

    python assets/aseprite/discover_art_src.py      # validates, writes discover_art_data.lua
    aseprite -b --script assets/aseprite/export_discover_art.lua   # from the project root
"""

from __future__ import annotations

import math
from pathlib import Path

W, H = 64, 36
Grid = list[list[str]]


def blank() -> Grid:
    return [["."] * W for _ in range(H)]


def px(g: Grid, x: int, y: int, ch: str = "#") -> None:
    if 0 <= x < W and 0 <= y < H:
        g[y][x] = ch


def stamp(g: Grid, x: int, y: int, art: tuple[str, ...], ch: str = "#") -> None:
    """Draw a small sprite; any non-'.' character becomes ``ch``."""
    for dy, row in enumerate(art):
        for dx, c in enumerate(row):
            if c != ".":
                px(g, x + dx, y + dy, ch)


def rect(g: Grid, x: int, y: int, w: int, h: int, ch: str = "#") -> None:
    for i in range(w):
        px(g, x + i, y, ch)
        px(g, x + i, y + h - 1, ch)
    for j in range(h):
        px(g, x, y + j, ch)
        px(g, x + w - 1, y + j, ch)


def hline(g: Grid, x0: int, x1: int, y: int, ch: str = "#") -> None:
    for x in range(x0, x1 + 1):
        px(g, x, y, ch)


def line(g: Grid, x0: int, y0: int, x1: int, y1: int, ch: str = "#", dash: int = 0) -> None:
    """Bresenham; ``dash`` > 0 leaves gaps (every other ``dash`` pixels)."""
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err, i = dx + dy, 0
    while True:
        if not dash or (i // dash) % 2 == 0:
            px(g, x0, y0, ch)
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy
        i += 1


def ring(g: Grid, cx: float, cy: float, r: float, ch: str = "#", w: float = 0.5) -> None:
    for y in range(H):
        for x in range(W):
            if abs(math.hypot(x + 0.5 - cx, y + 0.5 - cy) - r) <= w:
                px(g, x, y, ch)


# ---------------------------------------------------------------- small sprites
HEAD = (  # an artist: head and shoulders, 7x8
    "..###..",
    ".#####.",
    ".#####.",
    ".#####.",
    "..###..",
    ".......",
    ".#####.",
    "#######",
)
HEAD_BIG = (  # 9x11
    "...###...",
    "..#####..",
    ".#######.",
    ".#######.",
    ".#######.",
    "..#####..",
    "...###...",
    ".........",
    "..#####..",
    ".#######.",
    "#########",
)
HEART = (
    ".##.##.",
    "#######",
    "#######",
    ".#####.",
    "..###..",
    "...#...",
)
STAR = (
    "..#..",
    ".###.",
    "#####",
    ".###.",
    ".#.#.",
)
NOTE = (  # an eighth note, 6x8
    "..####",
    "..#..#",
    "..#..#",
    "..#...",
    "..#...",
    "###...",
    "###...",
    ".#....",
)
HEADPHONES = (  # 11x9
    "...#####...",
    "..#.....#..",
    ".#.......#.",
    ".#.......#.",
    "##.......##",
    "##.......##",
    "##.......##",
    "##.......##",
    "##.......##",
)
ARROW = (  # right arrow, 7x5
    "....#..",
    ".....#.",
    "#######",
    ".....#.",
    "....#..",
)
ARROW_DOWN = (
    "..#..",
    "..#..",
    "..#..",
    "#.#.#",
    ".###.",
    "..#..",
)
CROSS = (
    "#...#",
    ".#.#.",
    "..#..",
    ".#.#.",
    "#...#",
)


def record(g: Grid, x: int, y: int, ch: str = "#") -> None:
    """A 9x9 vinyl record with x, y the top-left corner."""
    ring(g, x + 4.5, y + 4.5, 4.0, ch)
    for dx, dy in ((4, 4), (3, 4), (5, 4), (4, 3), (4, 5)):
        px(g, x + dx, y + dy, ch)


def playlist_card(g: Grid, x: int, y: int, w: int, h: int, rows: int, ch: str = "#") -> None:
    rect(g, x, y, w, h, ch)
    step = (h - 4) // rows
    for i in range(rows):
        yy = y + 3 + i * step
        px(g, x + 3, yy, ch)
        hline(g, x + 5, x + w - 4 - (i % 2) * 3, yy, ch)


# ---------------------------------------------------------------- scenes
def seeds() -> Grid:
    """1. Start from what you like: your playlists + what you play -> artists."""
    g = blank()
    playlist_card(g, 2, 6, 19, 26, 5)
    stamp(g, 16, 2, HEART, "+")
    stamp(g, 23, 20, HEADPHONES)
    hline(g, 26, 30, 30)  # a play-count bar under the headphones
    hline(g, 26, 28, 32)
    stamp(g, 37, 9, ARROW)
    stamp(g, 37, 22, ARROW)
    stamp(g, 47, 3, HEAD, "+")
    stamp(g, 55, 13, HEAD, "+")
    stamp(g, 47, 23, HEAD, "+")
    return g


def similar() -> Grid:
    """2. Find similar artists: one of yours in the middle, look-alikes around."""
    g = blank()
    cx, cy = 32.5, 18.5
    heads = ((6, 2), (51, 2), (6, 26), (51, 26), (11, 14), (46, 14))
    # dotted links from the centre artist to each look-alike, kept off the
    # ring and the heads so the shapes stay clean
    links = blank()
    for hx, hy in heads:
        line(links, 32, 18, hx + 3, hy + 4, "#")
    for y in range(H):
        for x in range(W):
            if links[y][x] != "#" or (x + y) % 2:
                continue
            if math.hypot(x + 0.5 - cx, y + 0.5 - cy) < 9.5:
                continue
            if any(hx - 1 <= x <= hx + 7 and hy - 1 <= y <= hy + 8 for hx, hy in heads):
                continue
            g[y][x] = "#"
    for hx, hy in heads:
        stamp(g, hx, hy, HEAD)
    stamp(g, 28, 13, HEAD_BIG, "+")
    ring(g, cx, cy, 7.2, "+")
    return g


def songs() -> Grid:
    """3. Pick their songs: the best-known ones, at most a few per artist;
    songs you already have are left out."""
    g = blank()
    stamp(g, 2, 13, HEAD_BIG)
    stamp(g, 14, 16, ARROW)
    for i, x in enumerate((25, 38, 51)):
        record(g, x, 19, "#")
        if i < 2:  # popular: picked
            stamp(g, x + 2, 11, STAR, "+")
            if i == 0:
                stamp(g, x + 2, 4, STAR, "+")
        else:  # already in your library: left out
            stamp(g, x + 2, 11, CROSS)
    hline(g, 23, 62, 31)
    return g


def playlist() -> Grid:
    """4. Make a playlist: picks + suggestions become a playlist, downloaded."""
    g = blank()
    for x, y in ((2, 4), (9, 14), (3, 24)):
        stamp(g, x, y, NOTE)
    stamp(g, 15, 5, STAR, "+")
    stamp(g, 17, 16, ARROW)
    playlist_card(g, 26, 4, 18, 28, 5, "+")
    stamp(g, 45, 16, ARROW)
    # downloaded into your music folder
    stamp(g, 56, 5, ARROW_DOWN)
    hline(g, 53, 57, 13)
    px(g, 53, 14)
    px(g, 58, 14)
    hline(g, 58, 62, 14)
    rect(g, 53, 15, 10, 13)
    stamp(g, 55, 18, NOTE)
    return g


SCENES = {"seeds": seeds, "similar": similar, "songs": songs, "playlist": playlist}


def main() -> None:
    out = ["return {"]
    for name, make in SCENES.items():
        grid = ["".join(r) for r in make()]
        assert len(grid) == H and all(len(r) == W for r in grid), name
        assert set("".join(grid)) <= {".", "#", "+"}, name
        out.append(f'  {{name="{name}", rows={{' + ",".join(f'"{r}"' for r in grid) + "}},")
        print(name)
        print("\n".join(grid).replace(".", " "))
    out.append("}")
    Path(__file__).with_name("discover_art_data.lua").write_text("\n".join(out) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
