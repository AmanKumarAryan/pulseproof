"""
PulseProof Bio: is there a real, spatially consistent heartbeat in the face?

Per 8-second window, a POS pulse is extracted from ~24 skin patches and 4
background patches. A real heartbeat appears in every skin patch at the same
frequency and almost the same phase, and not in the background. Synthetic faces
generally lack that structure (cf. FakeCatcher, Ciftci et al., IEEE TPAMI 2020).
"""

from __future__ import annotations

import base64
import json
import math
from pathlib import Path

import cv2
import numpy as np

from . import dsp
from .tracking import PATCH_REGION, Track

WINDOW = 8.0
STEP = 2.0
FS = 30.0
WEIGHTS_PATH = Path(__file__).resolve().parent / "bio_weights.json"

# Hand-set starting weights; scripts/train.py refits them on labelled clips.
DEFAULT_WEIGHTS = {
    "bias": 0.0,
    "coef": {
        "snr_db": 0.15,
        "phase_coherence": 6.0,
        "hr_agreement": 2.0,
        "patch_correlation": 3.0,
        "skin_vs_background_db": 0.15,
        "background_coupling": -2.5,
        "hr_stability": 0.5,
    },
    "center": {
        "snr_db": -5.0,
        "phase_coherence": 0.55,
        "hr_agreement": 0.25,
        "patch_correlation": 0.1,
        "skin_vs_background_db": 1.0,
        "background_coupling": 0.35,
        "hr_stability": 0.3,
    },
}

FEATURE_INFO = {
    "snr_db": ("Pulse strength", "dB of heartbeat power over noise in skin patches (median)"),
    "phase_coherence": ("Pulse in sync", "0-1: do all face patches beat in phase? Real ~0.7+, noise ~0.2"),
    "hr_agreement": ("Patches agree on rate", "fraction of patches whose own peak matches the face's heart rate"),
    "patch_correlation": ("Wave similarity", "mean correlation between patch pulse waves"),
    "skin_vs_background_db": ("Skin vs background", "how much stronger the pulse is on skin than in the background"),
    "background_coupling": ("Background leakage", "correlation of skin pulse with background; high = lighting/compression, not blood"),
    "hr_stability": ("Rate stability", "1 = heart rate steady across windows, 0 = jumping around"),
}


def load_weights() -> dict:
    if WEIGHTS_PATH.exists():
        try:
            return json.loads(WEIGHTS_PATH.read_text())
        except (OSError, json.JSONDecodeError):
            pass
    return DEFAULT_WEIGHTS


def _fill_nan(x: np.ndarray) -> np.ndarray:
    """Linearly interpolate NaN gaps along axis 0 (columns independent)."""
    x = x.copy()
    flat = x.reshape(len(x), -1)
    idx = np.arange(len(x))
    for k in range(flat.shape[1]):
        col = flat[:, k]
        ok = ~np.isnan(col)
        if ok.sum() >= 2 and not ok.all():
            col[~ok] = np.interp(idx[~ok], idx[ok], col[ok])
    return flat.reshape(x.shape)


def _patch_pulses(t: np.ndarray, rgb: np.ndarray) -> np.ndarray:
    """rgb (n, K, 3) -> band-passed POS pulse per patch (m, K) at FS."""
    rgb = _fill_nan(rgb)
    out = []
    for k in range(rgb.shape[1]):
        if np.isnan(rgb[:, k]).any():
            out.append(None)
            continue
        u = dsp.resample(t, rgb[:, k], FS)
        out.append(dsp.bandpass(dsp.pos(u, FS), FS, *dsp.HR_BAND))
    m = min((len(o) for o in out if o is not None), default=0)
    return np.stack([o[:m] if o is not None else np.full(m, np.nan) for o in out], axis=1)


