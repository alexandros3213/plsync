"""Fit synced lyrics (LRC) to the actual audio file.

Lyrics on LRCLIB are timed against some release of the song; the file may be
a different master, start with a little more silence, or run a touch faster.
The model is ``audio_time = shift + stretch * lyrics_time``.

1. Start from the length ratio: stretch0 = file length / lyrics length.
2. Onset curve: how suddenly the vocal band (200-4000 Hz) gets louder,
   frame by frame (spectral flux of the log magnitude).
3. Try every stretch in stretch0 x [0.97, 1.03] and every shift in +-5 s
   (coarse, then fine around the best) and score how well the line starts
   land on onsets.
4. Confidence = the best score divided by the median score of all tries: a
   real fit stands far above the typical (wrong) one.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

BAND_HZ = (200.0, 4000.0)


@dataclass(frozen=True)
class Fit:
    shift: float        # seconds added to every line
    stretch: float      # lyrics time is multiplied by this
    confidence: float   # best score / median score (about 1 = no evidence)
    score: float


def onset_curve(samples: np.ndarray, rate: int) -> tuple[np.ndarray, float, float]:
    """Vocal-band onset strength per frame (0..1), the frame period and the
    time of frame 0 (its centre), in seconds."""
    x = np.asarray(samples, dtype=np.float32)
    frame = 1 << int(round(np.log2(rate * 0.093)))  # ~93 ms window
    hop = frame // 4
    if len(x) < frame * 2:
        return np.zeros(1, dtype=np.float32), hop / rate, frame / 2 / rate
    n = 1 + (len(x) - frame) // hop
    window = np.hanning(frame).astype(np.float32)
    freqs = np.fft.rfftfreq(frame, 1.0 / rate)
    band = (freqs >= BAND_HZ[0]) & (freqs <= BAND_HZ[1])
    env = np.empty(n, dtype=np.float32)
    prev = None
    step = 2048  # frames per block: bounded memory for long songs
    for start in range(0, n, step):
        idx = np.arange(start, min(n, start + step))
        frames = x[idx[:, None] * hop + np.arange(frame)[None, :]] * window
        mag = np.log1p(100.0 * np.abs(np.fft.rfft(frames, axis=1)[:, band]))
        if prev is not None:
            mag_prev = np.vstack([prev[None, :], mag[:-1]])
        else:
            mag_prev = np.vstack([mag[:1], mag[:-1]])
        env[idx] = np.clip(mag - mag_prev, 0, None).sum(axis=1)
        prev = mag[-1]
    # Normalise: remove the slow loudness trend, scale to 0..1.
    k = max(1, int(round(1.0 / (hop / rate))))  # ~1 s moving average
    trend = np.convolve(env, np.ones(k, dtype=np.float32) / k, mode="same")
    env = np.clip(env - trend, 0, None)
    top = float(np.percentile(env, 99.5)) or 1.0
    env = np.clip(env / top, 0, 1)
    # Tolerate ~+-35 ms: each frame takes the best of its neighbours.
    padded = np.pad(env, 1)
    env = np.maximum(np.maximum(padded[:-2], padded[1:-1]), padded[2:])
    return env.astype(np.float32), hop / rate, frame / 2 / rate


def _scores(env: np.ndarray, dt: float, t0: float, times: np.ndarray, stretches: np.ndarray,
            shifts: np.ndarray) -> np.ndarray:
    """Mean onset strength at the line starts, for every (shift, stretch)."""
    out = np.empty((len(shifts), len(stretches)), dtype=np.float32)
    for j, s in enumerate(stretches):
        idx = np.rint((shifts[:, None] + s * times[None, :] - t0) / dt).astype(np.int64)
        valid = (idx >= 0) & (idx < len(env))
        vals = np.where(valid, env[np.clip(idx, 0, len(env) - 1)], 0.0)
        out[:, j] = vals.mean(axis=1)
    return out


def fit(samples: np.ndarray, rate: int, line_times: list[float], stretch0: float = 1.0,
        max_shift: float = 5.0, max_stretch: float = 0.03) -> Fit | None:
    """The best (shift, stretch) for these line start times, or None when
    there is too little to go on (fewer than 4 timed lines)."""
    times = np.asarray(sorted(t for t in line_times if t >= 0), dtype=np.float64)
    if len(times) < 4:
        return None
    env, dt, t0 = onset_curve(samples, rate)
    if len(env) < 10 or not env.any():
        return None
    stretches = stretch0 * (1.0 + np.arange(-max_stretch, max_stretch + 1e-9, 0.0025))
    shifts = np.arange(-max_shift, max_shift + 1e-9, 0.05)
    coarse = _scores(env, dt, t0, times, stretches, shifts)
    i, j = np.unravel_index(int(np.argmax(coarse)), coarse.shape)
    median = float(np.median(coarse))
    fine_st = stretches[j] + stretch0 * np.arange(-0.003, 0.003 + 1e-9, 0.0005)
    fine_sh = shifts[i] + np.arange(-0.1, 0.1 + 1e-9, 0.01)
    fine = _scores(env, dt, t0, times, fine_st, fine_sh)
    fi, fj = np.unravel_index(int(np.argmax(fine)), fine.shape)
    best = float(fine[fi, fj])
    return Fit(shift=round(float(fine_sh[fi]), 3), stretch=round(float(fine_st[fj]), 5),
               confidence=round(best / max(median, 1e-6), 2), score=round(best, 4))
