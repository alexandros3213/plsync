"""Disc, the CD mascot (vision5 item 9).

Everything Disc does happens in the browser (static/ui.js, loaded on every
page while the plugin is on). The server side only logs when it is switched
on, so the plugin's card shows it is alive. It reads no music and uses no
network.
"""

from __future__ import annotations

from typing import Any


def register(api: Any) -> None:
    api.log("Disc is on the shelf. Open plsync on a wide screen to see it.")

    @api.on("settings_changed")
    def changed(settings: dict[str, Any], **_: Any) -> None:
        api.log(f"settings: size {settings.get('size')}, talks with C-90: {settings.get('talk_to_c90')}")
