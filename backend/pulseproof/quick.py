"""
Quick mode for the browser extension: a verdict in a few seconds from frames the
extension grabbed out of the playing <video>, plus the post's text.

Kept: pixel-artifact model (stills), temporal straightness (36-frame sequence),
platform AI labels / hashtags (instant), Gemini Flash-Lite context check (text + 2 stills).
Dropped (too slow for scrolling): face tracking, heartbeat, measured physics, Gemini video
upload, the agent debate.
"""

from __future__ import annotations

import asyncio
import base64
import re
import time

import cv2
import numpy as np

from . import config, temporal, visual
from .llm import LLMError, gemini, parse_json

SEQ_FPS = 12
WIN = 24  # frames per straightness window (2 s at 12 fps)
# Short captures are noisier than full-video medians (real 95-100, AI 100-105 on dev clips), so quick mode
# uses a wider "unclear" band: a red frame on a real person is worse than a missed fake.
QUICK_AI_MIN = 101.5
QUICK_REAL_MAX = 98.5

# Phrases platforms and creators use when a video is AI-made. Matched case-insensitively.
AI_LABELS = [
    (r"\bai info\b", "Instagram 'AI info' label"),
    (r"\bmade with ai\b", "'Made with AI' label"),
    (r"altered or synthetic content", "YouTube 'Altered or synthetic content' label"),
    (r"\bai[- ]generated\b", "says 'AI-generated'"),
    (r"\bgenerated (with|by|using) (ai|sora|veo|kling|runway|midjourney|pika|luma|hailuo|grok)", "says it was generated with an AI tool"),
    (r"#(ai|aiart|aivideo|aigenerated|aianimation|generativeai|sora|sora2|veo|veo3|kling|klingai|runwayml|midjourney|hailuo|pika|lumaai)\b", "AI hashtag"),
    (r"\b(sora ?2?|veo ?3?|kling ?(ai|2(\.\d)?)?|runway gen-?\d|hailuo|pika labs|luma dream machine|grok imagine)\b", "names an AI video tool"),
]
COMMENT_HINTS = re.compile(r"\b((this|it|that) (is|'s)( so| clearly| obviously)? ai|so ai|ai slop|fake|deepfake|ai[- ]generated|made (by|with) ai|sora|veo)\b", re.I)


def _decode(b64: str) -> np.ndarray | None:
    if "," in b64[:64]:
        b64 = b64.split(",", 1)[1]
    try:
        buf = np.frombuffer(base64.b64decode(b64, validate=False), np.uint8)
    except (ValueError, TypeError):
        return None
    img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB) if img is not None else None


def label_scan(texts: dict) -> list[str]:
    caption = " ".join(str(texts.get(k) or "") for k in ("caption", "nearby", "labels"))[:6000]
    found = []
    for pat, desc in AI_LABELS:
        m = re.search(pat, caption, re.I)
        if m:
            found.append(f"{desc}: \u201c{m.group(0)}\u201d")
    return found


def comment_scan(texts: dict) -> int:
    return len(COMMENT_HINTS.findall(str(texts.get("comments") or "")[:6000]))


def run_visual(stills: list[np.ndarray], prior: list[float] | None = None) -> dict:
    sess = visual._get_session()
    batch = np.stack([visual._preprocess(f) for f in stills]).astype(np.float32)
    new = 1 / (1 + np.exp(-sess.run(None, {"pixel_values": batch})[0][:, 0]))
    probs = np.concatenate([np.array([float(p) for p in (prior or [])][:12]), new])
    # Most stills must agree: one odd frame (graded studio footage, text overlay) shouldn't flag a video.
    med = float(np.median(probs))
    verdict = "likely_ai" if med >= 0.75 else "likely_real" if probs.max() <= 0.3 else "unclear"
    return {"verdict": verdict, "p_fake": round(med, 3), "strong": med >= 0.95,
            "per_frame": [round(float(p), 3) for p in new], "all_frames": [round(float(p), 3) for p in probs]}


