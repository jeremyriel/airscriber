"""Static removal for AM airband audio.

Two steps, both pure numpy/scipy:
  1. declip()  - rebuilds waveform peaks the sound card flattened (radio volume too high) with a cubic fit
                 through the samples either side of each clipped run.
  2. denoise() - spectral gating: the static's spectrum is estimated from the quietest moments of the clip
                 itself (AM static is present the whole time the squelch is open, including the gaps between
                 words), then each time/frequency cell is turned down by how much of it is static. A floor
                 (strength) keeps it from carving holes into the speech, which sounds "underwater" and hurts
                 Whisper more than the static did.
"""
from __future__ import annotations

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.ndimage import uniform_filter
from scipy.signal import fftconvolve, istft, stft

SR = 16000
NPERSEG = 512           # 32 ms frames
NOVERLAP = 384


def declip(audio: np.ndarray, level: float = 0.97, ctx: int = 6, max_run: int = 200) -> np.ndarray:
    """Replace runs of clipped samples (|x| >= level) with a cubic spline through `ctx` good samples on each
    side. Runs longer than max_run (12 ms) are left alone - nothing sensible can be reconstructed there."""
    y = np.asarray(audio, dtype=np.float32).copy()
    clipped = np.abs(y) >= level
    if not clipped.any():
        return y
    edges = np.diff(np.concatenate([[0], clipped.view(np.int8), [0]]))
    starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
    n = len(y)
    for s, e in zip(starts, ends):
        if e - s > max_run or s < ctx or e + ctx > n:
            continue
        xi = np.r_[np.arange(s - ctx, s), np.arange(e, e + ctx)]
        if clipped[xi].any():                    # neighbours clipped too: not enough clean context
            continue
        fit = CubicSpline(xi, y[xi])(np.arange(s, e))
        sign = np.sign(y[s])
        # The true peak was at least as big as the clip level, never smaller, and on the same side.
        y[s:e] = sign * np.maximum(np.abs(fit), np.abs(y[s:e]))
    peak = float(np.max(np.abs(y)))
    return y * (0.95 / peak) if peak > 0.95 else y


def noise_profile(mag: np.ndarray, active: np.ndarray, pct: float = 20.0) -> np.ndarray:
    """Per-frequency static level (RMS): averaged over the quietest `pct`% of the frames where the squelch
    was open - the gaps between words, where only static is left. (A per-bin percentile would underestimate
    it by ~2x, because noise magnitudes are Rayleigh-distributed.)"""
    m = mag[:, active] if active.sum() >= 8 else mag
    e = (m ** 2).sum(0)
    quiet = e <= np.percentile(e, pct)
    if quiet.sum() < 3:
        quiet = e <= np.percentile(e, 50)
    return np.sqrt((m[:, quiet] ** 2).mean(1))


def denoise(audio: np.ndarray, strength: float = 0.7, sr: int = SR, profile_pct: float = 20.0,
            over: float = 1.5) -> np.ndarray:
    """Spectral-subtraction denoise. strength 0..1: 0 = off, 1 = up to -24 dB of static removed per cell.
    `over` > 1 subtracts a little more than the estimated static so residual crackle doesn't 'twinkle'."""
    x = np.asarray(audio, dtype=np.float32)
    if strength <= 0 or len(x) < NPERSEG * 4:
        return x.copy()
    f, _, Z = stft(x, sr, nperseg=NPERSEG, noverlap=NOVERLAP)
    mag = np.abs(Z)
    energy = (mag ** 2).sum(0)
    active = energy > energy.max() * 1e-4         # skip squelch-closed padding (digital silence)
    noise = noise_profile(mag, active, profile_pct)[:, None]
    # Wiener-style gain from the a-posteriori SNR, smoothed over 3 bins x 5 frames to avoid musical noise.
    snr = np.maximum(mag ** 2 - (over * noise) ** 2, 0) / np.maximum(mag ** 2, 1e-12)
    gain = np.sqrt(uniform_filter(snr, size=(3, 5), mode="nearest"))
    floor = 10 ** (-24 * strength / 20)
    gain = np.maximum(gain, floor)
    # Outside the radio's audio passband there is only static: always take it down to the floor.
    gain[(f < 200) | (f > 3800)] = floor
    _, y = istft(Z * gain, sr, nperseg=NPERSEG, noverlap=NOVERLAP)
    y = y[: len(x)].astype(np.float32)
    if len(y) < len(x):
        y = np.pad(y, (0, len(x) - len(y)))
    peak = float(np.max(np.abs(y)))
    return y * (0.9 / peak) if peak > 1e-4 else y


