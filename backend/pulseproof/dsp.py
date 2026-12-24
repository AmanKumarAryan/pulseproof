"""Signal processing for remote photoplethysmography (rPPG). Pure numpy/scipy."""

from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfiltfilt

HR_BAND = (0.7, 3.5)  # 42-210 bpm


def resample(t: np.ndarray, x: np.ndarray, fs: float) -> np.ndarray:
    """Linear resample of irregular samples onto a uniform grid at fs Hz. x may be (n,) or (n, k)."""
    t = np.asarray(t, float)
    if len(t) < 2:
        return np.zeros((0,) + np.shape(x)[1:])
    grid = t[0] + np.arange(int((t[-1] - t[0]) * fs) + 1) / fs
    x = np.asarray(x, float)
    if x.ndim == 1:
        return np.interp(grid, t, x)
    return np.stack([np.interp(grid, t, x[:, k]) for k in range(x.shape[1])], axis=1)


def bandpass(x: np.ndarray, fs: float, lo: float, hi: float, order: int = 2) -> np.ndarray:
    """Zero-phase Butterworth band-pass along axis 0."""
    x = np.asarray(x, float)
    if x.shape[0] < 3 * (2 * order + 1):
        return x - x.mean(axis=0)
    sos = butter(order, [lo, hi], btype="band", fs=fs, output="sos")
    return sosfiltfilt(sos, x - x.mean(axis=0), axis=0)


def pos(rgb: np.ndarray, fs: float) -> np.ndarray:
    """
    Plane-Orthogonal-to-Skin pulse (Wang, den Brinker, Stuijk, de Haan, IEEE TBME 2017).
    rgb: (n, 3) mean skin colour per frame, uniformly sampled. Returns (n,) pulse.
    """
    rgb = np.asarray(rgb, float)
    n = len(rgb)
    win = max(2, int(round(1.6 * fs)))
    h = np.zeros(n)
    if n < win:
        return h
    # All sliding windows at once: (m, win, 3)
    w = np.lib.stride_tricks.sliding_window_view(rgb, win, axis=0).transpose(0, 2, 1)
    mean = w.mean(axis=1, keepdims=True)
    valid = np.all(mean[:, 0, :] > 0, axis=1)
    cn = np.where(mean > 0, w / np.where(mean > 0, mean, 1), 0)
    s1 = cn[..., 1] - cn[..., 2]
    s2 = -2 * cn[..., 0] + cn[..., 1] + cn[..., 2]
    sd2 = s2.std(axis=1)
    alpha = np.where(sd2 > 0, s1.std(axis=1) / np.where(sd2 > 0, sd2, 1), 0)
    p = s1 + alpha[:, None] * s2
    p = (p - p.mean(axis=1, keepdims=True)) * valid[:, None]
    m = p.shape[0]
    for j in range(win):  # overlap-add
        h[j:j + m] += p[:, j]
    return h


def spectrum(x: np.ndarray, fs: float, nfft: int = 4096) -> tuple[np.ndarray, np.ndarray]:
    """Hann-windowed, zero-padded complex FFT along axis 0. Returns (freqs, complex spectrum)."""
    x = np.asarray(x, float)
    n = x.shape[0]
    nfft = max(nfft, 1 << int(np.ceil(np.log2(max(n, 2)))))
    w = np.hanning(n)
    if x.ndim > 1:
        w = w[:, None]
    X = np.fft.rfft((x - x.mean(axis=0)) * w, n=nfft, axis=0)
    return np.fft.rfftfreq(nfft, 1 / fs), X


def peak_freq(freqs: np.ndarray, power: np.ndarray, lo: float, hi: float) -> float:
    band = np.where((freqs >= lo) & (freqs <= hi))[0]
    if len(band) == 0:
        return float("nan")
    k = band[np.argmax(power[band])]
    if 0 < k < len(power) - 1:
        a, b, c = power[k - 1], power[k], power[k + 1]
        d = a - 2 * b + c
        off = 0.5 * (a - c) / d if d != 0 else 0.0
        return float(freqs[k] + np.clip(off, -0.5, 0.5) * (freqs[1] - freqs[0]))
    return float(freqs[k])


def pulse_snr(freqs: np.ndarray, power: np.ndarray, f0: float) -> float:
    """de Haan & Jeanne (2013) SNR: fundamental +-0.1 Hz and 1st harmonic +-0.2 Hz vs rest of 0.6-4 Hz, in dB."""
    if not np.isfinite(f0):
        return float("-inf")
    sig_mask = (np.abs(freqs - f0) <= 0.1) | (np.abs(freqs - 2 * f0) <= 0.2)
    band = (freqs >= 0.6) & (freqs <= 4)
    sig = power[sig_mask & band].sum()
    noise = power[band & ~sig_mask].sum()
    return float(10 * np.log10(max(sig, 1e-20) / max(noise, 1e-20)))


def heart_rate(pulse: np.ndarray, fs: float) -> tuple[float, float, np.ndarray]:
    """Returns (bpm, snr_db, filtered pulse). Checks for the 2nd harmonic beating the fundamental."""
    f = bandpass(pulse, fs, *HR_BAND)
    freqs, X = spectrum(f, fs)
    p = np.abs(X) ** 2
    f0 = peak_freq(freqs, p, *HR_BAND)
    if np.isfinite(f0) and f0 / 2 >= HR_BAND[0]:
        sub = peak_freq(freqs, p, f0 / 2 - 0.1, f0 / 2 + 0.1)
        k_sub = np.argmin(np.abs(freqs - sub))
        k0 = np.argmin(np.abs(freqs - f0))
        if np.isfinite(sub) and p[k_sub] >= 0.35 * p[k0]:
            f0 = sub
    return f0 * 60, pulse_snr(freqs, p, f0), f
