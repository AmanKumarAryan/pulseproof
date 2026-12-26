"""
Measured physics/anatomy checks from the face track. Deterministic, no AI.
Each check reports a value, the range we expect for real video, and a status.
"""

from __future__ import annotations

import warnings

import numpy as np

from .tracking import Track

# Landmarks on bone (skull) that should move as one rigid body: eye corners, nose bridge, forehead, temples.
RIGID = [33, 133, 362, 263, 168, 6, 197, 10, 151, 9, 8, 107, 336]


def _umeyama(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """Similarity transform (scale, rotation, translation) mapping src->dst, returns transformed src."""
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    U, S, Vt = np.linalg.svd(b.T @ a / len(src))
    D = np.eye(3)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:
        D[2, 2] = -1
    R = U @ D @ Vt
    var = (a ** 2).sum() / len(src)
    s = np.trace(np.diag(S) @ D) / var if var > 0 else 1.0
    return s * a @ R.T + md


def _check(cid: str, label: str, value, normal: str, status: str, detail: str) -> dict:
    return {"id": cid, "label": label, "value": value, "normal": normal, "status": status, "detail": detail}


def rigid_head(tr: Track, unstable: np.ndarray | None = None) -> dict:
    """
    Speech and expressions bend the face a little all the time, so the level of
    non-rigid error is not the signal. Sudden jumps are: a skull does not warp
    from one frame to the next, but face-swap blending and per-frame generation do.
    """
    lm = tr.landmarks[tr.face][:, RIGID, :].astype(float)
    # Jumps next to a cut or zoom are edits, not a warping skull.
    keep = ~unstable[tr.face][1:] if unstable is not None else np.ones(max(len(lm) - 1, 0), bool)
    if len(lm) < 20:
        return _check("rigidity", "Skull shape stays stable", None, "< 4% of frames", "n/a", "Not enough face frames.")
    lm[:, :, 0] *= tr.width / max(tr.height, 1)  # make x and y the same units
    ref = np.median(lm, axis=0)
    size = np.linalg.norm(ref[0] - ref[3]) or 1.0  # outer eye corner distance
    res = np.array([np.sqrt(((_umeyama(f, ref) - ref) ** 2).sum(1).mean()) / size for f in lm]) * 1000
    jump = np.abs(np.diff(res))[keep]
    if len(jump) < 20:
        return _check("rigidity", "Skull shape stays stable", None, "< 4% of frames", "n/a", "Too few unedited face frames.")
    thr = 4 * np.median(jump) + 3
    frac = float(np.mean(jump > thr))
    status = "suspicious" if frac > 0.04 else "ok"
    c = _check("rigidity", "Skull shape stays stable", round(frac * 100, 1), "< 4% of frames", status,
               f"Skull landmarks jump out of a rigid shape in {frac:.1%} of frames (median non-rigid error {np.median(res):.0f}‰ of eye width, mostly expressions).")
    # A skull that warps in 8%+ of unedited frames (twice the limit) is a strong sign on its own.
    c["strong"] = bool(frac > 0.08)
    if c["strong"]:
        c["detail"] += " That is more than twice the normal limit."
    return c


def blinks(tr: Track) -> dict:
    b = tr.blink[tr.face]
    dur_s = tr.duration * (tr.face.mean() if len(tr.face) else 0)
    if len(b) < 20 or np.isnan(b).all() or dur_s < 5:
        return _check("blinks", "Natural blinking", None, "8-45 / min", "n/a", "Not enough face frames.")
    score = np.nanmax(b, axis=1)
    closed, events, start = False, [], 0
    for i, s in enumerate(score):
        if not closed and s > 0.5:
            closed, start = True, i
        elif closed and s < 0.35:
            closed = False
            events.append((i - start) / tr.fps)
    rate = len(events) / dur_s * 60
    durs = [d * 1000 for d in events]
    sync = float(np.corrcoef(b[:, 0], b[:, 1])[0, 1]) if np.nanstd(b[:, 0]) > 0 and np.nanstd(b[:, 1]) > 0 else float("nan")
    issues = []
    if dur_s >= 10 and rate < 3:
        issues.append("almost no blinking")
    if rate > 60:
        issues.append("blinking far too often")
    if durs and (np.median(durs) < 60 or np.median(durs) > 600):
        issues.append(f"blinks last {np.median(durs):.0f} ms (normal 100-400)")
    if np.isfinite(sync) and len(events) >= 2 and sync < 0.5:
        issues.append("left and right eyes don't blink together")
    detail = f"{len(events)} blinks in {dur_s:.0f} s ({rate:.0f}/min)" + (f", median {np.median(durs):.0f} ms" if durs else "") + \
             (f", eye sync {sync:.2f}" if np.isfinite(sync) else "") + ("; " + "; ".join(issues) if issues else "")
    return _check("blinks", "Natural blinking", round(rate, 1), "8-45 / min, 100-400 ms each",
                  "suspicious" if issues else "ok", detail)


def jitter(tr: Track, unstable: np.ndarray | None = None) -> dict:
    idx = np.flatnonzero(tr.face)
    lm = tr.landmarks[idx][:, :, :2].astype(float)
    if len(lm) < 20:
        return _check("jitter", "Smooth facial motion", None, "< 1.45", "n/a", "Not enough face frames.")
    # Remove global head translation, then compare frame-to-frame acceleration with velocity.
    lm = lm - lm.mean(axis=1, keepdims=True)
    # Only use runs of consecutive, unedited frames: across a cut the "face" teleports, which is editing, not flicker.
    good = np.ones(len(idx), bool) if unstable is None else ~unstable[idx]
    cons = np.diff(idx) == 1
    v_ok = cons & good[1:] & good[:-1]
    a_ok = v_ok[1:] & v_ok[:-1]
    if a_ok.sum() < 20:
        return _check("jitter", "Smooth facial motion", None, "< 1.45", "n/a", "Too few unedited face frames.")
    v = np.abs(np.diff(lm, axis=0))[v_ok].mean()
    a = np.abs(np.diff(lm, n=2, axis=0))[a_ok].mean()
    ratio = float(a / v) if v > 0 else 0.0
    # White frame-to-frame noise gives ~1.7; smooth physical motion gives well below 1.
    status = "suspicious" if ratio > 1.45 else "ok"
    return _check("jitter", "Smooth facial motion", round(ratio, 2), "< 1.45 (1.7 = pure frame-to-frame flicker)", status,
                  f"Landmark acceleration/velocity ratio {ratio:.2f}. " +
                  ("Face shape flickers between frames, typical of per-frame generation." if status == "suspicious" else "Motion is temporally smooth."))


def face_vs_head_motion(tr: Track, unstable: np.ndarray | None = None) -> dict:
    ff, fr = tr.flow_face, tr.flow_ring
    ok = np.isfinite(ff).all(1) & np.isfinite(fr).all(1)
    if unstable is not None:
        ok &= ~unstable  # optical flow across a cut is meaningless
    if ok.sum() < 20:
        return _check("face_motion", "Face moves with the head", None, "> 0.5", "n/a", "Not enough frames.")
    ff, fr = ff[ok], fr[ok]
    mag = np.linalg.norm(fr, axis=1)
    if np.median(mag) < 0.05 and mag.max() < 0.3:
        return _check("face_motion", "Face moves with the head", None, "> 0.5", "n/a", "Head barely moves; nothing to compare.")
    corr = [np.corrcoef(ff[:, k], fr[:, k])[0, 1] for k in range(2) if ff[:, k].std() > 0 and fr[:, k].std() > 0]
    c = float(np.mean(corr)) if corr else float("nan")
    slip = float(np.median(np.linalg.norm(ff - fr, axis=1)) / (np.median(np.linalg.norm(fr, axis=1)) + 1e-3))
    status = "suspicious" if (np.isfinite(c) and c < 0.5) else "ok"
    return _check("face_motion", "Face moves with the head", None if not np.isfinite(c) else round(c, 2), "> 0.5 correlation",
                  status, f"Motion inside the face vs. just outside it: correlation {c:.2f}, relative slip {slip:.2f}. " +
                  ("The face slides relative to hair/neck, a face-swap sign." if status == "suspicious" else "Face and surroundings move together."))


def lighting(tr: Track, ed: dict | None = None) -> dict:
    """
    Scene light is the median change across the background patches, so an image pasted next to
    the face (which changes one patch) doesn't count as a lighting change. Frames at edits are skipped.
    """
    f = tr.face_luma
    bg = tr.bg_rgb @ np.array([0.299, 0.587, 0.114])
    df = np.diff(f)
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # frames without any background patch
        db = np.nanmedian(np.diff(bg, axis=0), axis=1)
    ok = np.isfinite(df) & np.isfinite(db)
    if ed is not None:
        ok &= ~ed["unstable"][1:] & ~ed["local_steps"][1:]
    # Only frames where the scene light really changes say anything; tiny flickers are compression noise.
    ok &= np.abs(np.nan_to_num(db)) > 0.8
    if ok.sum() < 20:
        return _check("lighting", "Face lit by the same light as the scene", None, "> 0.08", "n/a",
                      "Scene lighting barely changes; nothing to compare.")
    c = float(np.corrcoef(df[ok], db[ok])[0, 1])
    status = "suspicious" if c < 0.08 else "ok"
    return _check("lighting", "Face lit by the same light as the scene", round(c, 2), "> 0.08 correlation", status,
                  f"In {int(ok.sum())} frames where the scene brightness changes, the face follows with correlation {c:.2f}.")


def analyse(tr: Track, ed: dict | None = None) -> dict:
    un = ed["unstable"] if ed else None
    checks = [rigid_head(tr, un), blinks(tr), jitter(tr, un), face_vs_head_motion(tr, un), lighting(tr, ed)]
    sus = [c for c in checks if c["status"] == "suspicious"]
    weight = sum(2 if c.get("strong") else 1 for c in sus)  # strong failures count double in the vote
    usable = [c for c in checks if c["status"] != "n/a"]
    return {
        "model": "PulseProof Physics (measured: rigid-body fit, blink dynamics, temporal smoothness, optical flow, lighting)",
        "checks": checks,
        "suspicious": len(sus),
        "severity": weight,
        "usable": len(usable),
        "summary": "No face found, so nothing to measure." if not usable else (f"{len(sus)} of {len(usable)} measurable checks look physically wrong: " + ", ".join(c["label"].lower() for c in sus) + "."
                    if sus else f"All {len(usable)} measurable checks look physically normal."),
    }
