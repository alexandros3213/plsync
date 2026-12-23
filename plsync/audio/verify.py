"""Is this lossless file really lossless? And is it the right recording?

* **Spectrum check** (fake-FLAC detection): an MP3 converted to FLAC keeps the
  MP3's low-pass filter: the sound stops at a hard "shelf" around 16 kHz
  (128 kbps), 19 kHz or 20 kHz (320 kbps), with almost nothing above. A real CD
  rip has content (or at least noise) up to about 22 kHz. A "hi-res" file made
  from a CD stops at 22 kHz. Old or quiet recordings can be dull above 16 kHz
  too, so only a *steep* drop counts, not a gentle slope.
* **AcoustID** (``fpcalc`` + the AcoustID web service): the audio fingerprint
  says which MusicBrainz recording a file is, so a re-recording with the same
  title and length is caught.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

log = logging.getLogger(__name__)

SLICE_S = 30.0
FFT = 4096


@dataclass(frozen=True)
class Spectrum:
    verdict: str          # ok | lossy | upsampled | unknown
    cutoff_hz: int | None
    detail: str

    @property
    def label(self) -> str:
        if self.verdict == "lossy":
            return f"made from a lossy file (sound stops at {self.cutoff_hz / 1000:.1f} kHz)"
        if self.verdict == "upsampled":
            return f"upsampled from CD quality (nothing above {self.cutoff_hz / 1000:.1f} kHz)"
        return ""


# ---------------------------------------------------------------- decoding

def _decoder() -> str | None:
    return "flac" if shutil.which("flac") else "ffmpeg" if shutil.which("ffmpeg") else None


def decode_slice(path: Path, length_s: float, seconds: float = SLICE_S) -> tuple[Any, int] | None:
    """Mono float samples from the middle of the file, and the sample rate.
    None when no decoder is installed or the file can't be read."""
    start = max(0.0, length_s / 2 - seconds / 2)
    tool = _decoder()
    suffix = path.suffix.lower()
    try:
        if suffix == ".wav":
            with wave.open(str(path)) as w:
                rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
                w.setpos(min(int(start * rate), max(0, w.getnframes() - 1)))
                frames = w.readframes(int(seconds * rate))
        elif tool == "flac" and suffix == ".flac":
            from mutagen.flac import FLAC

            si = FLAC(path).info
            rate, ch, width = si.sample_rate, si.channels, si.bits_per_sample // 8
            total = int(si.total_samples or 0)
            first = int(start * rate)
            last = min(total, first + int(seconds * rate))
            if si.bits_per_sample % 8 or last <= first + FFT:
                return None
            # raw little-endian PCM (no WAV header to parse) between two sample
            # counts: the --skip/--until form every flac version understands
            frames = subprocess.run(
                ["flac", "-d", "-c", "-s", "--force-raw-format", "--endian=little", "--sign=signed",
                 f"--skip={first}", f"--until={last}", str(path)],
                capture_output=True, timeout=120, check=True).stdout
        elif tool == "ffmpeg":
            raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.2f}", "-t", f"{seconds:.2f}", "-i", str(path),
                                  "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "1", "-"],
                                 capture_output=True, timeout=120, check=True).stdout
            rate = _probe_rate(path)
            if rate is None:
                return None
            frames, ch, width = raw, 1, 2
        else:
            return None
    except Exception as exc:  # noqa: BLE001 - decoder or tag reader failed: just "unknown"
        log.info("could not decode %s for the spectrum check: %s", path.name, exc)
        return None
    return _to_mono(frames, ch, width), rate


def _probe_rate(path: Path) -> int | None:
    try:
        from mutagen import File

        f = File(path)
        return int(f.info.sample_rate) if f is not None else None
    except Exception:  # noqa: BLE001
        return None


def _to_mono(frames: bytes, ch: int, width: int) -> Any:
    import numpy as np

    if width not in (2, 3, 4) or not frames:
        return None
    usable = len(frames) - len(frames) % (width * ch)
    frames = frames[:usable]
    if width == 3:  # 24-bit little endian -> int32
        b = np.frombuffer(frames, dtype=np.uint8).reshape(-1, 3)
        ints = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        ints = np.where(ints & 0x800000, ints - 0x1000000, ints)
        data = ints.astype(np.float32) / 2 ** 23
    else:
        data = np.frombuffer(frames, dtype=np.int16 if width == 2 else np.int32).astype(np.float32)
        data /= 2 ** (8 * width - 1)
    return data.reshape(-1, ch).mean(axis=1) if ch > 1 else data


# ---------------------------------------------------------------- the spectrum

