from __future__ import annotations

import pytest

from plsync.library.match import LibraryItem, build_title_index, find_owned, score_item
from plsync.models import Track
from plsync.resolve.scoring import fold

SID = "4uLU6hMCjMI75M1A2tKUQC"


def track(title: str, artists: tuple[str, ...] = ("Rick Astley",), ms: int = 213_000, sid: str = SID) -> Track:
    return Track(sid, artists, title, None, ms, 0)


def item(title: str | None, artists: tuple[str, ...] = ("Rick Astley",), ms: int | None = 213_000,
         path: str = "a/b.flac", sid: str | None = None) -> LibraryItem:
    return LibraryItem(path, artists, title, None, ms, sid)


# ---- fold keeps every script (regression: it used to drop non-Latin letters)

@pytest.mark.parametrize("raw,expected", [
    ("Καλημέρα Σας", "καλημερα σασ"),  # casefold: final sigma ς -> σ, so both spellings meet
    ("タイム・リミット", "タイム リミット"),
    ("Привет, мир!", "привет мир"),
    ("Beyoncé – Déjà Vu!", "beyonce deja vu"),
    ("AC/DC", "ac dc"),
    ("snake_case", "snake case"),
])
def test_fold_unicode(raw: str, expected: str) -> None:
    assert fold(raw) == expected


# ---- matching -----------------------------------------------------------------

def test_spotify_id_tag_is_exact_even_if_tags_differ() -> None:
    m = score_item(track("Never Gonna Give You Up"), item("Totally different", ms=1, sid=SID),
                   mode="strict", duration_tolerance_s=3)
    assert m and m.score == 100 and "SPOTIFY_TRACK_ID" in m.reason


def test_fuzzy_match_tolerates_feat_and_remaster() -> None:
    t = track("Never Gonna Give You Up (feat. Nobody) - 2012 Remaster")
    assert find_owned(t, [item("Never Gonna Give You Up")], duration_tolerance_s=3)


def test_fuzzy_match_tolerates_artist_feat_in_file() -> None:
    t = track("Song", artists=("Daft Punk",), ms=200_000)
    assert find_owned(t, [item("Song", artists=("Daft Punk feat. Pharrell",), ms=201_000)])


@pytest.mark.parametrize("title", ["Never Gonna Give You Up (Live)", "Never Gonna Give You Up - Acoustic",
                                   "Never Gonna Give You Up (Remix)"])
def test_variant_versions_never_match(title: str) -> None:
    assert find_owned(track("Never Gonna Give You Up"), [item(title)]) is None


def test_live_matches_live() -> None:
    assert find_owned(track("Lake of Fire (Live)"), [item("Lake of Fire (Live)")])


@pytest.mark.parametrize("delta_ms,ok", [(0, True), (2_900, True), (3_100, False), (-3_100, False)])
def test_duration_tolerance(delta_ms: int, ok: bool) -> None:
    m = find_owned(track("X Song"), [item("X Song", ms=213_000 + delta_ms)], duration_tolerance_s=3)
    assert bool(m) is ok


def test_strict_needs_exact_title_artist_and_tight_duration() -> None:
    t = track("Never Gonna Give You Up")
    assert find_owned(t, [item("never gonna give you up!")], mode="strict")
    assert find_owned(t, [item("Never Gona Give You Up")], mode="strict") is None  # typo
    assert find_owned(t, [item("Never Gonna Give You Up", ms=215_500)], mode="strict") is None  # 2.5 s
    assert find_owned(t, [item("Never Gonna Give You Up", ms=None)], mode="strict") is None
    assert find_owned(t, [item("Never Gonna Give You Up", ms=None)], mode="fuzzy")  # fuzzy allows


def test_wrong_artist_rejected() -> None:
    assert find_owned(track("Hello", artists=("Adele",), ms=295_000),
                      [item("Hello", artists=("Lionel Richie",), ms=295_000)]) is None


def test_greek_script_tags_match_greek_spotify_title() -> None:
    t = track("Ξενιτεμένα", artists=("Κωνσταντής Πιστιόλης",), ms=240_000)
    assert find_owned(t, [item("Ξενιτεμενα", artists=("Κωνσταντής Πιστιόλης",), ms=241_000)])


def test_japanese_title_matches() -> None:
    t = track("タイム・リミット", artists=("CASIOPEA",), ms=300_000)
    assert find_owned(t, [item("タイム・リミット", artists=("Casiopea",), ms=300_500)])


def test_untitled_file_never_matches_by_tags() -> None:
    assert find_owned(track("Anything"), [item(None)]) is None


def test_best_of_several_and_index_agree() -> None:
    items = [item("Never Gonna Give You Up", ms=216_000, path="far.flac"),
             item("Never Gonna Give You Up", ms=213_100, path="close.flac"),
             item("Something Else", path="other.flac")]
    t = track("Never Gonna Give You Up")
    plain = find_owned(t, items)
    indexed = find_owned(t, build_title_index(items))
    assert plain and indexed and plain.item.path == indexed.item.path == "close.flac"


def test_index_finds_spotify_id_without_title_overlap() -> None:
    idx = build_title_index([item("zzz", sid=SID, path="tagged.flac")])
    assert find_owned(track("Never Gonna Give You Up"), idx).item.path == "tagged.flac"
