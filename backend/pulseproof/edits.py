"""
Edit detection. Real social-media videos are edited: jump cuts, punch-in zooms, pasted images,
captions. None of that is AI generation, but each edit looks like a physics violation to a
frame-to-frame check (a skull "jumps", the "scene light" changes, a pulse window breaks).
This finds the edits so the other models can skip those frames and the agents know about them.
"""

from __future__ import annotations

import warnings

import numpy as np

from .tracking import Track

CUT_DIFF = 12.0       # a hard cut changes the whole thumbnail by >12 grey levels in one frame...
SPIKE = 3.0           # ...and by >3x the change in the surrounding frames (handheld motion is high but steady)
ZOOM_LOG = 0.05       # face size changes >5% in one frame: a digital zoom or a cut
SHIFT = 0.03          # face centre jumps >3% of the frame width in one frame
PAD = 4               # frames around an edit that are not trusted


def _spikes(x: np.ndarray, floor: float, ratio: float = SPIKE, half: int = 6) -> np.ndarray:
    """True where x jumps above `floor` and `ratio` times the median of its neighbours (the frame itself excluded)."""
    x = np.nan_to_num(np.asarray(x, float), nan=0.0)
    out = np.zeros(len(x), bool)
    for k in np.flatnonzero(x > floor):
        nb = np.r_[x[max(0, k - half):k], x[k + 1:k + 1 + half]]
        out[k] = x[k] > ratio * (np.median(nb) if len(nb) else 0.0)
    return out


def _events(times: np.ndarray, gap: float = 0.4) -> list[float]:
    """Collapse consecutive flagged frames into single event times."""
    out: list[float] = []
    for t in times:
        if not out or t - out[-1] > gap:
            out.append(float(t))
    return out


def detect(tr: Track) -> dict:
    n = len(tr.t)
    core = np.zeros(n, bool)
    cut = _spikes(tr.scene_diff, CUT_DIFF)
    n_cut_events = len(_events(tr.t[cut]))
    core |= cut

    idx = np.flatnonzero(tr.face)
    zoom = np.zeros(n, bool)
    if len(idx) > 2:
        lm = tr.landmarks[idx]
        size = np.linalg.norm((lm[:, 10, :2] - lm[:, 152, :2]) * [tr.width, tr.height], axis=1)
        centre = lm[:, 1, :2] * [tr.width, tr.height]
        consecutive = np.diff(idx) == 1
        dlog = np.abs(np.diff(np.log(np.maximum(size, 1e-3))))
        dpos = np.linalg.norm(np.diff(centre, axis=0), axis=1) / max(tr.width, 1)
        big = (size[1:] / max(tr.height, 1)) > 0.12  # landmarks on small or partly visible faces are too noisy
        jump = consecutive & big & (_spikes(dlog, ZOOM_LOG, 4.0) | _spikes(dpos, SHIFT, 4.0))
        zoom[idx[1:][jump]] = True
        # The face reappearing after a gap is a cut too, if the scene changed with it.
    core |= zoom

    # Pasted images / captions: one background patch steps sharply while the others stay put.
    bg = tr.bg_rgb @ np.array([0.299, 0.587, 0.114])
    d = np.abs(np.diff(bg, axis=0))
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = np.nanmedian(d, axis=1) if d.size else np.zeros(0)
    local = np.zeros(n, bool)
    dmax = np.nan_to_num(d, nan=0).max(axis=1) if d.size else np.zeros(0)
    local[1:] = _spikes(dmax, 12.0, 4.0) & (np.nan_to_num(med, nan=0) < 3)
    if n_cut_events < 2:
        local[:] = False

    # Only excuse frames in videos that are actually cut together. In one continuous shot, a face that suddenly
    # jumps in size or position is not an edit; it is exactly the kind of glitch the physics checks should see.
    if n_cut_events < 2:
        core = cut.copy()
    unstable = core.copy()
    for k in np.flatnonzero(core):
        unstable[max(0, k - PAD):k + PAD + 1] = True

    cuts = _events(tr.t[cut])
    zooms = _events(tr.t[zoom & ~cut]) if n_cut_events >= 2 else []
    overlays = _events(tr.t[local], gap=1.0)
    n_edits = len(cuts) + len(zooms)
    edited = len(cuts) >= 2
    if not edited:
        overlays = []  # without cuts, background "steps" are usually the camera or the person moving, not a paste
    parts = []
    if cuts:
        parts.append(f"{len(cuts)} cut{'s' if len(cuts) > 1 else ''}")
    if zooms:
        parts.append(f"{len(zooms)} zoom/reframe jump{'s' if len(zooms) > 1 else ''}")
    if overlays:
        parts.append(f"{len(overlays)} pasted image/caption change{'s' if len(overlays) > 1 else ''}")
    summary = ("Edited video: " + ", ".join(parts) + ". Editing is not AI generation; frames next to edits are skipped by the physics and pulse checks."
               if edited else ("Minor edits: " + ", ".join(parts) + "." if parts else "No edits detected (one continuous shot)."))
    return {"edited": edited, "cuts": cuts, "zooms": zooms, "overlays": overlays, "unstable": unstable,
            "local_steps": local, "unstable_frac": round(float(unstable.mean()), 3) if n else 0.0, "summary": summary}


def public(e: dict) -> dict:
    """JSON-safe view for reports."""
    return {k: v for k, v in e.items() if k not in ("unstable", "local_steps")}