def run_temporal(seq: list[np.ndarray], prior: list[float] | None = None) -> dict:
    """prior: curvature windows from an earlier capture of the same video (the extension re-samples when unsure)."""
    x = np.stack([temporal._prep(f) for f in seq]).astype(np.float32)
    emb = temporal._sess().run(None, {"pixel_values": x})[0][:, 0, :]
    starts = list(range(0, max(1, len(emb) - WIN + 1), WIN // 2))
    curv = [temporal.trajectory_features(emb[s:s + WIN])["curv_mean"] for s in starts if len(emb[s:s + WIN]) >= 8]
    all_w = [float(v) for v in (prior or [])][:20] + curv
    c = float(np.mean(all_w))
    verdict = "likely_ai" if c >= QUICK_AI_MIN else "likely_real" if c <= QUICK_REAL_MAX else "unclear"
    return {"verdict": verdict, "curvature": round(c, 1), "windows": [round(v, 1) for v in curv],
            "all_windows": [round(v, 1) for v in all_w]}


CONTEXT_PROMPT = """You check social-media videos for AI generation. You get the platform, the post text near the video,
some comments, and 2 frames. Decide quickly. Look for:
- the scenario: could this really happen and be filmed? (public figures doing absurd things, fictional characters or
  places, impossible stunts, animals doing human things)
- AI watermarks in the frames (Sora, Veo, Kling, Hailuo, Runway, Meta AI, Grok), platform AI labels
- the creator or caption admitting AI, comments saying it's AI
- visible defects in the frames (hands, text, faces)
Do not count "looks realistic" as evidence of real: modern AI video looks perfect.
A clip from a real film, TV show or game trailer is NOT AI just because the story is fictional. Flag fiction only when the
scene itself can't exist as real footage: crossovers that were never filmed, actors in roles they never played, fake
"trailers", real public figures in fantasy or absurd situations.
JSON only: {"p_ai":0-100,"signals":["short phrase", ...],"reason":"one sentence"}"""


async def run_context(platform: str, texts: dict, stills: list[np.ndarray]) -> dict:
    if not config.GEMINI_API_KEY() or (not stills and not any(texts.values())):
        return {"available": False}
    imgs = []
    for f in stills[:2]:
        h, w = f.shape[:2]
        s = 512 / max(h, w)
        small = cv2.resize(f, (round(w * s), round(h * s))) if s < 1 else f
        ok, jpg = cv2.imencode(".jpg", cv2.cvtColor(small, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 85])
        if ok:
            imgs.append(jpg.tobytes())
    prompt = (CONTEXT_PROMPT + f"\n\nPLATFORM: {platform}\nPOST TEXT: {str(texts.get('caption') or texts.get('nearby') or '')[:1500]}"
              f"\nCOMMENTS: {str(texts.get('comments') or '')[:1500]}")
    try:
        r = await gemini(prompt, images=imgs, max_tokens=400, thinking_budget=512, timeout=6, model=config.GEMINI_FAST_MODEL, fallback=False)
        d = parse_json(r.text)
        return {"available": True, "p_ai": int(max(0, min(100, float(d.get("p_ai", 50))))),
                "signals": [str(s) for s in d.get("signals", [])][:5], "reason": str(d.get("reason", ""))[:300],
                "model": r.model, "ms": r.ms}
    except (LLMError, ValueError, TypeError) as e:
        return {"available": False, "error": str(e)[:200]}


def decide(labels: list[str], comments_ai: int, vis: dict | None, tmp: dict | None, ctx: dict, has_text: bool) -> dict:
    votes = []
    if labels:
        votes.append(("Platform / caption", "FAKE", 1.0, labels[0]))
    if vis:
        if vis["verdict"] == "likely_ai":
            # Stills from a 3-second capture are correlated, so this counts less than in full mode unless very high.
            votes.append(("Pixel artifacts", "FAKE", 0.7 if vis.get("strong") else 0.5, f"AI score {vis['p_fake']:.0%}"))
        elif vis["verdict"] == "likely_real":
            votes.append(("Pixel artifacts", "REAL", 0.15, "no artifacts found (weak on the newest generators)"))
    if tmp:
        if tmp["verdict"] == "likely_ai":
            votes.append(("Motion path", "FAKE", 0.6, f"bends {tmp['curvature']}\u00b0"))
        elif tmp["verdict"] == "likely_real":
            votes.append(("Motion path", "REAL", 0.4, f"straight ({tmp['curvature']}\u00b0)"))
    if ctx.get("available"):
        p = ctx["p_ai"]
        if p >= 90:  # impossible scenario, AI watermark, creator admits AI: near-decisive, like Sherlock in full mode
            votes.append(("Context check", "FAKE", 0.9, ctx.get("reason") or "context points to AI"))
        elif p >= 70:
            votes.append(("Context check", "FAKE", 0.6, ctx.get("reason") or "context points to AI"))
        elif p <= 20 and has_text:  # without text this is only "it looks real", which proves nothing
            votes.append(("Context check", "REAL", 0.1, ctx.get("reason") or "plausible real scene"))
    if comments_ai >= 2:
        votes.append(("Comments", "FAKE", 0.3, f"{comments_ai} comments say it's AI/fake"))
    w = sum(v[2] for v in votes)
    score = sum(v[2] * (1 if v[1] == "REAL" else -1) for v in votes) / w if w else 0.0
    fake_w = sum(v[2] for v in votes if v[1] == "FAKE")
    real_w = sum(v[2] for v in votes if v[1] == "REAL")
    # Tiers: red needs a label or strong evidence; amber = one weaker signal; green needs real support,
    # not just "nothing found"; everything else stays grey.
    if labels or (score <= -0.25 and fake_w >= 0.6):
        verdict = "FAKE"
    elif score <= -0.25:
        verdict = "POSSIBLY_AI"
    elif score >= 0.25 and real_w >= 0.4:
        verdict = "REAL"
    else:
        verdict = "UNSURE"
    p_ai = 100 if labels else round((1 - score) / 2 * 100)
    return {"verdict": verdict, "p_ai": p_ai, "score": round(score, 3), "final": verdict in ("FAKE", "REAL"),
            "votes": [{"source": s_, "verdict": v, "weight": wt, "reason": r} for s_, v, wt, r in votes]}


async def analyse(payload: dict) -> dict:
    t0 = time.monotonic()
    seq = [f for f in (_decode(b) for b in payload.get("sequence", [])[:48]) if f is not None]
    stills = [f for f in (_decode(b) for b in payload.get("stills", [])[:4]) if f is not None]
    if not stills and seq:
        stills = [seq[0], seq[len(seq) // 2], seq[-1]]
    texts = payload.get("text") or {}
    platform = str(payload.get("platform") or "web")[:20]
    labels = label_scan(texts)
    comments_ai = comment_scan(texts)
    timings: dict[str, int] = {}

    async def timed(name, coro):
        s = time.monotonic()
        r = await coro
        timings[name] = int((time.monotonic() - s) * 1000)
        return r

    pprior = payload.get("prior_pixel") if isinstance(payload.get("prior_pixel"), list) else None
    vis_t = timed("visual", asyncio.to_thread(run_visual, stills, pprior)) if stills else None
    prior = payload.get("prior_windows") if isinstance(payload.get("prior_windows"), list) else None
    tmp_t = timed("temporal", asyncio.to_thread(run_temporal, seq, prior)) if len(seq) >= 16 else None
    ctx_t = timed("context", run_context(platform, texts, stills))
    results = await asyncio.gather(*(t for t in (vis_t, tmp_t, ctx_t) if t is not None))
    it = iter(results)
    vis = next(it) if vis_t else None
    tmp = next(it) if tmp_t else None
    ctx = next(it)
    has_text = any(len(str(texts.get(k) or "").strip()) > 20 for k in ("caption", "nearby", "comments"))
    out = decide(labels, comments_ai, vis, tmp, ctx, has_text)
    timings["total"] = int((time.monotonic() - t0) * 1000)
    return {**out, "labels": labels, "comments_ai": comments_ai, "visual": vis, "temporal": tmp, "context": ctx,
            "frames": {"sequence": len(seq), "stills": len(stills)}, "timings": timings}


def warmup() -> None:
    """Load both ONNX models at startup so the first scroll isn't slow."""
    dummy = np.zeros((480, 270, 3), np.uint8)
    if visual.MODEL_PATH.exists():
        run_visual([dummy])
    if temporal.MODEL_PATH.exists():
        run_temporal([dummy] * 16)
