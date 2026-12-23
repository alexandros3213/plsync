"""Source for the cassette mascot (vision3 item 14): 48x48 frames, 3 layers.

A chunky, low-res cassette with a dark translucent shell, a DIY label strip
and a strand of tape sticking up like a tuft of hair. No mouth: it emotes
with its reel eyes, pixel brows, bounce/tilt and props.

Animations (one sheet row each, 4 frames): idle (bob, blink, pencil),
syncing (spinning glowing reels, notes), searching (squint and scan),
success (headphones, happy closed eyes), error (X eyes, tangled tape),
rant (angry brows, shaking, megaphone).

    python assets/aseprite/mascot_src.py        # writes mascot_data.lua
    aseprite -b --script assets/aseprite/export_mascot.lua   # from the project root
"""

from __future__ import annotations

from pathlib import Path

W = H = 48
FRAMES_PER_TAG = 4

# char -> RGBA. The shell is slightly see-through ("dark translucent").
PALETTE: dict[str, tuple[int, int, int, int]] = {
    "o": (11, 12, 18, 255),     # outline / brows
    "s": (35, 38, 58, 225),     # shell
    "S": (52, 56, 84, 235),     # shell detail (screws, bottom guide)
    "h": (86, 92, 132, 255),    # shell rim light
    "l": (232, 226, 204, 255),  # label
    "L": (190, 182, 152, 255),  # label shade / window frame
    "r": (255, 56, 100, 255),   # marker red (label stripe, scribble, X eyes)
    "w": (14, 15, 24, 255),     # window
    "e": (244, 241, 222, 255),  # reel (eye)
    "E": (60, 64, 92, 255),     # reel hub teeth
    "c": (59, 240, 255, 255),   # neon cyan (glow, notes, scan line)
    "C": (59, 240, 255, 110),   # soft glow
    "m": (255, 43, 214, 255),   # neon magenta (headphone cups)
    "t": (122, 74, 42, 255),    # tape
    "T": (168, 105, 61, 255),   # tape highlight
    "y": (255, 200, 69, 255),   # pencil
    "Y": (214, 160, 40, 255),   # pencil shade
    "p": (255, 143, 163, 255),  # eraser
    "g": (154, 160, 180, 255),  # metal
    "G": (104, 110, 132, 255),  # metal shade
    "k": (58, 58, 58, 255),     # graphite
    "n": (198, 236, 224, 255),  # Side B label (mint)
    "N": (150, 196, 182, 255),  # Side B label shade
}

Grid = list[list[str]]
Frame = dict[str, Grid]


def blank() -> Grid:
    return [["."] * W for _ in range(H)]


def new_frame() -> Frame:
    return {"body": blank(), "face": blank(), "props": blank()}


def put(g: Grid, x: int, y: int, ch: str) -> None:
    if 0 <= x < W and 0 <= y < H:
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


