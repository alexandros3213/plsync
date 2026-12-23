"""Resolver tests against an in-memory fake of the slskd API."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest

from conftest import make_flac, make_mp3
from plsync.config import MatchConfig, SlskdConfig
from plsync.models import Track
from plsync.resolve.slskd_client import (
    AudioInfo,
    CandidateFailed,
    ResolveError,
    Resolver,
    SlskdApi,
    check_audio,
    find_transfer,
    inspect_audio,
    locate_download,
)

TRACK = Track("4uLU6hMCjMI75M1A2tKUQC", ("Rick Astley",), "Never Gonna Give You Up",
              "Whenever You Need Somebody", 10_000, 0, 1)


class FakeApi:
    """Simulates slskd: searches return canned responses, and enqueueing a
    file 'downloads' it by writing a fixture into staging."""

    def __init__(self, staging: Path, responses: list[dict[str, Any]], behaviours: dict[str, str]) -> None:
        self.staging = staging
        self.responses = responses
        self.behaviours = behaviours  # username -> ok | errored | short | bad_audio | wrong_length | stuck
        self.transfers: dict[str, list[dict[str, Any]]] = {}
        self.searches: list[str] = []
        self.cancelled: list[str] = []
        self.deleted_searches: list[str] = []

    def start_search(self, text: str) -> str:
        self.searches.append(text)
        return f"s{len(self.searches)}"

    def get_search(self, search_id: str) -> dict[str, Any]:
        return {"id": search_id, "isComplete": True, "state": "Completed, TimedOut"}

    def get_responses(self, search_id: str) -> list[dict[str, Any]]:
        return self.responses

    def delete_search(self, search_id: str) -> None:
        self.deleted_searches.append(search_id)

    def enqueue(self, username: str, filename: str, size: int) -> None:
        mode = self.behaviours.get(username, "ok")
        parent, base = filename.split("\\")[-2:]
        dest = self.staging / parent / base
        dest.parent.mkdir(parents=True, exist_ok=True)
        state, transferred = "Completed, Succeeded", size
        if mode == "ok":
            maker = make_flac if base.endswith(".flac") else make_mp3
            maker(dest, 10)
        elif mode == "wrong_length":
            make_flac(dest, 60)
        elif mode == "near_length":
            make_flac(dest, 25)
        elif mode == "bad_audio":
            dest.write_bytes(b"\x00" * size)
        elif mode == "errored":
            dest.write_bytes(b"\x00" * 10)
            state, transferred = "Completed, Errored", 10
        elif mode == "short":
            dest.write_bytes(b"\x00" * 10)
            transferred = 10
        elif mode == "stuck":
            state, transferred = "Queued, Remotely", 0
        if mode in ("ok", "wrong_length", "near_length"):
            assert dest.stat().st_size == size, "advertise FLAC_SIZE for synthetic FLACs"
        self.transfers.setdefault(username, []).append({
            "id": f"t-{username}", "filename": filename, "state": state,
            "size": size, "bytesTransferred": transferred, "requestedAt": "2026-11-07T10:00:00",
        })

    def user_downloads(self, username: str) -> list[dict[str, Any]]:
        return list(self.transfers.get(username, []))

    def cancel(self, username: str, transfer_id: str, remove: bool = True) -> None:
        self.cancelled.append(transfer_id)
        self.transfers[username] = [t for t in self.transfers.get(username, []) if t["id"] != transfer_id]


FLAC_SIZE = 42  # bytes of a synthetic STREAMINFO-only FLAC from make_flac()


def response(user: str, filename: str, size: int = FLAC_SIZE, **file_kw: Any) -> dict[str, Any]:
    return {"username": user, "hasFreeUploadSlot": True, "queueLength": 0, "uploadSpeed": 1_000_000,
            "files": [{"filename": filename, "size": size, "length": 10, **file_kw}]}


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += max(s, 1.0)


def make_resolver(tmp_path: Path, responses: list[dict[str, Any]], behaviours: dict[str, str]):
    staging = tmp_path / "staging"
    staging.mkdir(exist_ok=True)
    api = FakeApi(staging, responses, behaviours)
    clock = Clock()
    cfg = SlskdConfig(staging_dir=staging, queue_timeout_s=30, stall_timeout_s=30, download_timeout_s=60)
    return Resolver(api, cfg, MatchConfig(), sleep=clock.sleep, clock=clock), api, staging  # type: ignore[arg-type]


def test_happy_path_returns_validated_file(tmp_path: Path) -> None:
    resolver, api, staging = make_resolver(
        tmp_path, [response("good", "Music\\Rick Astley\\01 Never Gonna Give You Up.flac")], {})
    statuses: list[str] = []
    result = resolver.resolve(TRACK, lambda s, _d: statuses.append(s))
    assert result.path.is_file() and result.audio.fmt == "flac"
    assert statuses[0] == "searching" and statuses[-1] == "downloading"
    assert api.deleted_searches  # searches are cleaned up
    assert "t-good" in api.cancelled  # transfer record removed after success


@pytest.mark.parametrize("mode", ["errored", "short", "bad_audio", "wrong_length", "stuck"])
def test_bad_download_is_deleted_and_next_candidate_used(tmp_path: Path, mode: str) -> None:
    responses = [
        {**response("bad", "A\\Rick Astley\\Never Gonna Give You Up.flac"), "uploadSpeed": 9_000_000},
        response("good", "B\\Rick Astley\\Never Gonna Give You Up.flac"),
    ]
    resolver, api, staging = make_resolver(tmp_path, responses, {"bad": mode})
    result = resolver.resolve(TRACK)
    assert result.candidate.username == "good"
    assert not (staging / "Rick Astley" / "Never Gonna Give You Up.flac").exists() or \
        result.path == staging / "Rick Astley" / "Never Gonna Give You Up.flac"
    # the bad peer's file must be gone; only the good one remains
    files = [p for p in staging.rglob("*") if p.is_file()]
    assert files == [result.path]


def test_all_candidates_fail_raises(tmp_path: Path) -> None:
    resolver, api, staging = make_resolver(
        tmp_path, [response("bad", "A\\Rick Astley\\Never Gonna Give You Up.flac")], {"bad": "errored"})
    with pytest.raises(ResolveError, match="all candidates failed"):
        resolver.resolve(TRACK)
    assert not [p for p in staging.rglob("*") if p.is_file()]


def test_no_results_tries_every_query_then_fails(tmp_path: Path) -> None:
    t = replace(TRACK, title="Never Gonna Give You Up (feat. Nobody) - 2011 Remaster")
    resolver, api, _ = make_resolver(tmp_path, [], {})
    with pytest.raises(ResolveError, match="no acceptable"):
        resolver.resolve(t)
    assert len(api.searches) >= 3


# ------------------------------------------------------------ pure helpers

def test_find_transfer_picks_newest() -> None:
    ts = [{"filename": "a", "requestedAt": "2026-01-01", "id": 1},
          {"filename": "a", "requestedAt": "2026-06-01", "id": 2},
          {"filename": "b", "requestedAt": "2027-01-01", "id": 3}]
    assert find_transfer(ts, "a")["id"] == 2
    assert find_transfer(ts, "zzz") is None


def test_locate_download_handles_suffix_and_size(tmp_path: Path) -> None:
    d = tmp_path / "Album"
    d.mkdir()
    (d / "01 Song [live].flac").write_bytes(b"x" * 5)  # wrong size
    (d / "01 Song [live]_639012.flac").write_bytes(b"x" * 9)
    found = locate_download(tmp_path, "@@peer\\Music\\Album\\01 Song [live].flac", 9)
    assert found == d / "01 Song [live]_639012.flac"
    assert locate_download(tmp_path, "x\\Album\\missing.flac", 9) is None


def test_check_audio_rules(tmp_path: Path) -> None:
    cfg = MatchConfig()
    check_audio(AudioInfo("flac", 11.0, None, False), TRACK, cfg)
    with pytest.raises(CandidateFailed, match="length"):
        check_audio(AudioInfo("flac", 20.0, None, False), TRACK, cfg)
    with pytest.raises(CandidateFailed, match="bitrate"):
        check_audio(AudioInfo("mp3", 10.0, 192, False), TRACK, cfg)
    check_audio(AudioInfo("mp3", 10.0, 240, True), TRACK, cfg)  # V0-ish VBR ok
    with pytest.raises(CandidateFailed, match="format"):
        check_audio(AudioInfo("flac", 10.0, None, False), TRACK, MatchConfig(allowed_formats=["mp3"]))


def test_inspect_audio(tmp_path: Path) -> None:
    info = inspect_audio(make_mp3(tmp_path / "a.mp3", 10, bitrate=320))
    assert info.fmt == "mp3" and info.bitrate_kbps == 320 and abs(info.length_s - 10) < 0.2
    info = inspect_audio(make_flac(tmp_path / "a.flac", 10))
    assert info.fmt == "flac" and abs(info.length_s - 10) < 0.01
    bad = tmp_path / "bad.flac"
    bad.write_bytes(b"garbage")
    with pytest.raises(CandidateFailed):
        inspect_audio(bad)


# ------------------------------------------------------------ HTTP wrapper

def test_api_sends_key_and_flattens_transfers() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/transfers/downloads/peer"):
            return httpx.Response(200, json={"username": "peer", "directories": [
                {"directory": "A", "files": [{"id": "1", "filename": "A\\x.flac"}]},
                {"directory": "B", "files": [{"id": "2", "filename": "B\\y.flac"}]}]})
        return httpx.Response(404)

    client = httpx.Client(base_url="http://slskd/api/v0", headers={"X-API-Key": "k" * 20},
                          transport=httpx.MockTransport(handler))
    api = SlskdApi(SlskdConfig(api_key="k" * 20), client)
    assert [t["id"] for t in api.user_downloads("peer")] == ["1", "2"]
    assert api.user_downloads("nobody") == []
    assert seen[0].headers["X-API-Key"] == "k" * 20


def test_near_length_file_is_held_not_deleted(tmp_path: Path) -> None:
    """A file 15 s off is kept in the hold folder for the user to judge; one
    50 s off is discarded; both leave staging clean."""
    from plsync.resolve.slskd_client import ResolveError
    resolver, api, staging = make_resolver(tmp_path, [
        response("far", "Music\\Rick Astley A\\01 Never Gonna Give You Up.flac"),
        response("near", "Music\\Rick Astley B\\01 Never Gonna Give You Up.flac"),
    ], {"far": "wrong_length", "near": "near_length"})
    hold = tmp_path / "held"
    with pytest.raises(ResolveError) as err:
        resolver.resolve(TRACK, hold_dir=hold)
    held = err.value.held
    assert held is not None and held.candidate.username == "near" and held.path.is_file()
    assert held.path.parent == hold and "25.0s" in held.reason
    assert not any(p.is_file() for p in staging.rglob("*"))
    # Without a hold folder nothing is kept.
    with pytest.raises(ResolveError) as err2:
        resolver.resolve(TRACK)
    assert err2.value.held is None


def test_excluded_files_are_not_tried(tmp_path: Path) -> None:
    from plsync.resolve.slskd_client import ResolveError
    name = "Music\\Rick Astley B\\01 Never Gonna Give You Up.flac"
    resolver, api, staging = make_resolver(tmp_path, [response("near", name)], {})
    with pytest.raises(ResolveError, match="no acceptable"):
        resolver.resolve(TRACK, exclude={("near", name)})
