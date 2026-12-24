"""Dev helper: generate a photoreal AI portrait with Gemini image models (test data for the detectors)."""

import base64
import sys

import httpx

from pulseproof import config

out = sys.argv[1]
models = sys.argv[2:] or ["gemini-3.1-flash-image", "gemini-2.5-flash-image", "gemini-3.1-flash-lite-image"]
prompt = ("Photorealistic smartphone video still of a 30-year-old man talking to the camera in his living room, "
          "natural window light, head and shoulders, looking at the lens, 16:9.")
for m in models:
    r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                   headers={"x-goog-api-key": config.GEMINI_API_KEY()}, timeout=120,
                   json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]}})
    if r.status_code != 200:
        print(m, "HTTP", r.status_code, r.text[:160])
        continue
    for p in r.json()["candidates"][0]["content"]["parts"]:
        if "inlineData" in p:
            open(out, "wb").write(base64.b64decode(p["inlineData"]["data"]))
            print(m, "saved", out, p["inlineData"]["mimeType"])
            sys.exit(0)
    print(m, "no image in reply")
sys.exit(1)
