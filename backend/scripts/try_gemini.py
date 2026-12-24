"""Dev helper: time a video question against several Gemini models."""

import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path

from pulseproof import config, llm
from pulseproof.reasoner import make_review_copy

video = Path(sys.argv[1])
models = sys.argv[2:]


async def one(model: str, data: bytes):
    config.GEMINI_MODEL = model
    try:
        r = await llm.gemini("In one sentence: what happens in this video, and does anything look physically impossible? JSON: {\"answer\": \"...\"}",
                             video=data, fps=2, max_tokens=800, thinking_budget=256, timeout=120)
        print(f"{model:28s} {r.ms:6d} ms  {r.text[:160]!r}")
    except Exception as e:
        print(f"{model:28s} ERROR {str(e)[:200]}")


async def main():
    with tempfile.TemporaryDirectory() as tmp:
        review = make_review_copy(video, Path(tmp) / "r.mp4", 20)
        data = review.read_bytes()
        print("review copy", len(data) // 1024, "KB")
        for m in models:  # sequential so timings are comparable
            await one(m, data)


asyncio.run(main())
subprocess.run(["true"])
