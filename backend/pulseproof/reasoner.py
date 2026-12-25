"""Physics reasoner: a video-native model (Gemini) watches the clip and lists physical/anatomical impossibilities."""

from __future__ import annotations

import subprocess
from pathlib import Path

from . import config
from .llm import LLMError, gemini, parse_json

PROMPT = """You are a forensic video physicist. Watch this video of a person carefully, frame by frame.
List anything that is physically or anatomically impossible or implausible for a real camera recording, such as:
- hands/fingers (count, merging, bending), teeth and tongue (count, smearing), ears, earrings, glasses
- hair strands passing through skin or objects, hair that morphs
- objects appearing, disappearing or changing shape (object permanence)
- gravity, inertia, collisions, cloth behaviour
- shadows and reflections that don't match the light or the movement
- face boundary: blending seams, the face sliding over the head, skin texture that is too smooth or "waxy"
- eyes: gaze, blinking, catch-lights that don't match the scene
- background warping, text that is garbled or changes
- lip movements that don't match speech (if audio is not available, only judge visible mouth shape)
Also list natural signs of a real recording (camera shake, motion blur consistent with motion, sensor noise, natural micro-expressions).
Be precise and conservative: only report what you can actually see. Compression blur alone is not a violation.
EDITING IS NOT A VIOLATION. Social-media videos are edited: jump cuts, punch-in zooms, picture-in-picture images,
stickers, captions, colour grading, beauty/smoothing filters and heavy re-compression. Do not report any of these, and do
not read a face "shifting", "sliding" or a "seam" at a cut or zoom as a face swap: the frame was re-cut, not the face.
Smooth skin in a compressed or filtered video is not evidence of AI. Only report problems inside a continuous shot
that a real camera could not record.

Reply with JSON only:
{"violations":[{"t":"m:ss","category":"short category","what":"one sentence","severity":"low|medium|high"}],
 "natural_signs":["one short phrase each"],
 "overall":"likely_real|likely_ai|unclear",
 "confidence":0-100,
 "summary":"two sentences"}"""


def make_review_copy(src: Path, dst: Path, max_seconds: float) -> Path:
    """Small 480p copy for the video model: fast to upload, plenty for spotting physics errors."""
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-t", str(max_seconds),
                    "-vf", "scale=-2:'min(480,ih)'", "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
                    "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(dst)],
                   check=True, capture_output=True, timeout=120)
    return dst


async def analyse(review_copy: Path, fast: bool = False) -> dict:
    base = {"model": f"Gemini video reasoner ({config.GEMINI_MODEL})"}
    if not config.GEMINI_API_KEY():
        return {**base, "available": False, "summary": "Physics reasoner offline: GEMINI_API_KEY not set.", "violations": [], "natural_signs": []}
    try:
        # Fast mode: fewer frames and less thinking so it fits the extension's time budget.
        reply = await gemini(PROMPT, video=review_copy.read_bytes(), fps=2 if fast else 4, max_tokens=2000 if fast else 3000,
                             thinking_budget=768 if fast else 2048, timeout=14 if fast else 45)
        base["model"] = f"Gemini video reasoner ({reply.model})"
        data = parse_json(reply.text)
    except (LLMError, ValueError) as e:
        return {**base, "available": False, "summary": f"Physics reasoner failed: {e}", "violations": [], "natural_signs": []}
    sev_rank = {"high": 0, "medium": 1, "low": 2}
    violations = sorted([v for v in data.get("violations", []) if isinstance(v, dict)],
                        key=lambda v: sev_rank.get(str(v.get("severity", "low")).lower(), 3))[:10]
    return {
        **base,
        "available": True,
        "overall": data.get("overall", "unclear"),
        "confidence": data.get("confidence"),
        "summary": data.get("summary", ""),
        "violations": violations,
        "natural_signs": [str(s) for s in data.get("natural_signs", [])][:8],
        "thinking": reply.thinking[:4000],
        "ms": reply.ms,
    }
