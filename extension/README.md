# PulseProof browser extension

Flags AI-generated videos while you scroll X, Instagram and YouTube (Chrome, Brave, Edge).

## Install (developer mode)

1. Start the backend: `./dev.sh` in the repo root (API on http://127.0.0.1:8000).
2. Open `brave://extensions` (or `chrome://extensions`), turn on **Developer mode**.
3. **Load unpacked** → choose this `extension/` folder.
4. Pin the PulseProof icon; the popup should say "API connected".

Test without social media: open http://127.0.0.1:5173/extension-test.html and pick local clips.

## How it works

1. Watches every `<video>` on the page. When one is ≥60% on screen and playing, it grabs **36 frames over 3 s**
   (448 px, JPEG 92) and **3 stills** (720 px) straight from the video element, plus the caption, nearby text and comments.
2. The service worker posts them to `POST /api/quick`. The server runs, in parallel:
   - pixel-artifact model (Community Forensics ViT) on the stills
   - motion-path model (DINOv2 straightness) on the frame sequence
   - platform AI labels and AI hashtags in the text (instant)
   - Gemini Flash-Lite context check: caption, comments, 2 stills (impossible scenario, watermarks, admissions)
3. Verdict on the video: **red frame + banner** = likely AI, **amber dashed** = possibly AI, small green badge = no AI signs,
   grey = can't tell. Click the banner for the reasons. Unsure videos get one more 3-s capture.

Dropped from quick mode for speed: face tracking, heartbeat, measured physics, Gemini video upload, agent debate.
Use the website for the full analysis.