# ------------------------------------------------------------------ the cassette
def cassette(f: Frame, dx: int = 0, dy: int = 0, wiggle: int = 0) -> None:
    b = f["body"]
    x0, y0, x1, y1 = 6 + dx, 16 + dy, 41 + dx, 40 + dy
    fill(b, x0 + 1, y0 + 1, x1 - 1, y1 - 1, "s")
    for x in range(x0 + 1, x1):
        put(b, x, y0, "o")
        put(b, x, y1, "o")
    for y in range(y0 + 1, y1):
        put(b, x0, y, "o")
        put(b, x1, y, "o")
    for x in range(x0 + 2, x0 + 16):
        put(b, x, y0 + 1, "h")
    for y in range(y0 + 2, y0 + 9):
        put(b, x0 + 1, y, "h")
    for sx, sy in ((x0 + 2, y0 + 2), (x1 - 2, y0 + 2), (x0 + 2, y1 - 2), (x1 - 2, y1 - 2)):
        put(b, sx, sy, "S")
    # DIY label: red stripe on top, window in the middle, a scribbled title below
    lx0, lx1 = x0 + 4, x1 - 4
    fill(b, lx0, y0 + 2, lx1, y0 + 17, "l")
    fill(b, lx0, y0 + 2, lx1, y0 + 2, "r")
    fill(b, lx0, y0 + 17, lx1, y0 + 17, "L")
    fill(b, x0 + 6, y0 + 7, x1 - 6, y0 + 15, "L")
    fill(b, x0 + 7, y0 + 8, x1 - 7, y0 + 14, "w")
    for i, ch in enumerate("r.rr.r.rrr.r"):
        if ch == "r":
            put(b, lx0 + 3 + i, y0 + 16, "r")
    put(b, lx1 - 3, y0 + 16, "r")  # "A" side mark
    put(b, lx1 - 2, y0 + 16, "r")
    # (no tape between the reels: a strip there reads as a mouth, and it has none)
    # bottom guide (trapezoid) with the capstan holes
    for i, (a, z) in enumerate(((12, 35), (12, 35), (13, 34), (13, 34), (14, 33))):
        fill(b, a + dx, y0 + 18 + i, z + dx, y0 + 18 + i, "S")
    fill(b, 17 + dx, y0 + 20, 18 + dx, y0 + 21, "w")
    fill(b, 29 + dx, y0 + 20, 30 + dx, y0 + 21, "w")
    fill(b, 22 + dx, y0 + 21, 25 + dx, y0 + 22, "w")
    # the tape strand sticking up like a tuft of hair
    tuft = (
        "...tt....",
        "..t..T...",
        "..t...t..",
        "...t..t..",
        ".....t...",
        "....t....",
        "....t....",
        "....T....",
        "....t....",
    ) if not wiggle else (
        "....tt...",
        "...t..T..",
        "...t...t.",
        "....t..t.",
        "......t..",
        ".....t...",
        "....t....",
        "....T....",
        "....t....",
    )
    stamp(b, x0 + 14, y0 - 9, tuft)


REEL = (".eeeee.", "eeeeeee", "eeeeeee", "eeeeeee", "eeeeeee", "eeeeeee", ".eeeee.")
HUB_PLUS = ((3, 2), (2, 3), (4, 3), (3, 4))
HUB_CROSS = ((2, 2), (4, 2), (2, 4), (4, 4))


def eyes(f: Frame, kind: str = "reel", dx: int = 0, dy: int = 0, spin: int = 0, look: int = 0,
         hub: str = "E", glow: str = "") -> None:
    """Reel eyes in the window; ``kind``: reel, blink, squint, happy, x."""
    g = f["face"]
    for ex in (15 + dx, 26 + dx):
        ey = 24 + dy
        if glow:
            for x, y in ((ex + 1, ey - 1), (ex + 5, ey - 1), (ex - 1, ey + 1), (ex + 7, ey + 1),
                         (ex - 1, ey + 5), (ex + 7, ey + 5), (ex + 1, ey + 7), (ex + 5, ey + 7)):
                put(g, x, y, glow)
        if kind == "blink":
            fill(g, ex, ey + 3, ex + 6, ey + 3, "e")
            continue
        if kind == "happy":  # closed, smiling: ^ ^
            stamp(g, ex, ey + 2, ("..eee..", ".e...e.", "e.....e"))
            continue
        if kind == "x":
            for i in range(5):
                put(g, ex + 1 + i, ey + 1 + i, "r")
                put(g, ex + 5 - i, ey + 1 + i, "r")
            continue
        stamp(g, ex, ey, REEL)
        cx = ex + look
        for hx, hy in (HUB_PLUS if spin % 2 == 0 else HUB_CROSS):
            put(g, cx + hx, ey + hy, hub)
        put(g, cx + 3, ey + 3, "w")
        if kind == "squint":  # heavy lids: the top half of each reel is hidden
            fill(g, ex, ey, ex + 6, ey + 2, "w")


