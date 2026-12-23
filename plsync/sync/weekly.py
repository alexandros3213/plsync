"""Rotating playlists such as Spotify's Discover Weekly (pure helpers).

A rotating playlist is replaced almost completely once a week (Discover Weekly
on Mondays). plsync mirrors it like any playlist, but:

* the removal safety stop does not apply (a full weekly change is expected;
  the incomplete-scrape rule still does);
* when most of its songs change, the old week is either **kept** as a local
  copy playlist named ``<name> (week of Nov 16, 2026)`` (the Monday the week
  started; older copies were named ``<name> November C 2026``), or **replaced**: last week's files are deleted unless
  the song is in another playlist or starred in Navidrome;
* its songs are stored as ``<name>/<year>/Artist - Title.ext``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, timedelta

from plsync.resolve.scoring import fold

ROTATIONS = ("keep", "replace")
NEW_WEEK_FRACTION = 0.5  # this share of last week's songs gone = a new week
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")


def week_monday(day: date) -> date:
    """The Monday of ``day``'s week (Discover Weekly changes on Mondays)."""
    return day - timedelta(days=day.weekday())


def week_letter(monday: date) -> str:
    """A for the month's first Monday, B for the second, ... E for the fifth."""
    return "ABCDE"[(monday.day - 1) // 7]


def copy_name(base: str, monday: date) -> str:
    """``Discover Weekly (week of Nov 16, 2026)``: the Monday the week started.

    (Until v4.0 copies were named ``Discover Weekly November C 2026``, where the
    letter was the week of the month; it read like a leftover placeholder.)"""
    return f"{base} (week of {MONTHS[monday.month - 1][:3]} {monday.day}, {monday.year})"


_NEW_NAME = re.compile(r"^(?P<base>.+) \(week of [A-Z][a-z]{2} \d{1,2}, \d{4}\)$")
_OLD_NAME = re.compile(r"^(?P<base>.+) (?:%s) [A-E] \d{4}$" % "|".join(MONTHS))


def copy_base(name: str) -> str:
    """The playlist name a weekly copy was made from (inverse of copy_name;
    also understands the old ``November C 2026`` names)."""
    m = _NEW_NAME.match(name) or _OLD_NAME.match(name)
    return m.group("base") if m else name


def copy_label(name: str) -> str:
    """The short part of a copy's name: ``week of Nov 16, 2026``."""
    m = _NEW_NAME.match(name)
    if m:
        return name[len(m.group("base")) + 2:-1]
    m = _OLD_NAME.match(name)
    return name[len(m.group("base")) + 1:] if m else name


def copy_id(playlist_id: str, monday: date) -> str:
    return f"{playlist_id}-{monday.isoformat()}"


def is_new_week(old_ids: Iterable[str], new_ids: Iterable[str]) -> bool:
    old, new = set(old_ids), set(new_ids)
    if not old:
        return False
    return len(old - new) / len(old) >= NEW_WEEK_FRACTION


def song_key(artist: str, title: str) -> str:
    """Key used to match a song to a Navidrome star (paths there may be fake)."""
    return f"{fold(artist)}\x1f{fold(title)}"


def is_starred(artists: Iterable[str], title: str, starred: set[str]) -> bool:
    return any(song_key(a, title) in starred for a in artists)
