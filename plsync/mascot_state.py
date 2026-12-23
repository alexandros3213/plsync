"""C-90's memory: how you treat it (affection), counters, and which lore
entries are unlocked. Stored as JSON in ``app_meta`` ("mascot"). The lore
conditions live in ``static/js/mascot-lines.json`` ("when": {fact: minimum});
the server checks them so the browser can't unlock anything by itself."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

KEY = "mascot"
PET_EVERY_S = 10  # a pet counts at most this often
LIMITS = (-20, 100)
EFFECT = {"pet": 1, "poke": -1, "rant": -3, "help": 0, "check": 0, "flip": 0, "leech_seen": 0,
          "leech_off": 0}
SIDES = ("A", "B")  # Side A: tips and status; Side B: jokes, lore, rants
# Vision 9: the anti-leech protest. It comes back at most once per LEECH_GAP_H
# hours; from the LEECH_OPTIN_AFTER-th time on it offers "Don't show again".
LEECH_GAP_H = 20
LEECH_OPTIN_AFTER = 3


def _now() -> datetime:
    return datetime.now(UTC)


class MascotState:
    def __init__(self, db: Any, lines_file: Path, clock=_now) -> None:
        self.db = db
        self.clock = clock
        try:
            self.lines = json.loads(Path(lines_file).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.lines = {}
        self.lore = self.lines.get("lore", [])

    def _load(self) -> dict[str, Any]:
        raw = self.db.meta(KEY)
        try:
            st = json.loads(raw) if raw else {}
        except ValueError:
            st = {}
        st.setdefault("affection", 0)
        for k in ("pets", "pokes", "rants", "helps"):
            st.setdefault(k, 0)
        st.setdefault("unlocked", [])
        st.setdefault("first_seen", self.clock().isoformat(timespec="seconds"))
        st.setdefault("last_pet", None)
        st.setdefault("side", "A")
        st.setdefault("flips", 0)
        st.setdefault("leech_shown", 0)
        st.setdefault("leech_last", None)
        st.setdefault("leech_off", False)
        return st

    def _save(self, st: dict[str, Any]) -> None:
        self.db.set_meta(KEY, json.dumps(st, ensure_ascii=False))

    def facts(self, st: dict[str, Any]) -> dict[str, int]:
        q = lambda sql: int(self.db.query(sql)[0][0] or 0)  # noqa: E731
        first = datetime.fromisoformat(st["first_seen"])
        return {
            "songs": q("SELECT COUNT(*) FROM tracks WHERE status IN ('done', 'owned')"),
            "syncs": q("SELECT COUNT(*) FROM runs WHERE trigger IN ('scheduled', 'manual') AND status IN ('ok', 'cancelled')"),
            "upgrades": q("SELECT COUNT(*) FROM run_events WHERE outcome='upgraded'"),
            "weekly": q("SELECT COUNT(*) FROM playlists WHERE rotation IS NOT NULL"),
            "discovery": q("SELECT COUNT(*) FROM playlists WHERE kind='discovery'"),
            "days": max(0, (self.clock() - first).days),
            "rants": st["rants"], "helps": st["helps"], "pets": st["pets"],
        }

    def _unlock(self, st: dict[str, Any], facts: dict[str, int]) -> list[str]:
        have = set(st["unlocked"])
        new = [entry["id"] for entry in self.lore
               if entry.get("id") and entry["id"] not in have
               and all(facts.get(k, 0) >= v for k, v in (entry.get("when") or {}).items())]
        st["unlocked"] = st["unlocked"] + new
        return new

    def view(self) -> dict[str, Any]:
        st = self._load()
        facts = self.facts(st)
        new = self._unlock(st, facts)
        self._save(st)
        return {"state": st, "facts": facts, "new_lore": new}

    def event(self, kind: str) -> dict[str, Any]:
        if kind not in EFFECT:
            raise ValueError(f"unknown event {kind!r}")
        st = self._load()
        now = self.clock()
        if kind == "pet":
            last = st["last_pet"]
            if last and (now - datetime.fromisoformat(last)).total_seconds() < PET_EVERY_S:
                kind = "check"  # too soon: no change
            else:
                st["last_pet"] = now.isoformat(timespec="seconds")
                st["pets"] += 1
        elif kind in ("poke", "rant", "help"):
            st[kind + "s"] += 1
        elif kind == "leech_seen":  # the protest was shown
            st["leech_shown"] += 1
            st["leech_last"] = now.isoformat(timespec="seconds")
        elif kind == "leech_off":  # "Don't show again"
            st["leech_off"] = True
        elif kind == "flip":  # turned over: the other side of the tape
            st["side"] = "B" if st["side"] == "A" else "A"
            st["flips"] += 1
        st["affection"] = max(LIMITS[0], min(LIMITS[1], st["affection"] + EFFECT[kind]))
        facts = self.facts(st)
        new = self._unlock(st, facts)
        self._save(st)
        return {"state": st, "facts": facts, "new_lore": new}

    # -- vision 9: C-90's politics -------------------------------------------------------------

    def _line(self, group: str, key: str, stats: dict[str, Any]) -> str:
        import random

        options = (self.lines.get(group) or {}).get(key) or []
        if not options:
            return ""
        text = random.choice(options)
        top = (stats.get("top_shared") or [{}])[0]
        values = {k: v for k, v in stats.items() if isinstance(v, (int, float, str))}
        values.update(top_song=top.get("name", "nothing yet"), top_times=top.get("times", 0),
                      gb=round((stats.get("uploaded_bytes") or 0) / 1e9, 1))
        try:
            return text.format(**values)
        except (KeyError, IndexError, ValueError):
            return text

    def stats_line(self, stats: dict[str, Any]) -> dict[str, Any]:
        """What C-90 says about your Soulseek stats, and whether the leech
        protest should show now (``leech``: None or {"text", "can_silence"})."""
        verdict = stats.get("verdict") or "new"
        out: dict[str, Any] = {"verdict": verdict, "text": self._line("stats", verdict, stats), "leech": None}
        if verdict != "leech":
            return out
        st = self._load()
        if st["leech_off"]:
            return out
        last = st["leech_last"]
        if last and (self.clock() - datetime.fromisoformat(last)).total_seconds() < LEECH_GAP_H * 3600:
            return out
        out["leech"] = {"text": self._line("leech", "protest", stats),
                        "can_silence": st["leech_shown"] + 1 >= LEECH_OPTIN_AFTER,
                        "times": st["leech_shown"]}
        return out