def _window_features(t: np.ndarray, skin: np.ndarray, bg: np.ndarray) -> dict | None:
    S = _patch_pulses(t, skin)
    if S.shape[0] < FS * 4:
        return None
    valid = ~np.isnan(S).any(axis=0) & (S.std(axis=0) > 0)
    if valid.sum() < 6:
        return None
    Sv = S[:, valid] / S[:, valid].std(axis=0)
    freqs, X = dsp.spectrum(Sv, FS)
    P = np.abs(X) ** 2
    own_f = np.array([dsp.peak_freq(freqs, P[:, k], *dsp.HR_BAND) for k in range(P.shape[1])])
    own_snr = np.array([dsp.pulse_snr(freqs, P[:, k], f) for k, f in enumerate(own_f)])
    w = np.clip(10 ** (own_snr / 10), 0, 10)
    fused = (Sv * w).sum(axis=1) if w.sum() > 0 else Sv.sum(axis=1)
    bpm, fused_snr, _ = dsp.heart_rate(fused, FS)
    f0 = bpm / 60
    k0 = int(np.argmin(np.abs(freqs - f0)))
    snr_f0 = np.array([dsp.pulse_snr(freqs, P[:, k], f0) for k in range(P.shape[1])])
    phases = np.angle(X[k0, :])
    R = float(np.abs(np.exp(1j * phases).mean()))
    agree = float(np.mean(np.abs(own_f - f0) * 60 <= 6))
    C = np.corrcoef(Sv.T)
    corr = float(C[~np.eye(len(C), dtype=bool)].mean())

    bg_snr, bg_corr = float("nan"), float("nan")
    if not np.isnan(bg).all():
        B = _patch_pulses(t, bg)
        bv = ~np.isnan(B).any(axis=0) & (B.std(axis=0) > 0) if B.size else np.array([], bool)
        if bv.any():
            Bv = B[:, bv] / B[:, bv].std(axis=0)
            bf, BX = dsp.spectrum(Bv, FS)
            BP = np.abs(BX) ** 2
            bg_snr = float(np.median([dsp.pulse_snr(bf, BP[:, k], f0) for k in range(BP.shape[1])]))
            n = min(len(fused), len(Bv))
            bg_corr = float(np.max(np.abs([np.corrcoef(fused[:n], Bv[:n, k])[0, 1] for k in range(Bv.shape[1])])))

    patch_snr = np.full(skin.shape[1], np.nan)
    patch_phase = np.full(skin.shape[1], np.nan)
    patch_snr[valid] = snr_f0
    patch_phase[valid] = phases - np.angle(np.exp(1j * phases).mean())
    return {
        "bpm": float(bpm),
        "snr_db": float(np.median(snr_f0)),
        "fused_snr_db": float(fused_snr),
        "phase_coherence": R,
        "hr_agreement": agree,
        "patch_correlation": corr,
        "bg_snr_db": bg_snr,
        "background_coupling": bg_corr,
        "patch_snr": patch_snr,
        "patch_phase": patch_phase,
        "waveform": fused / (fused.std() or 1),
    }


COMPRESSED_BPP = 0.035  # below this, social-media compression wipes out the ~1-grey-level pulse


def _quality(tr: Track) -> tuple[bool, list[str], dict]:
    reasons = []
    coverage = float(tr.face.mean()) if len(tr.face) else 0.0
    luma = float(np.nanmedian(tr.face_luma)) if np.isfinite(tr.face_luma).any() else 0.0
    move = np.linalg.norm(tr.flow_face, axis=1)
    motion = float(np.nanmedian(move)) if np.isfinite(move).any() else 0.0
    if tr.duration < 6:
        reasons.append(f"Video too short ({tr.duration:.0f} s, need 6+)")
    if coverage < 0.6:
        reasons.append(f"Face visible in only {coverage:.0%} of frames")
    if tr.face_height_px < 70:
        reasons.append(f"Face too small ({tr.face_height_px:.0f} px tall, need 70+)")
    if luma and luma < 45:
        reasons.append("Face too dark")
    if luma > 235:
        reasons.append("Face overexposed")
    if tr.blockiness > 1.45:
        reasons.append("Heavy compression (blocky video) destroys the pulse signal")
    info = {"face_px": round(tr.face_height_px), "coverage": round(coverage, 2), "brightness": round(luma),
            "blockiness": round(tr.blockiness, 2), "motion": round(motion, 3), "fps": round(tr.fps, 1),
            "duration_s": round(tr.duration, 1), "bpp": round(tr.bpp, 3) if np.isfinite(tr.bpp) else None}
    return not reasons, reasons, info