def analyse(samples: Any, rate: int) -> Spectrum:
    """Find where the sound stops and how steeply."""
    import numpy as np

    if samples is None or len(samples) < FFT * 8:
        return Spectrum("unknown", None, "too short to check")
    win = np.hanning(FFT).astype(np.float32)
    hop = FFT // 2
    n = (len(samples) - FFT) // hop
    acc = np.zeros(FFT // 2 + 1)
    loud = 0
    for i in range(n):
        frame = samples[i * hop:i * hop + FFT]
        if float(np.abs(frame).max()) < 1e-3:  # skip silence
            continue
        acc += np.abs(np.fft.rfft(frame * win)) ** 2
        loud += 1
    if loud < 8:
        return Spectrum("unknown", None, "too quiet to check")
    db = 10 * np.log10(acc / loud + 1e-20)
    freqs = np.fft.rfftfreq(FFT, 1 / rate)
    k = max(1, int(round(150 / (rate / FFT))))  # ~150 Hz smoothing
    smooth = np.convolve(db, np.ones(k) / k, mode="same")
    band = (freqs > 2000) & (freqs < 8000)
    ref = float(np.median(smooth[band]))
    # the highest frequency still within 45 dB of the 2-8 kHz level
    above = np.where((smooth > ref - 45) & (freqs > 4000))[0]
    if not len(above):
        return Spectrum("unknown", None, "no high frequencies at all")
    fc = float(freqs[above[-1]])
    nyq = rate / 2

    def level(lo: float, hi: float) -> float:
        m = (freqs >= lo) & (freqs <= hi)
        return float(np.mean(smooth[m])) if m.any() else float(smooth[-1])

    drop = level(fc - 1200, fc - 300) - level(fc + 300, min(fc + 1500, nyq))
    steep = drop >= 25 and fc + 1500 < nyq
    detail = f"content up to {fc / 1000:.1f} kHz, drop {drop:.0f} dB"
    if steep and fc <= 20600:
        return Spectrum("lossy", int(fc), detail)
    if steep and rate >= 88200 and fc <= 22600:
        return Spectrum("upsampled", int(fc), detail)
    return Spectrum("ok", int(fc), detail)


def check_spectrum(path: Path, length_s: float) -> Spectrum:
    got = decode_slice(path, length_s)
    if got is None:
        return Spectrum("unknown", None, "no decoder for the spectrum check")
    return analyse(*got)


# ---------------------------------------------------------------- AcoustID

ACOUSTID_URL = "https://api.acoustid.org/v2/lookup"


def fingerprint(path: Path) -> tuple[int, str] | None:
    if not shutil.which("fpcalc"):
        return None
    try:
        out = subprocess.run(["fpcalc", "-json", str(path)], capture_output=True, timeout=120, check=True).stdout
        data = json.loads(out)
        return int(round(float(data["duration"]))), str(data["fingerprint"])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        log.info("fpcalc failed on %s: %s", path.name, exc)
        return None


def acoustid_recordings(key: str, duration: int, fp: str, client: httpx.Client | None = None) -> list[tuple[float, set[str]]]:
    """[(score, {recording mbid, ...}), ...]; raises httpx.HTTPError or ValueError."""
    c = client or httpx.Client(timeout=20, headers={"User-Agent": "plsync (self-hosted playlist sync)"})
    try:
        r = c.post(ACOUSTID_URL, data={"client": key, "meta": "recordingids", "duration": str(duration),
                                       "fingerprint": fp, "format": "json"})
        body = r.json()
    finally:
        if client is None:
            c.close()
    if body.get("status") != "ok":
        raise ValueError((body.get("error") or {}).get("message", "AcoustID error"))
    return [(float(res.get("score") or 0), {rec["id"] for rec in res.get("recordings") or [] if rec.get("id")})
            for res in body.get("results") or []]


def check_acoustid(path: Path, recording_id: str | None, key: str | None,
                   client: httpx.Client | None = None) -> tuple[str, str]:
    """("verified" | "different" | "unknown", detail)."""
    if not recording_id or not key:
        return "unknown", "no MusicBrainz recording or AcoustID key"
    got = fingerprint(path)
    if got is None:
        return "unknown", "fpcalc isn't installed"
    try:
        results = acoustid_recordings(key, got[0], got[1], client)
    except (httpx.HTTPError, ValueError) as exc:
        return "unknown", f"AcoustID: {exc}"
    if any(score >= 0.5 and recording_id in recs for score, recs in results):
        return "verified", "the audio fingerprint matches the MusicBrainz recording"
    strong = [recs for score, recs in results if score >= 0.85 and recs]
    if strong:
        return "different", "the audio fingerprint says this is a different recording"
    return "unknown", "AcoustID doesn't know this recording"
