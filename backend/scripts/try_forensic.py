"""Dev helper: ask Gemini a forensic-examiner question about a clip at a given resolution/fps."""

import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path

from pulseproof import config, llm

config.GEMINI_FALLBACKS = []

PROMPT = """You are a forensic examiner. ASSUME NOTHING: about half of the clips you receive are made by the newest
text-to-video models (Sora 2, Veo 3, Kling 2) and they are nearly perfect. "It looks natural" is not evidence.
Hunt for the specific failure modes of these models, with exact timestamps:
1. Continuity: objects, clothing details, accessories (watch, glasses on shirt, leash handle, rings) that change, appear,
   vanish, swap hands or merge between moments, especially after the camera or a body part passes in front of them.
2. Scene geography: when the camera turns away and back, is the background the same place (house, car, plants)?
3. Physics of contact: does the leash have tension consistent with the dog's pull? hands gripping objects, fur deforming.
4. Animal anatomy and motion: legs count, gait, tail, fur that flows like liquid.
5. Text, logos, small details that are malformed.
6. Camera: handheld shake vs. the smooth 'virtual camera' of generators; focus and motion blur consistent?
7. Audio (if present): room tone, voice matching lip motion, breathing, wind/ambient matching the scene.
Report every anomaly you find, even subtle ones, then give a probability that this is AI-generated.
JSON: {"anomalies":[{"t":"m:ss","what":"...","strength":"weak|moderate|strong"}],"p_ai":0-100,"reasoning":"3 sentences"}"""


async def main():
    src, height, fps = Path(sys.argv[1]), sys.argv[2], float(sys.argv[3])
    models = sys.argv[4:] or ["gemini-3-flash-preview"]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "c.mp4"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-vf", f"scale=-2:{height}", "-c:v", "libx264",
                        "-crf", "23", "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k", str(out)], check=True)
        data = out.read_bytes()
        print("upload", len(data) // 1024, "KB")
        for m in models:
            try:
                r = await llm.gemini(PROMPT, video=data, fps=fps, max_tokens=4000, thinking_budget=3000, timeout=150, model=m)
                print(f"== {r.model} {r.ms} ms\n{r.text}\n")
            except Exception as e:
                print("==", m, "ERROR", e)


asyncio.run(main())
