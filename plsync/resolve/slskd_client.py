"""slskd REST API wrapper and the search -> download -> validate pipeline.

API used (slskd ``/api/v0``, authenticated with the ``X-API-Key`` header):

* ``POST   /searches``                            start a search
* ``GET    /searches/{id}``                       poll search state
* ``GET    /searches/{id}/responses``             read results
* ``DELETE /searches/{id}``                       clean up
* ``POST   /transfers/downloads/{username}``      enqueue ``[{filename, size}]``
* ``GET    /transfers/downloads/{username}``      transfer state for a peer
* ``DELETE /transfers/downloads/{username}/{id}`` cancel (``?remove=true`` forgets it)

A download is accepted only when **all** of these hold:

1. the transfer state is exactly ``Completed, Succeeded``;
2. ``bytesTransferred`` and the transfer ``size`` equal the advertised size;
3. the file on disk has the advertised size;
4. mutagen opens it as FLAC/MP3 (an allowed format) and its length is within
   the tolerance of the Spotify duration (and MP3 bitrate meets the floor).

Otherwise the file and the transfer record are removed and the next candidate
is tried.
"""

from __future__ import annotations

import glob
import logging
import re
import shutil
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import mutagen
from mutagen.flac import FLAC
from mutagen.mp3 import MP3, BitrateMode
from mutagen.wave import WAVE

from plsync.common.retry import request_with_retry
from plsync.config import MatchConfig, SlskdConfig
from plsync.models import Track
from plsync.resolve.pacing import PacingStopped, SearchLimiter
from plsync.resolve.scoring import (
    Candidate,
    build_queries,
    peer_penalty,
    rank_candidates,
    split_remote_path,
    variant_queries,
)

log = logging.getLogger(__name__)

STATE_SUCCEEDED = "Completed, Succeeded"