def brows(f: Frame, kind: str = "flat", dx: int = 0, dy: int = 0) -> None:
    g = f["face"]
    shapes = {
        "flat": ((0, 2), (1, 2), (2, 2), (3, 2), (4, 2)),
        "raised": ((0, 1), (1, 0), (2, 0), (3, 0), (4, 1)),
        "low": ((0, 3), (1, 3), (2, 3), (3, 3), (4, 3), (0, 2), (4, 2)),
        "angry": ((0, 0), (1, 1), (2, 1), (3, 2), (4, 3)),   # left brow; mirrored on the right
        "worried": ((0, 3), (1, 2), (2, 2), (3, 1), (4, 0)),
    }
    pts = shapes[kind]
    for x, y in pts:  # left brow, 2 px thick
        put(g, 16 + dx + x, 20 + dy + y, "o")
        put(g, 16 + dx + x, 20 + dy + y - 1, "o") if kind == "angry" else None
    for x, y in pts:  # right brow (mirrored)
        put(g, 31 + dx - x, 20 + dy + y, "o")
        put(g, 31 + dx - x, 20 + dy + y - 1, "o") if kind == "angry" else None


# ------------------------------------------------------------------ props
NOTE = ("..ccc", "..c.c", "..c..", "ccc..", "ccc..")
EXCLAIM = ("rr", "rr", "rr", "..", "rr")
DROP = (".c.", "ccc", ".c.")


def pencil(f: Frame, dx: int = 0, dy: int = 0) -> None:
    p = f["props"]
    rows = (
        ".ppp", ".ppp", ".ggg", ".GGG", ".yyY", ".yyY", ".yyY", ".yyY", "yyY.", "yyY.",
        "yyY.", "yyY.", "LLL.", ".L..", ".k..",
    )
    stamp(p, 42 + dx, 24 + dy, rows)


def notes(f: Frame, pts: tuple[tuple[int, int], ...]) -> None:
    for x, y in pts:
        stamp(f["props"], x, y, NOTE)


def headphones(f: Frame, dx: int = 0, dy: int = 0) -> None:
    p = f["props"]
    band = [(9, 15), (10, 13), (11, 12), (12, 11), (13, 10), (14, 10), (15, 9)] + \
           [(x, 9) for x in range(16, 32)] + [(32, 9), (33, 10), (34, 10), (35, 11), (36, 12), (37, 13), (38, 15)]
    for x, y in band:
        put(p, x + dx, y + dy, "g")
        put(p, x + dx, y + dy - 1, "G")
    for x0 in (2, 41):
        fill(p, x0 + dx, 20 + dy, x0 + 4 + dx, 30 + dy, "m")
        fill(p, x0 + dx, 20 + dy, x0 + 4 + dx, 20 + dy, "o")
        fill(p, x0 + dx, 30 + dy, x0 + 4 + dx, 30 + dy, "o")
    for y in range(15, 20):
        put(p, 4 + dx, y + dy, "g")
        put(p, 43 + dx, y + dy, "g")


def megaphone(f: Frame, dx: int = 0, dy: int = 0) -> None:
    rows = (
        "gg......",
        "ggGG....",
        "ggGGgg..",
        "ggGGggrr",
        "ggGGggrr",
        "ggGGgg..",
        "ggGG....",
        "gg......",
    )
    stamp(f["props"], dx, 24 + dy, tuple(r[::-1] for r in rows))  # the wide end faces left


TANGLE = (  # tape spilling out of the capstan holes in loops
    "......tt..tT....Tt.........",
    ".....t..tt..t..t..t........",
    "....t...t...t.t....t...tt..",
    "....T..t.t..tt.....t..t..t.",
    ".tt..tt...t.t.tt..t...t..T.",
    "t..T.......t....tt.....tt..",
    ".tt........................",
)


def tangled_tape(f: Frame, phase: int) -> None:
    art = TANGLE if phase % 2 == 0 else tuple(r[::-1] for r in TANGLE)
    stamp(f["props"], 10 + (phase % 2), 41, art)


def shear(f: Frame, above: int, by: int) -> None:
    """Fake a tilt: rows above ``above`` move ``by`` pixels sideways."""
    for g in f.values():
        for y in range(above):
            row = g[y]
            g[y] = (["."] * by + row[:-by]) if by > 0 else (row[-by:] + ["."] * -by)


# ------------------------------------------------------------------ animations
def idle() -> list[Frame]:
    out = []
    for i, (dy, kind, wig) in enumerate(((0, "reel", 0), (-1, "reel", 0), (0, "reel", 1), (0, "blink", 0))):
        f = new_frame()
        cassette(f, 0, dy, wig)
        eyes(f, kind, 0, dy)
        brows(f, "flat", 0, dy)
        pencil(f, 0, dy)
        out.append(f)
    return out


