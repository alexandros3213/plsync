"""A template plsync plugin: it counts the songs plsync downloads.

Every part a plugin can have is here, each as small as possible:
an event (track_installed), a timer (@api.every), a route the panel and the
page widget read (status), storage (api.get / api.put) and a log line.
See GUIDE.md (docs/plugins.md in plsync) for the whole API.
"""

from __future__ import annotations

from typing import Any


def register(api: Any) -> None:
    """Runs when the plugin is switched on. Set up hooks here; do the work in them."""

    @api.on("track_installed")
    def counted(song: dict[str, Any], **_: Any) -> None:
        n = api.get("count", 0) + 1
        api.put("count", n)
        api.put("last", f"{song['artist']} – {song['title']}")
        api.log(f"song #{n}: {song['artist']} – {song['title']}")

    @api.every(60)
    def hourly() -> None:
        api.log(f"still counting: {api.get('count', 0)} so far")

    @api.route("status")
    def status(query: dict[str, str], body: Any) -> dict[str, Any]:
        return {"count": api.get("count", 0), "last": api.get("last")}

    @api.route("reset", methods=("POST",))
    def reset(query: dict[str, str], body: Any) -> dict[str, Any]:
        api.put("count", 0)
        api.delete("last")
        return {"count": 0}