class ResolveError(RuntimeError):
    """No candidate could be downloaded and validated.

    ``kind`` says why, for the run log:
    * ``not_found``: no search result passed the filters;
    * ``mismatch``: a file was downloaded but was not the expected recording or
      quality (length, format, bit depth, sample rate, bitrate);
    * ``transfer``: every attempt failed at the peer/transfer stage.
    """

    def __init__(self, message: str, kind: str = "transfer", held: HeldFile | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.held = held  # a near-miss file kept for the user to judge


class CandidateFailed(RuntimeError):
    """One candidate failed; try the next."""

    kind = "transfer"


class CandidateFake(CandidateFailed):
    """A "lossless" file whose spectrum says it was made from a lossy one."""

    kind = "fake"


class CandidateMismatch(CandidateFailed):
    """The downloaded file is not the expected recording or quality.
    ``holdable``: close enough that a person should listen and decide (the
    length is a little off), rather than certainly wrong."""

    kind = "mismatch"

    def __init__(self, message: str, holdable: bool = False) -> None:
        super().__init__(message)
        self.holdable = holdable


# A length difference up to this is held for review instead of discarded
# (different edit, silence at the end, a radio version...).
HOLD_MAX_DELTA_S = 30.0


def audio_quality(info: AudioInfo) -> str:
    """Short human label, e.g. "flac 24-bit/96 kHz" or "mp3 320 kbps"."""
    if info.fmt == "flac" and info.bit_depth and info.sample_rate:
        return f"flac {info.bit_depth}-bit/{info.sample_rate / 1000:g} kHz"
    if info.fmt == "wav" and info.bit_depth and info.sample_rate:
        return f"flac {info.bit_depth}-bit/{info.sample_rate / 1000:g} kHz (from WAV)"
    if info.fmt == "mp3" and info.bitrate_kbps:
        return f"mp3 {info.bitrate_kbps} kbps{' VBR' if info.vbr else ''}"
    return info.fmt


def is_terminal(state: str) -> bool:
    return state.startswith("Completed")


def is_succeeded(state: str) -> bool:
    return state.strip() == STATE_SUCCEEDED


# --------------------------------------------------------------------------
# Thin API wrapper
# --------------------------------------------------------------------------


class SlskdApi:
    def __init__(self, config: SlskdConfig, client: httpx.Client | None = None) -> None:
        self.config = config
        self._client = client or httpx.Client(
            base_url=f"{config.base_url}/api/v0",
            timeout=config.timeout_s,
            headers={"X-API-Key": config.api_key, "Accept": "application/json"},
        )

    def close(self) -> None:
        self._client.close()

    def reconfigure(self, base_url: str, api_key: str, web_user: str | None = None,
                    web_password: str | None = None) -> bool:
        """Point at another slskd (address, API key and, optionally, its web
        login, which lets plsync ask slskd to reconnect to Soulseek).
        True when something changed."""
        base_url = base_url.rstrip("/")
        web = {} if web_user is None else {"web_user": web_user, "web_password": web_password or ""}
        same_web = all(getattr(self.config, k) == v for k, v in web.items())
        if base_url == self.config.base_url and api_key == self.config.api_key:
            if not same_web:
                self.config = replace(self.config, **web)
                return True
            return False
        old = self._client
        self.config = replace(self.config, base_url=base_url, api_key=api_key, **web)
        self._client = httpx.Client(base_url=f"{base_url}/api/v0", timeout=self.config.timeout_s,
                                    headers={"X-API-Key": api_key, "Accept": "application/json"})
        old.close()
        return True

    def _req(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        return request_with_retry(self._client, method, path, **kwargs)

    def ping(self) -> bool:
        try:
            self._req("GET", "/application", attempts=1)
            return True
        except httpx.HTTPError:
            return False

    def share_counts(self) -> dict[str, int]:
        """How many folders and files slskd shares on Soulseek (read-only)."""
        data = self._req("GET", "/shares", attempts=1).json()
        return summarise_shares(data)

    def uploads(self) -> Any:
        """slskd's uploads ([{username, directories: [{files}]}]), read-only."""
        return self._req("GET", "/transfers/uploads", attempts=1).json()

    def rescan_shares(self) -> bool:
        """Ask slskd to rescan its shares (after plsync changed the share folder)."""
        try:
            self._req("PUT", "/shares", attempts=1)
            return True
        except httpx.HTTPError as exc:
            log.info("could not ask slskd to rescan its shares: %s", exc)
            return False

    def unread_messages(self) -> int:
        """Private messages from other Soulseek users not read yet in slskd
        (read-only; plsync never answers or marks them read)."""
        data = self._req("GET", "/conversations", attempts=1).json()
        return count_unread(data)

    def start_search(self, text: str) -> str:
        search_id = str(uuid.uuid4())
        self._req(
            "POST",
            "/searches",
            json={
                "id": search_id,
                "searchText": text,
                "searchTimeout": self.config.search_timeout_s * 1000,
                "responseLimit": self.config.search_response_limit,
                "filterResponses": True,
            },
        )
        return search_id

    def get_search(self, search_id: str) -> dict[str, Any]:
        return self._req("GET", f"/searches/{search_id}").json()

    def get_responses(self, search_id: str) -> list[dict[str, Any]]:
        data = self._req("GET", f"/searches/{search_id}/responses").json()
        return data if isinstance(data, list) else []

    def delete_search(self, search_id: str) -> None:
        try:
            self._req("DELETE", f"/searches/{search_id}", attempts=1)
        except httpx.HTTPError as exc:
            log.debug("could not delete search %s: %s", search_id, exc)

    def enqueue(self, username: str, filename: str, size: int) -> None:
        self._req(
            "POST",
            f"/transfers/downloads/{username}",
            json=[{"filename": filename, "size": size}],
        )

    def user_downloads(self, username: str) -> list[dict[str, Any]]:
        """Flatten ``{directories: [{files: [...]}]}`` into a list of transfers."""
        try:
            data = self._req("GET", f"/transfers/downloads/{username}").json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return []
            raise
        files: list[dict[str, Any]] = []
        for directory in (data or {}).get("directories", []) or []:
            files.extend(directory.get("files", []) or [])
        return files

    def cancel(self, username: str, transfer_id: str, remove: bool = True) -> None:
        try:
            self._req(
                "DELETE",
                f"/transfers/downloads/{username}/{transfer_id}",
                params={"remove": str(remove).lower()},
                attempts=2,
            )
        except httpx.HTTPError as exc:
            log.debug("cancel %s/%s failed: %s", username, transfer_id, exc)


def find_transfer(transfers: list[dict[str, Any]], filename: str) -> dict[str, Any] | None:
    """Newest transfer for ``filename`` (pure)."""
    matches = [t for t in transfers if t.get("filename") == filename]
    if not matches:
        return None
    return max(matches, key=lambda t: str(t.get("requestedAt") or t.get("enqueuedAt") or ""))


# --------------------------------------------------------------------------
# Local-file validation (pure apart from reading the file)
# --------------------------------------------------------------------------


@dataclass
class AudioInfo:
    fmt: str
    length_s: float
    bitrate_kbps: int | None
    vbr: bool
    bit_depth: int | None = None
    sample_rate: int | None = None


def peer_outcome(exc: BaseException) -> str:
    """What a failed candidate says about its peer (for peer reputation)."""
    kind = getattr(exc, "kind", "transfer")
    if kind in ("fake", "mismatch"):
        return kind
    text = str(exc).lower()
    if any(w in text for w in ("size mismatch", "not found in staging", "cannot read", "not a readable")):
        return "corrupt"
    return "transfer"


def manual_results(track: Track, responses: list[dict[str, Any]], cfg: MatchConfig) -> list[dict[str, Any]]:
        """Every file of a search for the manual picker: the ones the rules
        accept first (best score), then the rest with the reason."""
        from plsync.resolve.scoring import Rejection, evaluate, file_candidate

        rows = []
        for resp in responses:
            for f in resp.get("files") or []:
                got = evaluate(track, resp, f, cfg)
                c = got if not isinstance(got, Rejection) else file_candidate(resp, f)
                folder, name = split_remote_path(c.filename)
                rows.append({"username": c.username, "filename": c.filename, "folder": folder, "name": name,
                             "size": c.size, "ext": c.extension, "bitrate": c.bitrate, "bit_depth": c.bit_depth,
                             "sample_rate": c.sample_rate, "length_s": c.length_s, "free_slot": c.free_slot,
                             "queue": c.queue_length, "speed": c.upload_speed,
                             "ok": not isinstance(got, Rejection), "score": round(c.score, 1),
                             "reason": got.reason if isinstance(got, Rejection) else None})
        rows.sort(key=lambda r: (not r["ok"], -r["score"], not r["free_slot"], r["queue"], -r["speed"]))
        return rows


def count_unread(data: Any) -> int:
    """Unread messages in slskd's /conversations answer (a list of chats, each
    with ``unAcknowledgedMessageCount`` or at least ``hasUnAcknowledgedMessages``)."""
    if isinstance(data, dict):
        data = data.get("conversations") or list(data.values())
    n = 0
    for c in data if isinstance(data, list) else []:
        if not isinstance(c, dict):
            continue
        count = c.get("unAcknowledgedMessageCount")
        if isinstance(count, int):
            n += max(0, count)
        elif c.get("hasUnAcknowledgedMessages"):
            n += 1
        elif isinstance(c.get("messages"), list):
            n += sum(1 for m in c["messages"] if isinstance(m, dict) and m.get("acknowledged") is False
                     and m.get("direction", "In") == "In")
    return n


def summarise_shares(data: Any) -> dict[str, int]:
    """Sum "directories" and "files" over every share slskd lists, skipping
    excluded ones (the response shape differs between slskd versions)."""
    dirs = files = 0

    def walk(x: Any) -> None:
        nonlocal dirs, files
        if isinstance(x, dict):
            if x.get("isExcluded"):
                return
            if isinstance(x.get("files"), int) or isinstance(x.get("directories"), int):
                dirs += int(x.get("directories") or 0)
                files += int(x.get("files") or 0)
                return
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(data)
    return {"directories": dirs, "files": files}


def flac_md5(path: Path) -> str | None:
    """The MD5 of a FLAC file's decoded audio (from its STREAMINFO). Retagging
    or embedding a cover doesn't change it, so it identifies the same rip."""
    if path.suffix.lower() != ".flac":
        return None
    try:
        sig = FLAC(path).info.md5_signature
    except Exception:  # noqa: BLE001 - unreadable: just not comparable
        return None
    return f"{sig:032x}" if sig else None


def inspect_audio(path: Path) -> AudioInfo:
    try:
        audio = mutagen.File(path)
    except mutagen.MutagenError as exc:
        raise CandidateFailed(f"mutagen cannot read file: {exc}") from exc
    if isinstance(audio, FLAC):
        return AudioInfo(
            "flac", float(audio.info.length), None, False,
            int(audio.info.bits_per_sample or 0) or None,
            int(audio.info.sample_rate or 0) or None,
        )
    if isinstance(audio, MP3):
        vbr = audio.info.bitrate_mode in (BitrateMode.VBR, BitrateMode.ABR)
        return AudioInfo("mp3", float(audio.info.length), int(audio.info.bitrate // 1000), vbr)
    if isinstance(audio, WAVE):
        return AudioInfo("wav", float(audio.info.length), None, False,
                         int(audio.info.bits_per_sample or 0) or None, int(audio.info.sample_rate or 0) or None)
    raise CandidateFailed("file is not a readable FLAC, WAV or MP3")


def check_audio(info: AudioInfo, track: Track, cfg: MatchConfig) -> None:
    """Raise CandidateMismatch if the decoded file does not match expectations."""
    if info.fmt not in cfg.allowed_formats:
        raise CandidateMismatch(f"decoded format {info.fmt} not allowed")
    expected = track.duration_ms / 1000
    delta = abs(info.length_s - expected)
    if delta > cfg.duration_tolerance_s:
        raise CandidateMismatch(
            f"decoded length {info.length_s:.1f}s vs expected {expected:.1f}s "
            f"(tolerance {cfg.duration_tolerance_s}s)",
            holdable=delta <= HOLD_MAX_DELTA_S,
        )
    if info.fmt in ("flac", "wav"):
        if info.bit_depth is not None and info.bit_depth < cfg.min_bit_depth:
            raise CandidateMismatch(f"decoded {info.bit_depth}-bit < {cfg.min_bit_depth}-bit")
        if info.sample_rate is not None and info.sample_rate < cfg.min_sample_rate:
            raise CandidateMismatch(f"decoded {info.sample_rate} Hz < {cfg.min_sample_rate} Hz")
    if info.fmt == "mp3" and info.bitrate_kbps is not None:
        floor = cfg.min_vbr_bitrate_kbps if info.vbr else cfg.min_mp3_bitrate_kbps
        if info.bitrate_kbps < floor:
            raise CandidateMismatch(f"decoded bitrate {info.bitrate_kbps} kbps < {floor}")


def expected_download_path(staging: Path, remote_filename: str) -> Path:
    parent, basename = split_remote_path(remote_filename)
    return staging / parent / basename if parent else staging / basename


def locate_download(staging: Path, remote_filename: str, size: int) -> Path | None:
    """Find the file slskd wrote for ``remote_filename``.

    slskd saves to ``<downloads>/<remote parent dir>/<basename>`` and may add a
    suffix when the name is taken, so we fall back to a size-checked search.
    """
    _, basename = split_remote_path(remote_filename)
    expected = expected_download_path(staging, remote_filename)
    if expected.is_file() and expected.stat().st_size == size:
        return expected
    stem, _, suffix = basename.rpartition(".")
    pattern = f"{glob.escape(stem)}*.{glob.escape(suffix)}" if stem else glob.escape(basename)
    matches = [
        p for p in staging.rglob(pattern)
        if p.is_file() and p.stat().st_size == size
    ]
    if not matches:
        return None
    return max(matches, key=lambda p: p.stat().st_mtime)


def _remove_file(path: Path | None, staging: Path) -> None:
    if path is None:
        return
    path.unlink(missing_ok=True)
    parent = path.parent
    try:
        if parent != staging and parent.is_relative_to(staging) and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass


# --------------------------------------------------------------------------
# Resolver
# --------------------------------------------------------------------------


@dataclass
class ResolvedFile:
    path: Path
    candidate: Candidate
    audio: AudioInfo
    spectrum: Any = None  # plsync.audio.verify.Spectrum, for lossless files


@dataclass
class HeldFile:
    path: Path
    candidate: Candidate
    audio: AudioInfo
    reason: str


StatusCallback = Callable[[str, str | None], None]
# Structured progress for the UI (search counts, transfer %, speed...). Optional;
# set ``Resolver.on_event`` to receive dicts with a "type" key.
EventCallback = Callable[[dict[str, Any]], None]


def candidate_quality(c: Candidate) -> str:
    """What the peer advertises, e.g. "flac 24-bit/96 kHz" or "mp3 320 kbps"."""
    if c.extension in ("flac", "wav") and c.bit_depth and c.sample_rate:
        return f"{c.extension} {c.bit_depth}-bit/{c.sample_rate / 1000:g} kHz"
    if c.bitrate:
        return f"{c.extension} {c.bitrate} kbps{' VBR' if c.is_vbr else ''}"
    return c.extension


class Resolver:
    def __init__(
        self,
        api: SlskdApi,
        slskd_cfg: SlskdConfig,
        match_cfg: MatchConfig,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        limiter: SearchLimiter | None = None,
    ) -> None:
        self.api = api
        self.cfg = slskd_cfg
        self.match = match_cfg
        self._sleep = sleep
        self._clock = clock
        # Shared by every resolver of the process (main.py); None = no pacing (tests).
        self.limiter = limiter
        if limiter is not None:
            limiter.configure(max_searches=slskd_cfg.searches_per_window, window_s=slskd_cfg.search_window_s,
                              min_gap_s=slskd_cfg.search_gap_s)
        self.on_event: EventCallback | None = None
        # 0 = run, 1 = stop after the current download (no new query or file),
        # 2 = stop now (cancel the transfer). Set by the sync manager.
        self.stop_level: Callable[[], int] | None = None
        # peer reputation (set by the sync manager): username -> stats, and a recorder
        self.peer_info: Callable[[], dict[str, dict[str, Any]]] | None = None
        self.on_peer: Callable[[str, str], None] | None = None

    def _stopping(self, level: int = 1) -> bool:
        return self.stop_level is not None and self.stop_level() >= level

    def _emit(self, **event: Any) -> None:
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception:  # noqa: BLE001 - progress reporting must never break a download
                log.debug("progress event handler failed", exc_info=True)

    # -- search -------------------------------------------------------------

    def search(self, text: str) -> list[dict[str, Any]]:
        if self.limiter is not None:
            try:
                self.limiter.acquire(stop=lambda: self._stopping(),
                                     on_wait=lambda s: self._emit(type="pacing", seconds=round(s)))
            except PacingStopped as exc:
                raise ResolveError("the sync was stopped", kind="cancelled") from exc
        search_id = self.api.start_search(text)
        deadline = self._clock() + self.cfg.search_timeout_s + 15
        try:
            while True:
                state = self.api.get_search(search_id)
                if state.get("isComplete") or str(state.get("state", "")).startswith("Completed"):
                    break
                if self._clock() > deadline:
                    log.warning("search %r did not complete in time; using partial results", text)
                    break
                self._sleep(self.cfg.search_poll_interval_s)
            return self.api.get_responses(search_id)
        finally:
            self.api.delete_search(search_id)

    def find_candidates(
        self,
        track: Track,
        *,
        match: MatchConfig | None = None,
        variants: bool = False,
        exclude: set[tuple[str, str]] | frozenset[tuple[str, str]] = frozenset(),
        on_query: Callable[[str], None] | None = None,
        aliases: tuple[Track, ...] | list[Track] = (),
    ) -> list[Candidate]:
        match = match or self.match
        mine = [q for a in aliases for q in build_queries(a)[:2]]  # the user's own names first
        queries = list(dict.fromkeys(mine + build_queries(track) + (variant_queries(track) if variants else [])))
        # Be kind to the network: a song that finds nothing stops after a few
        # phrasings (the user's own names always count) and is tried again later.
        cap = max(len(dict.fromkeys(mine)), int(self.cfg.queries_per_song or 0))
        if cap > 0:
            queries = queries[:cap]
        for i, query in enumerate(queries):
            if i and self._stopping():
                raise ResolveError("the sync was stopped", kind="cancelled")
            if on_query:
                on_query(query)
            self._emit(type="search", query=query, index=i + 1, of=len(queries))
            responses = self.search(query)
            ranked, rejected = rank_candidates(track, responses, match, aliases)
            ranked = [c for c in ranked if (c.username, c.filename) not in exclude
                      and ("*", f"size:{c.size}") not in exclude]
            ranked = self._apply_reputation(ranked)
            files = sum(len(r.get("files") or []) for r in responses)
            self._emit(type="search_result", query=query, index=i + 1, of=len(queries),
                       peers=len(responses), files=files, passed=len(ranked))
            log.info(
                "query %r: %d responses, %d candidates, %d rejected",
                query, len(responses), len(ranked), len(rejected),
            )
            if rejected and log.isEnabledFor(logging.DEBUG):
                for r in rejected[:10]:
                    log.debug("  rejected %s: %s", r.filename, r.reason)
            if ranked:
                return ranked
        return []

    def album_candidates(self, tracks: list[Track], match: MatchConfig | None = None) -> dict[str, Candidate]:
        """Whole-album matching: search "artist album" once and find the one
        peer folder that has the most of these songs (at least 2). Returns the
        file to try first for each song it covers."""
        match = match or self.match
        if len(tracks) < 2:
            return {}
        t0 = tracks[0]
        album = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", t0.album or "").strip()
        if not album:
            return {}
        responses = self.search(f"{t0.primary_artist} {album}")
        best: tuple[tuple[Any, ...], dict[str, Candidate]] | None = None
        for resp in responses:
            folders: dict[str, list[dict[str, Any]]] = {}
            for f in resp.get("files") or []:
                folders.setdefault(split_remote_path(str(f.get("filename", "")))[0], []).append(f)
            for files in folders.values():
                sub = {**resp, "files": files}
                picks: dict[str, Candidate] = {}
                taken: dict[str, str] = {}
                for t in tracks:
                    ranked, _ = rank_candidates(t, [sub], match)
                    ranked = [c for c in self._apply_reputation(ranked) if c.filename not in taken]
                    if ranked:
                        picks[t.spotify_id] = ranked[0]
                        taken[ranked[0].filename] = t.spotify_id
                if len(picks) >= 2:
                    key = (len(picks), bool(resp.get("hasFreeUploadSlot")), int(resp.get("uploadSpeed") or 0))
                    if best is None or key > best[0]:
                        best = (key, picks)
        return best[1] if best else {}

    def _apply_reputation(self, ranked: list[Candidate]) -> list[Candidate]:
        """Skip peers cooling off after failures in a row; lower the score of
        peers that failed before."""
        if self.peer_info is None or not ranked:
            return ranked
        try:
            peers = self.peer_info()
        except Exception:  # noqa: BLE001 - reputation is optional
            return ranked
        now = datetime.now(UTC).isoformat(timespec="seconds")
        out = []
        for c in ranked:
            st = peers.get(c.username)
            if st and st.get("cooldown_until") and st["cooldown_until"] > now:
                continue
            pen = peer_penalty(st)
            out.append(replace(c, score=c.score - pen, notes=[*c.notes, f"peer failed before (-{pen:.0f})"]) if pen else c)
        return sorted(out, key=lambda c: (-c.score, c.username, c.filename))

    def _peer(self, username: str, outcome: str) -> None:
        if self.on_peer is not None:
            try:
                self.on_peer(username, outcome)
            except Exception:  # noqa: BLE001
                log.debug("peer stats failed", exc_info=True)

    # -- download -----------------------------------------------------------

    def _clear_old_transfers(self, username: str, filename: str) -> None:
        for t in self.api.user_downloads(username):
            if t.get("filename") == filename and t.get("id"):
                self.api.cancel(username, str(t["id"]), remove=True)

    def wait_for_transfer(self, cand: Candidate) -> dict[str, Any]:
        start = self._clock()
        last_progress = start
        last_bytes = -1
        while True:
            now = self._clock()
            transfer = find_transfer(self.api.user_downloads(cand.username), cand.filename)
            if transfer is None:
                if now - start > 60:
                    raise CandidateFailed("transfer never appeared in slskd")
            else:
                state = str(transfer.get("state", ""))
                if is_terminal(state):
                    return transfer
                if self._stopping(2):
                    self.api.cancel(cand.username, str(transfer.get("id")), remove=True)
                    raise CandidateFailed("stopped: plsync is shutting down")
                transferred = int(transfer.get("bytesTransferred", 0) or 0)
                speed = float(transfer.get("averageSpeed") or 0)
                remaining = transfer.get("bytesRemaining")
                if not isinstance(remaining, (int, float)):
                    remaining = max(0, cand.size - transferred)
                # slskd 0.25.1 gives no "time left"; it is computed here.
                self._emit(type="transfer", state=state, bytes=transferred, size=cand.size,
                           percent=round(100 * transferred / cand.size, 1) if cand.size else 0.0,
                           speed=round(speed), eta_s=round(remaining / speed) if speed > 0 else None,
                           queue=transfer.get("placeInQueue"), peer=cand.username)
                if transferred != last_bytes:
                    last_bytes = transferred
                    last_progress = now
                queued = state.startswith("Queued") or state.startswith("Requested")
                if queued and now - start > self.cfg.queue_timeout_s:
                    self.api.cancel(cand.username, str(transfer.get("id")), remove=True)
                    raise CandidateFailed(f"still queued after {self.cfg.queue_timeout_s}s")
                if not queued and now - last_progress > self.cfg.stall_timeout_s:
                    self.api.cancel(cand.username, str(transfer.get("id")), remove=True)
                    raise CandidateFailed(f"stalled for {self.cfg.stall_timeout_s}s")
            if now - start > self.cfg.download_timeout_s:
                if transfer is not None:
                    self.api.cancel(cand.username, str(transfer.get("id")), remove=True)
                raise CandidateFailed(f"download exceeded {self.cfg.download_timeout_s}s")
            self._sleep(self.cfg.transfer_poll_interval_s)

    def download_and_validate(
        self,
        track: Track,
        cand: Candidate,
        *,
        match: MatchConfig | None = None,
        hold_dir: Path | None = None,
        reject_md5: frozenset[str] | set[str] = frozenset(),
        fake_mode: str | None = None,
    ) -> ResolvedFile:
        match = match or self.match
        self._clear_old_transfers(cand.username, cand.filename)
        self.api.enqueue(cand.username, cand.filename, cand.size)
        transfer = self.wait_for_transfer(cand)
        state = str(transfer.get("state", ""))
        transfer_id = str(transfer.get("id", ""))
        local: Path | None = None
        try:
            if not is_succeeded(state):
                raise CandidateFailed(f"transfer ended as {state!r}")
            t_size = int(transfer.get("size", -1) or -1)
            t_bytes = int(transfer.get("bytesTransferred", -1) or -1)
            if t_size != cand.size or t_bytes != cand.size:
                raise CandidateFailed(
                    f"size mismatch: advertised {cand.size}, transfer size {t_size}, "
                    f"transferred {t_bytes}"
                )
            local = locate_download(self.cfg.staging_dir, cand.filename, cand.size)
            if local is None:
                raise CandidateFailed("completed file not found in staging dir with expected size")
            info = inspect_audio(local)
            if reject_md5 and flac_md5(local) in reject_md5:
                raise CandidateFailed("same audio as the file you asked to replace")
            try:
                check_audio(info, track, match)
            except CandidateMismatch as exc:
                if exc.holdable and hold_dir is not None:
                    # Keep it out of the way for the user to listen to and judge.
                    hold_dir.mkdir(parents=True, exist_ok=True)
                    kept = hold_dir / f"{track.spotify_id}{local.suffix.lower()}"
                    shutil.move(str(local), kept)
                    _remove_file(local, self.cfg.staging_dir)
                    exc.held = HeldFile(kept, cand, info, str(exc))  # type: ignore[attr-defined]
                    local = None
                raise
            spectrum = None
            mode = fake_mode or match.fake_check
            if mode != "off" and info.fmt in ("flac", "wav"):
                from plsync.audio.verify import check_spectrum

                spectrum = check_spectrum(local, info.length_s)
                if spectrum.verdict == "lossy" and mode == "reject":
                    raise CandidateFake(f"looks like a lossy file converted to {info.fmt.upper()}: {spectrum.detail}")
            return ResolvedFile(path=local, candidate=cand, audio=info, spectrum=spectrum)
        except CandidateFailed as exc:
            # Remove whatever this transfer left behind: the validated-size
            # match and the expected path (which may hold a truncated file).
            # A held file has already been moved out of staging.
            if local is None and getattr(exc, "held", None) is None:
                local = locate_download(self.cfg.staging_dir, cand.filename, cand.size)
            _remove_file(local, self.cfg.staging_dir)
            _remove_file(expected_download_path(self.cfg.staging_dir, cand.filename), self.cfg.staging_dir)
            raise
        finally:
            if transfer_id:
                self.api.cancel(cand.username, transfer_id, remove=True)

    def resolve(
        self,
        track: Track,
        on_status: StatusCallback | None = None,
        *,
        match: MatchConfig | None = None,
        variants: bool = False,
        hold_dir: Path | None = None,
        exclude: set[tuple[str, str]] | frozenset[tuple[str, str]] = frozenset(),
        aliases: tuple[Track, ...] | list[Track] = (),
        prefer: tuple[Candidate, ...] | list[Candidate] = (),
    ) -> ResolvedFile:
        """Search, download and validate. ``prefer`` are files to try before
        searching (whole-album matching found them in one peer's folder). ``match`` overrides the rules (the
        last-resort fallback), ``variants`` adds spelling/transliteration
        queries, ``hold_dir`` keeps the first near-miss file for review, and
        ``exclude`` skips files the user already rejected."""
        notify = on_status or (lambda _s, _m: None)
        for cand in prefer:
            if (cand.username, cand.filename) in exclude:
                continue
            notify("downloading", f"{cand.username}: {cand.filename} (from the album folder)")
            try:
                got = self.download_and_validate(track, cand, match=match)
                self._peer(cand.username, "ok")
                return got
            except (CandidateFailed, httpx.HTTPError) as exc:
                log.info("album folder file %s from %s rejected: %s", cand.filename, cand.username, exc)
                if not str(exc).startswith(("stopped", "same audio as")):
                    self._peer(cand.username, peer_outcome(exc))
        notify("searching", None)
        candidates = self.find_candidates(
            track, match=match, variants=variants, exclude=exclude, aliases=aliases,
            on_query=lambda q: notify("searching", f"query: {q}"))
        md5s = frozenset(f[4:] for u, f in exclude if u == "*" and f.startswith("md5:"))
        # last resort (relaxed rules): a file made from MP3 is kept as lower quality;
        # fast rules (fake_check "off") skip the spectrum check altogether
        fake_mode = None if match is None or match is self.match else (
            "keep" if self.match.fake_check != "off" and match.fake_check != "off" else "off")
        if not candidates:
            raise ResolveError("no acceptable search results", kind="not_found")
        errors: list[str] = []
        mismatched = False
        held: HeldFile | None = None
        tries = candidates[: self.cfg.max_candidates]
        for k, cand in enumerate(tries):
            if k and self._stopping():
                raise ResolveError("the sync was stopped", kind="cancelled", held=held)
            notify("downloading", f"{cand.username}: {cand.filename}")
            self._emit(type="candidate", peer=cand.username, file=split_remote_path(cand.filename)[1],
                       size=cand.size, quality=candidate_quality(cand), attempt=k + 1, of=len(tries),
                       queue_length=cand.queue_length, free_slot=cand.free_slot)
            log.info("trying %s from %s (score %.1f)", cand.filename, cand.username, cand.score)
            try:
                got = self.download_and_validate(
                    track, cand, match=match, hold_dir=hold_dir if held is None else None, reject_md5=md5s,
                    fake_mode=fake_mode)
                self._peer(cand.username, "ok")
                return got
            except (CandidateFailed, httpx.HTTPError) as exc:
                log.warning("candidate %s from %s rejected: %s", cand.filename, cand.username, exc)
                if not str(exc).startswith(("stopped", "same audio as")):
                    self._peer(cand.username, peer_outcome(exc))
                errors.append(f"{cand.username}: {exc}")
                mismatched = mismatched or getattr(exc, "kind", "") == "mismatch"
                held = held or getattr(exc, "held", None)
        raise ResolveError("all candidates failed: " + " | ".join(errors[-3:]),
                           kind="mismatch" if mismatched else "transfer", held=held)