def syncing() -> list[Frame]:
    out = []
    note_sets = (((2, 8), (40, 4)), ((3, 5), (41, 1)), ((2, 2), (39, 8)), ((4, 9), (40, 5)))
    for i in range(4):
        dy = -1 if i % 2 else 0
        f = new_frame()
        cassette(f, 0, dy, i % 2)
        eyes(f, "reel", 0, dy, spin=i, hub="c", glow="c" if i % 2 == 0 else "C")
        brows(f, "raised", 0, dy)
        notes(f, note_sets[i])
        out.append(f)
    return out


def searching() -> list[Frame]:
    out = []
    for i, look in enumerate((-1, 0, 1, 0)):
        f = new_frame()
        cassette(f, 0, 0, 0)
        eyes(f, "squint", 0, 0, look=look)
        brows(f, "low")
        fill(f["face"], 13, 27 + (i % 2) * 2, 34, 27 + (i % 2) * 2, "C")  # scan line over the window
        if i < 2:
            stamp(f["props"], 40, 10, ("..cc.", ".c..c", "....c", "...c.", "...c.", ".....", "...c."))  # "?"
        out.append(f)
    return out


def success() -> list[Frame]:
    out = []
    note_sets = (((1, 8),), ((42, 4),), ((0, 4),), ((43, 8),))
    for i, dy in enumerate((0, -2, 0, -1)):
        f = new_frame()
        cassette(f, 0, dy, i % 2)
        eyes(f, "happy", 0, dy)
        brows(f, "raised", 0, dy)
        headphones(f, 0, dy)
        notes(f, note_sets[i])
        out.append(f)
    return out


def error() -> list[Frame]:
    out = []
    for i in range(4):
        f = new_frame()
        cassette(f, 0, 1, 0)
        eyes(f, "x", 0, 1)
        brows(f, "worried", 0, 1)
        tangled_tape(f, i)
        if i in (1, 2):
            stamp(f["props"], 40, 12 + i, DROP)  # sweat
        shear(f, 28, 1 if i % 2 == 0 else 0)
        out.append(f)
    return out


def rant() -> list[Frame]:
    out = []
    for i, dx in enumerate((-1, 1, -1, 1)):
        f = new_frame()
        cassette(f, dx + 2, 0, i % 2)
        eyes(f, "reel", dx + 2, 0, spin=i, hub="r")
        brows(f, "angry", dx + 2, 0)
        megaphone(f, 0, 0)
        if i % 2 == 0:
            stamp(f["props"], 45, 6, EXCLAIM)
            stamp(f["props"], 41, 9, EXCLAIM)
        out.append(f)
    return out


# v3.2: talking poses, used while a speech bubble is being typed out.
def talk() -> list[Frame]:
    """Reels turn with the syllables, the brows move, a small bob."""
    out = []
    for i, (dy, br) in enumerate(((0, "flat"), (-1, "raised"), (0, "raised"), (-1, "flat"))):
        f = new_frame()
        cassette(f, 0, dy, i % 2)
        eyes(f, "reel", 0, dy, spin=i, hub="E")
        brows(f, br, 0, dy)
        out.append(f)
    return out


def talk_angry() -> list[Frame]:
    out = []
    for i, dx in enumerate((-1, 1, -1, 1)):
        f = new_frame()
        cassette(f, dx, 0, i % 2)
        eyes(f, "reel", dx, 0, spin=i, hub="r")
        brows(f, "angry", dx, 0)
        out.append(f)
    return out


def line(g: Grid, x0: int, y0: int, x1: int, y1: int, ch: str) -> None:
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    while True:
        put(g, x0, y0, ch)
        if x0 == x1 and y0 == y1:
            return
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def explain() -> list[Frame]:
    """Holds up a pointer stick, eyes on it: "let me show you"."""
    out = []
    for i, (dy, tip_x, look) in enumerate(((0, 45, 1), (-1, 46, 1), (0, 45, 1), (-1, 44, 0))):
        f = new_frame()
        cassette(f, 0, dy, 0)
        eyes(f, "reel", 0, dy, look=look)
        brows(f, "raised", 0, dy)
        p = f["props"]
        line(p, 40, 34 + dy, tip_x, 11 + dy, "G")
        line(p, 41, 34 + dy, tip_x + 1, 11 + dy, "g")
        fill(p, tip_x - 1, 9 + dy, tip_x + 1, 11 + dy, "r")
        out.append(f)
    return out