def _pulse_map(tr: Track, patch_snr: np.ndarray, patch_phase: np.ndarray) -> str | None:
    """Key frame with each skin patch drawn as a dot: colour = pulse strength, ring = phase offset."""
    if tr.map_frame is None or tr.map_points is None:
        return None
    img = cv2.cvtColor(tr.map_frame, cv2.COLOR_RGB2BGR)
    pts = tr.map_points
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    pad = 0.6 * max(x1 - x0, y1 - y0)
    H, W = img.shape[:2]
    cx0, cy0 = int(max(0, x0 - pad)), int(max(0, y0 - pad))
    cx1, cy1 = int(min(W, x1 + pad)), int(min(H, y1 + pad))
    crop = img[cy0:cy1, cx0:cx1]
    scale = 360 / max(1, crop.shape[0])
    crop = cv2.resize(crop, (max(1, int(crop.shape[1] * scale)), 360), interpolation=cv2.INTER_CUBIC)
    crop = (crop * 0.55).astype(np.uint8)
    r = max(5, int(0.05 * 360))
    for (x, y), snr, ph in zip(pts, patch_snr, patch_phase):
        px, py = int((x - cx0) * scale), int((y - cy0) * scale)
        if not np.isfinite(snr):
            cv2.circle(crop, (px, py), r, (120, 120, 120), 1, cv2.LINE_AA)
            continue
        g = float(np.clip((snr + 6) / 12, 0, 1))  # -6 dB red .. +6 dB green
        colour = (int(80 * g), int(60 + 180 * g), int(230 * (1 - g) + 40))
        cv2.circle(crop, (px, py), r, colour, -1, cv2.LINE_AA)
        if np.isfinite(ph):
            a = float(ph)
            cv2.line(crop, (px, py), (int(px + r * 1.4 * math.cos(a)), int(py - r * 1.4 * math.sin(a))), (255, 255, 255), 2, cv2.LINE_AA)
    ok, buf = cv2.imencode(".png", crop)
    return "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode() if ok else None


