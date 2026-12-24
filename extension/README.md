# PulseProof browser extension

Flags AI-generated videos while you scroll X, Instagram and YouTube (Chrome, Brave, Edge).

## Install (developer mode)

1. Start the backend: `./dev.sh` in the repo root (API on http://127.0.0.1:8000).
2. Open `brave://extensions` (or `chrome://extensions`), turn on **Developer mode**.
3. **Load unpacked** → choose this `extension/` folder.
4. Pin the PulseProof icon; the popup should say "API connected".

Test without social media: open http://127.0.0.1:5173/extension-test.html and pick local clips.

## How it works

1. Watches every `<video>` on the page. When one is ≥60% on screen and playing, it records **10 s** of it with
   `MediaRecorder` (VP9/VP8 WebM, 8 Mbit/s) straight from the video element. No download, no screen capture.
2. The service worker uploads the clip to `POST /api/scan`. The server converts it to MP4 and runs, in parallel and
   with a **hard 18-s budget** (a model that runs over is skipped):
   - heartbeat (rPPG over 24 skin patches) and measured physics (rigid skull, blinks, smoothness, face-vs-head motion, lighting)
   - Gemini video reasoner (physics/anatomy violations, 2 fps)
   - pixel-artifact model (Community Forensics ViT, 8 frames)
   - provenance scan
3. A deterministic weighted vote decides (no agent debate, no caption reading). **Red frame + banner** = likely AI,
   **amber dashed** = possibly AI, green badge = no AI signs, grey = can't tell. Click the banner for the reasons.

Not in fast mode: the agent debate, and DINOv2 motion path (experimental; it doesn't vote because compressed,
low-motion real video also scores high). Use the website for the full analysis.
