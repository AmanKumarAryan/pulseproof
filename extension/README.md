# PulseProof browser extension

Flags AI-generated videos while you scroll X, Instagram and YouTube (Chrome, Brave, Edge).

## Install (developer mode)

1. Download `pulseproof-extension.zip` from the website (or use this folder) and unzip it.
2. Open `brave://extensions` (or `chrome://extensions`), turn on **Developer mode**.
3. **Load unpacked** → choose the unzipped folder.
4. Pin the PulseProof icon; the popup should say "Connected". It uses the hosted server by default;
   switch to **Local** in the popup to use `./dev.sh` on your machine (API on http://127.0.0.1:8000).

Test without social media: open http://127.0.0.1:5173/extension-test.html and pick local clips.

## How it works

1. Watches every `<video>` on the page. When one is ≥60% on screen and playing, it records **10 s** of it with
   `MediaRecorder` (VP9/VP8 WebM, 8 Mbit/s) straight from the video element. No download, no screen capture.
2. The service worker uploads the clip to `POST /api/scan`, which runs **the same workflow as the website**:
   heartbeat, measured physics, Gemini video reasoner, pixel-artifact model, DINOv2 motion path (shown, not voting),
   provenance, then the measurement vote (60%) and the three-agent debate (40%).
3. **Red frame + banner** = likely AI, **amber dashed** = possibly AI / leaning AI, green badge = no AI signs,
   grey = can't tell. Click the banner for the measurement votes and the full agent debate.

Takes about 25-55 s per video after the 10-s recording, so stay on a video or come back to it. FAKE/REAL verdicts are remembered across reloads (popup → "Forget remembered verdicts"). The overlay also shows in fullscreen.
