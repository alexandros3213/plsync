"""Phase E: every sprite, illustration and font the UI references exists."""

from __future__ import annotations

import json
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "plsync" / "web" / "static"


def test_manifest_sprites_exist() -> None:
    m = json.loads((STATIC / "sprites" / "manifest.json").read_text(encoding="utf-8"))
    for name in m["icons"]:
        png = STATIC / "sprites" / "icons" / f"{name}.png"
        assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", name
    assert {"queue", "export", "weekly"} <= set(m["icons"])
    for art in m["discover"]:
        for layer in ("ink", "accent"):
            assert (STATIC / "sprites" / "discover" / f"{art}-{layer}.png").is_file(), (art, layer)


def test_fonts_in_css_exist_with_licences() -> None:
    css = (STATIC / "css" / "theme.css").read_text(encoding="utf-8")
    fonts = re.findall(r'url\("/static/fonts/([^"]+)"\)', css)
    assert {"departure-mono-400-normal.woff2", "press-start-2p-latin-400-normal.woff2"} <= set(fonts)
    for f in fonts:
        assert (STATIC / "fonts" / f).read_bytes()[:4] == b"wOF2", f
    for lic in ("OFL-DepartureMono.txt", "OFL-PressStart2P.txt"):
        assert "Open Font License" in (STATIC / "fonts" / lic).read_text(encoding="utf-8")


def test_mascot_sheet_matches_its_json_and_has_lines() -> None:
    import struct

    meta = json.loads((STATIC / "sprites" / "mascot.json").read_text(encoding="utf-8"))
    png = (STATIC / "sprites" / meta["sheet"]).read_bytes()
    width, height = struct.unpack(">II", png[16:24])
    assert width == meta["frameWidth"] * meta["columns"]
    assert height == meta["frameHeight"] * len(meta["tags"])
    moods = {"idle", "syncing", "searching", "success", "error", "rant"}
    poses = moods | {"talk", "talk_angry", "explain"}
    # v4.1: every pose also on Side B, plus the flip between the sides
    assert set(meta["tags"]) == poses | {f"{p}_b" for p in poses} | {"flip"}
    assert sorted(t["row"] for t in meta["tags"].values()) == list(range(len(meta["tags"])))
    lines = json.loads((STATIC / "js" / "mascot-lines.json").read_text(encoding="utf-8"))
    for context in moods | {"tip"}:
        assert lines[context]["calm"], context  # something to say at "Tips only"
        for line in lines[context]["calm"] + lines[context]["edgy"]:
            assert 0 < len(line) <= 160 and line.count(". ") <= 2, line  # 1-2 sentences
    assert len(lines["rant"]["edgy"]) >= 4
    assert (STATIC.parents[2] / "assets" / "aseprite" / "mascot.aseprite").is_file()  # the source is kept


def test_theme_axes_match_the_pre_paint_script() -> None:
    """index.html sets the theme before paint; its choices must match core.js."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    core = (STATIC / "js" / "core.js").read_text(encoding="utf-8")
    for axis, values in (("font", ["mono", "departure", "regular"]), ("heading", ["body", "silkscreen", "press"]),
                         ("sound", ["off", "on"]), ("snark", ["full", "tips", "off"]),
                         ("motion", ["full", "default", "reduced"]), ("voice", ["on", "off"])):
        listed = "[" + ", ".join(f'"{v}"' for v in values) + "]"
        assert f"{axis}: {listed}" in core, axis
        assert listed in html, axis


def test_c90_props_and_v41_lines() -> None:
    """The click-for-more arrow and the deck (v4.1), and the new line sets."""
    import struct

    for name in ("next", "deck"):
        meta = json.loads((STATIC / "sprites" / f"{name}.json").read_text(encoding="utf-8"))
        png = (STATIC / "sprites" / meta["sheet"]).read_bytes()
        assert struct.unpack(">II", png[16:24]) == (meta["frameWidth"] * meta["frames"], meta["frameHeight"])
        assert (STATIC.parents[2] / "assets" / "aseprite" / f"{name}.aseprite").is_file()
    lines = json.loads((STATIC / "js" / "mascot-lines.json").read_text(encoding="utf-8"))
    sharing = lines["sharing"]["calm"]
    for wanted in ("Sharing is caring.", "Good music travels peer-to-peer. Open a folder and join the circle.",
                   "Friends don't let friends settle for 128kbps.",
                   "You wouldn't gatekeep a perfect album, would you?"):
        assert wanted in sharing
    assert any(line.startswith("Check on slskd!") for line in lines["messages"]["reminder"])
    assert all("{song}" in line or "{artist}" in line for line in lines["loved"])
    assert set(lines["sides"]) == {"A", "B"}
