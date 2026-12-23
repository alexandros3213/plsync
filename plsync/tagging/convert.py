"""WAV → FLAC, losslessly.

WAV files carry no reliable tags or covers in Navidrome and are about twice the
size of FLAC with identical audio, so every WAV that plsync installs is
converted first. The ``flac`` encoder (installed in the Docker image) is used
with ``--verify`` (it decodes the result and compares it with the input);
``ffmpeg`` is the fallback. The converted file must have the same sample count
and format as the WAV, or the WAV is kept and the conversion reported as failed.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

from mutagen.flac import FLAC
from mutagen.wave import WAVE

log = logging.getLogger(__name__)


class ConversionError(RuntimeError):
    pass


def is_wav(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            head = f.read(12)
    except OSError:
        return False
    return head[:4] in (b"RIFF", b"RF64") and head[8:12] == b"WAVE"


def _encoder() -> list[str] | None:
    if shutil.which("flac"):
        return ["flac", "--best", "--verify", "--silent", "--force"]
    if shutil.which("ffmpeg"):
        return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    return None


def wav_to_flac(src: Path, *, timeout_s: float = 600) -> Path:
    """Convert ``src`` (a WAV) to ``<same name>.flac`` next to it and delete the
    WAV. Raises ConversionError and leaves the WAV in place on any problem."""
    enc = _encoder()
    if enc is None:
        raise ConversionError("no FLAC encoder installed (needs 'flac' or 'ffmpeg')")
    wav = WAVE(src).info
    dest = src.with_suffix(".flac")
    tmp = src.with_name(f".{src.stem}.converting.flac")
    if enc[0] == "flac":
        cmd = [*enc, "-o", str(tmp), str(src)]
    else:
        cmd = [*enc, "-i", str(src), "-map", "0:a:0", "-c:a", "flac", "-compression_level", "8", str(tmp)]
    try:
        done = subprocess.run(cmd, capture_output=True, timeout=timeout_s, check=False)
        if done.returncode != 0:
            raise ConversionError(f"{enc[0]} failed: {done.stderr.decode(errors='replace').strip()[:300]}")
        out = FLAC(tmp).info
        expected = round(wav.length * wav.sample_rate)
        if (out.sample_rate != wav.sample_rate or out.channels != wav.channels
                or abs(out.total_samples - expected) > 1):
            raise ConversionError(
                f"converted file differs from the WAV ({out.total_samples} vs {expected} samples, "
                f"{out.sample_rate} vs {wav.sample_rate} Hz)")
        tmp.replace(dest)
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise ConversionError(f"conversion failed: {exc}") from exc
    finally:
        tmp.unlink(missing_ok=True)
    src.unlink(missing_ok=True)
    log.info("converted %s to FLAC (%d-bit/%g kHz)", src.name, wav.bits_per_sample, wav.sample_rate / 1000)
    return dest