def analyse(tr: Track, ed: dict | None = None, compressed_hint: bool = False) -> dict:
    """
    compressed_hint: the clip was re-encoded from a social-media stream (extension), so its own bitrate
    says nothing about how much of the pulse survived. Compression can erase a heartbeat but can't
    create a coherent one, so a compressed clip may still vote REAL, never "no pulse".
    """
    quality_ok, reasons, qinfo = _quality(tr)
    compressed = compressed_hint or (np.isfinite(tr.bpp) and tr.bpp < COMPRESSED_BPP)
    qinfo["compressed"] = bool(compressed)
    edit_at = np.zeros(len(tr.t), bool) if ed is None else ed["unstable"]
    face_t = tr.t[tr.face]
    windows = []
    start = tr.t[0]
    while start + WINDOW <= tr.t[-1] + 1e-6:
        sel = (tr.t >= start) & (tr.t < start + WINDOW)
        if tr.face[sel].mean() >= 0.85 and not edit_at[sel].any():  # a cut inside the window breaks the pulse
            m = sel & tr.face
            wf = _window_features(tr.t[m], tr.skin_rgb[m], tr.bg_rgb[m])
            if wf:
                wf["t"] = float(start + WINDOW / 2)
                windows.append(wf)
        start += STEP

    base = {"model": "PulseProof Bio (POS rPPG, 24 skin patches + 4 background controls)",
            "quality": {"ok": quality_ok, "reasons": reasons, **qinfo}}
    if not windows:
        return {**base, "verdict": "inconclusive", "p_real": None,
                "summary": "Not enough continuous face video to measure a pulse." + (" " + "; ".join(reasons) if reasons else ""),
                "features": {}, "hr_series": [], "windows": 0}

    def med(key):
        v = np.array([w[key] for w in windows], float)
        v = v[np.isfinite(v)]
        return float(np.median(v)) if len(v) else float("nan")

    bpms = np.array([w["bpm"] for w in windows])
    feats = {
        "snr_db": med("snr_db"),
        "phase_coherence": med("phase_coherence"),
        "hr_agreement": med("hr_agreement"),
        "patch_correlation": med("patch_correlation"),
        "skin_vs_background_db": med("snr_db") - med("bg_snr_db") if np.isfinite(med("bg_snr_db")) else float("nan"),
        "background_coupling": med("background_coupling"),
        "hr_stability": float(np.exp(-np.std(bpms) / 8)) if len(bpms) > 1 else 0.5,
    }
    W = load_weights()
    z = W["bias"]
    contributions = {}
    for k, v in feats.items():
        c = W["coef"].get(k, 0.0) * ((v if np.isfinite(v) else W["center"][k]) - W["center"][k])
        contributions[k] = c
        z += c
    p_real = 1 / (1 + math.exp(-z))
    hr = float(np.median(bpms))
    plausible = 40 <= hr <= 180

    if not quality_ok:
        verdict = "inconclusive"
    elif compressed and p_real <= 0.4:
        verdict = "inconclusive"
        reasons = reasons + ["Video is heavily compressed: a missing pulse can't be told apart from compression loss"]
    elif p_real >= 0.6 and plausible:
        verdict = "real_pulse"
    elif p_real <= 0.4:
        verdict = "no_pulse"
    else:
        verdict = "inconclusive"

    base["quality"]["reasons"] = reasons
    best = max(windows, key=lambda w: w["fused_snr_db"])
    patch_snr = np.nanmedian(np.stack([w["patch_snr"] for w in windows]), axis=0)
    patch_phase = best["patch_phase"]
    summary = {
        "real_pulse": f"Consistent heartbeat at ~{hr:.0f} bpm across the face (phase coherence {feats['phase_coherence']:.2f}).",
        "no_pulse": f"No consistent heartbeat: patches disagree (phase coherence {feats['phase_coherence']:.2f}, agreement {feats['hr_agreement']:.0%}).",
        "inconclusive": "Signal too weak or video quality too low to decide." if not quality_ok
        else (f"Weak pulse (phase coherence {feats['phase_coherence']:.2f}), but the video is too compressed to call that a missing heartbeat."
              if compressed and p_real <= 0.4 else None) or f"Mixed evidence (score {p_real:.2f}); pulse at ~{hr:.0f} bpm is only partly consistent.",
    }[verdict]
    return {
        **base,
        "verdict": verdict,
        "p_real": round(p_real, 3),
        "heart_rate_bpm": round(hr, 1),
        "summary": summary,
        "windows": len(windows),
        "features": {k: {"label": FEATURE_INFO[k][0], "help": FEATURE_INFO[k][1],
                         "value": None if not np.isfinite(v) else round(v, 3),
                         "contribution": round(contributions[k], 3)} for k, v in feats.items()},
        "hr_series": [{"t": round(w["t"], 1), "bpm": round(w["bpm"], 1), "snr_db": round(w["fused_snr_db"], 1)} for w in windows],
        "waveform": [round(float(x), 3) for x in best["waveform"][::2]],
        "patches": [{"region": r, "snr_db": None if not np.isfinite(s) else round(float(s), 1)} for r, s in zip(PATCH_REGION, patch_snr)],
        "pulse_map": _pulse_map(tr, patch_snr, patch_phase),
        "_raw": {"features": feats, "face_frames": int(len(face_t))},
    }