def _gate_filter(n_freq: int, n_time: int) -> np.ndarray:
    f = np.concatenate([np.linspace(0, 1, n_freq + 1, endpoint=False), np.linspace(1, 0, n_freq + 2)])[1:-1]
    t = np.concatenate([np.linspace(0, 1, n_time + 1, endpoint=False), np.linspace(1, 0, n_time + 2)])[1:-1]
    k = np.outer(f, t)
    return k / k.sum()


def gate(audio: np.ndarray, prop_decrease: float = 0.6, sr: int = SR, n_fft: int = 512, n_std: float = 1.5,
         freq_smooth_hz: float = 500, time_smooth_ms: float = 50) -> np.ndarray:
    """Stationary spectral gating (the algorithm of the `noisereduce` package, stationary mode, ported so the
    app needs no extra dependencies). Per frequency, a threshold = mean + n_std x std of the clip's own dB
    spectrum; cells below it are turned down by prop_decrease; the on/off mask is smoothed over ~500 Hz x 50 ms.
    Benchmarked best for Whisper on airband-like static (see docs/methods.md)."""
    x = np.asarray(audio, dtype=np.float32)
    if prop_decrease <= 0 or len(x) < n_fft * 2:
        return x.copy()
    hop = n_fft // 4
    kw = dict(nfft=n_fft, nperseg=n_fft, noverlap=n_fft - hop)
    _, _, Z = stft(x, padded=False, **kw)
    db = 20 * np.log10(np.abs(Z) + np.finfo(np.float64).eps)
    db = np.maximum(db, db.max(axis=-1, keepdims=True) - 80.0)
    thresh = db.mean(axis=1) + db.std(axis=1) * n_std
    mask = (db > thresh[:, None]) * prop_decrease + (1.0 - prop_decrease)
    n_freq = int(freq_smooth_hz / (sr / (n_fft / 2)))
    n_time = int(time_smooth_ms / ((hop / sr) * 1000))
    if n_freq > 1 or n_time > 1:
        mask = fftconvolve(mask, _gate_filter(max(n_freq, 1), max(n_time, 1)), mode="same")
    _, y = istft(Z * mask, **kw)
    y = y[: len(x)].astype(np.float32)
    return np.pad(y, (0, len(x) - len(y))) if len(y) < len(x) else y


def clean(audio: np.ndarray, strength: float = 0.7, sr: int = SR) -> np.ndarray:
    """declip + denoise: what the CLEAN playback button and the optional Whisper pre-pass use."""
    return denoise(declip(audio), strength, sr)


def static_ratio(audio: np.ndarray, sr: int = SR) -> float:
    """Rough fraction of the clip's in-band energy that is static (0..1), for diagnostics."""
    x = np.asarray(audio, dtype=np.float32)
    if len(x) < NPERSEG * 4:
        return 0.0
    f, _, Z = stft(x, sr, nperseg=NPERSEG, noverlap=NOVERLAP)
    mag = np.abs(Z)[(f >= 300) & (f <= 3000)]
    energy = (mag ** 2).sum(0)
    active = energy > energy.max() * 1e-4
    if active.sum() < 8:
        return 0.0
    noise = noise_profile(mag, active)[:, None]
    m = mag[:, active]
    return float(min(1.0, (np.minimum(noise, m) ** 2).sum() / max((m ** 2).sum(), 1e-12)))