# ------------------------------------------------------------------ v4.1: Side B and the flip
# vision5: C-90 turns over. Side A says useful things (tips, status), Side B
# the rest (jokes, lore, rants). Side B is the same tape seen from the back:
# the shell mirrored (tuft and rim light on the other side) with a magenta
# label stripe instead of the red one. The flip squeezes the tape to its edge.

def side_b(frames: list[Frame]) -> list[Frame]:
    out = []
    for f in frames:
        g = {k: [row[:] for row in v] for k, v in f.items()}
        swap = {"r": "m", "l": "n", "L": "N"}
        g["body"] = [[swap.get(ch, ch) for ch in reversed(row)] for row in g["body"]]
        out.append(g)
    return out


def squash(f: Frame, factor: float) -> Frame:
    """Scale every layer horizontally around the middle (nearest neighbour)."""
    cx = (W - 1) / 2
    out = {}
    for k, g in f.items():
        ng = blank()
        for y in range(H):
            for x in range(W):
                sx = round(cx + (x - cx) / factor)
                if 0 <= sx < W:
                    ng[y][x] = g[y][sx]
        out[k] = ng
    return out


def flip() -> list[Frame]:
    """Side A turning into Side B (played backwards for B -> A)."""
    a, b = idle()[0], side_b(idle())[0]
    for fr in (a, b):  # no pencil while spinning
        fr["props"] = blank()
    edge = new_frame()
    fill(edge["body"], 22, 17, 25, 39, "s")
    for y in range(17, 40):
        put(edge["body"], 22, y, "o")
        put(edge["body"], 25, y, "o")
    fill(edge["body"], 22, 16, 25, 16, "o")
    fill(edge["body"], 22, 40, 25, 40, "o")
    fill(edge["body"], 23, 18, 24, 18, "h")
    stamp(edge["body"], 22, 7, ("..t.", ".t..", ".t..", "..t.", "..t.", "..T.", "..t.", "..t.", "..t."))
    return [squash(a, 0.62), squash(a, 0.3), edge, squash(b, 0.45)]


BASE_TAGS = (("idle", idle, 3), ("syncing", syncing, 10), ("searching", searching, 4),
             ("success", success, 6), ("error", error, 4), ("rant", rant, 12),
             ("talk", talk, 10), ("talk_angry", talk_angry, 12), ("explain", explain, 4))
TAGS = BASE_TAGS + tuple((f"{n}_b", (lambda m=m: side_b(m())), fps) for n, m, fps in BASE_TAGS)     + (("flip", flip, 12),)


def main() -> None:
    lines = ["return {", f"  w={W}, h={H}, columns={FRAMES_PER_TAG},", "  palette={"]
    for ch, (r, g, b, a) in PALETTE.items():
        lines.append(f'    ["{ch}"]={{{r},{g},{b},{a}}},')
    lines.append("  },")
    frames, tags, n = [], [], 0
    for name, make, fps in TAGS:
        fs = make()
        assert len(fs) == FRAMES_PER_TAG, name
        tags.append(f'    {{name="{name}", from={n + 1}, to={n + len(fs)}, fps={fps}}},')
        for fr in fs:
            for layer in fr.values():
                assert len(layer) == H and all(len(r) == W for r in layer), name
                assert {c for r in layer for c in r} <= set(PALETTE) | {"."}, name
            frames.append("    {fps=%d, %s}," % (fps, ", ".join(
                f'{k}={{' + ",".join('"' + "".join(r) + '"' for r in v) + "}" for k, v in fr.items())))
        n += len(fs)
    lines += ["  tags={", *tags, "  },", "  frames={", *frames, "  },", "}"]
    Path(__file__).with_name("mascot_data.lua").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{n} frames, {len(TAGS)} tags")


if __name__ == "__main__":
    main()
