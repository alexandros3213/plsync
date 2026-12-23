"""Makes app/src/main/res/font/commissioner.ttf out of Google Fonts' Commissioner.

    pip install fonttools
    python cut_font.py "Commissioner[FLAR,VOLM,slnt,wght].ttf" ../app/src/main/res/font/commissioner.ttf

Keeps one file with every weight from 400 to 800 and the scripts the app needs (Latin, Greek, Cyrillic): 320 kB
instead of 730 kB. To support another script, add its Unicode range to SCRIPTS.
"""
import io
import sys

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

SCRIPTS = [
    (0x20, 0x7E), (0xA0, 0x24F), (0x259, 0x259), (0x2B0, 0x2FF), (0x300, 0x36F), (0x1E00, 0x1EFF),  # Latin
    (0x370, 0x3FF), (0x1F00, 0x1FFF),  # Greek
    (0x400, 0x52F),  # Cyrillic
    (0x2000, 0x206F), (0x2070, 0x209F), (0x20A0, 0x20BF), (0x2100, 0x214F), (0x2190, 0x2199), (0x2212, 0x2212),
    (0x2260, 0x2265), (0xFB01, 0xFB02),  # punctuation, currencies, signs, ligatures
]
FEATURES = ["kern", "mark", "mkmk", "ccmp", "locl", "liga", "tnum", "pnum", "lnum", "calt", "case"]


def cut(source: str, target: str) -> None:
    options = subset.Options()
    options.layout_features = FEATURES
    options.name_IDs = ["*"]
    options.notdef_outline = True
    options.hinting = False
    options.glyph_names = False
    font = TTFont(source)
    cutter = subset.Subsetter(options)
    cutter.populate(unicodes={c for first, last in SCRIPTS for c in range(first, last + 1)})
    cutter.subset(font)
    halfway = io.BytesIO()
    font.save(halfway)
    halfway.seek(0)
    axes = {"FLAR": 0, "VOLM": 0, "slnt": 0, "wght": (400, 400, 800)}
    instancer.instantiateVariableFont(TTFont(halfway), axes).save(target)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    cut(sys.argv[1], sys.argv[2])
