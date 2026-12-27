# PulseProof

**Does this face have a heartbeat?** PulseProof detects AI-generated video of people from biology and physics. Six models examine the clip at the same time, then three AI agents debate the evidence and vote: **REAL**, **FAKE** or **INCONCLUSIVE**. Every measurement, every vote weight and every agent argument is shown, so the verdict can be audited.

**Live demo:** https://amankumararyan--pulseproof-web.us-east.modal.run (analyser: `/app.html`). If that shows "workspace is disabled" (a hosting account issue on Modal's side), use the backup: **https://explosion-explained-per-mpeg.trycloudflare.com** (same app, served from the developer's machine through a Cloudflare tunnel). The first visit after a quiet period takes about 20 s to wake up.

![Landing page](docs/landing.jpg)

## Why

- **Pixel detectors miss new generators.** They learn artifacts of the generators they were trained on.
- **AI viewers say "looks natural".** In our tests, Gemini on its own called a modern AI clip "a genuine, unmanipulated recording".
- **Biology and physics are harder to fake.** Real skin flushes slightly with every heartbeat, in sync across the face, and a real head moves like a rigid skull. PulseProof measures both and refuses to call a video REAL on impressions alone.

## How it works

```
upload ─► ffmpeg (first 30 s)
            │
            ├─ in parallel ─────────────────────────────────────────────┐
            │  Biology        rPPG pulse from 24 skin patches + 4 controls│
            │  Physics        rigid skull, blinks, jitter, flow, lighting │
            │  Reasoner       Gemini watches the clip for violations      │
            │  Pixel ViT      Community Forensics, 16 frames              │
            │  DINOv2 path    feature-space curvature (shown, not voting) │
            │  Provenance     ffprobe + C2PA / generator markers          │
            └─────────────────────────────────────────────────────────────┘
            │
            ├─ Measurement vote (deterministic, 60%)
            ├─ Agent debate: Dr. Pulse, Newton, Sherlock (40%)
            └─ Real-needs-proof gate ─► REAL · FAKE · INCONCLUSIVE
```

| Step | What | Runs on |
|---|---|---|
| Biology model | MediaPipe face mesh (478 points) → POS rPPG (Wang et al., IEEE TBME 2017) on 24 skin patches + 4 background controls → phase coherence, rate agreement, background leakage → logistic score, with a quality gate | CPU, our code |
| Measured physics | Rigid-skull stability, blink dynamics, temporal smoothness, face-vs-head optical flow, lighting consistency | CPU, our code |
| Video physics reasoner | Gemini 3 Flash watches the clip and lists physical/anatomical violations with timestamps (structured JSON) | Gemini API |
| Pixel-artifact detector | Community Forensics ViT (CVPR 2025, 4,803 generators) on 16 sampled frames | CPU, ONNX |
| DINOv2 motion path | DINOv2-small embeddings of six 2-s clips; curvature of the trajectory (after ReStraV, NeurIPS 2025). Shown but not voting: compression and low motion also bend the path | CPU, ONNX |
| Provenance | ffprobe metadata + scan for C2PA / generator markers | CPU |
| Measurement vote | Fixed weighted vote, asymmetric where a model catches fakes well but clears them poorly ([`decide.py`](backend/pulseproof/decide.py)) | our code |
| Debate | Dr. Pulse (physiologist), Newton (physicist, watches the video), Sherlock (forensic skeptic). Round 1 independent, early stop if unanimous, round 2 rebuttals. Claims must cite evidence IDs; "looks natural" is not evidence | Gemini (NVIDIA Nemotron fallback) |
| Edit detector | Finds jump cuts (whole-frame change spikes), punch-in zooms and pasted images; physics and pulse checks skip frames next to edits, and the agents are told that editing is not AI generation | our code |
| Real-needs-proof gate | REAL only if measurements positively support it (heartbeat found, physics all normal…), not just "nothing suspicious" | our code |
| Measurements-overrule rule | The mirror image: strong measured FAKE evidence (3+ failed physics checks, high pixel-artifact score, AI marker) can't be talked away by agents who find the video convincing | our code |

| Verdict and votes | Six model reports | Agent debate |
|---|---|---|
| ![](docs/verdict.jpg) | ![](docs/models.jpg) | ![](docs/debate.jpg) |

## Results on our test clips

| Clip | Truth | PulseProof |
|---|---|---|
| Dog video (newest-generation AI, from X) | AI | **FAKE** |
| NVIDIA AI sample | AI | **FAKE** |
| Animated still photo | fake | **FAKE** |
| Handstand reel (Instagram, labelled "AI content") | AI | **FAKE** |
| Film fan edit (17 cuts, captions) | real | **REAL** |
| Second AI clip from X (talking head) | AI | INCONCLUSIVE (missed: only one borderline physics check fails) |
| Edited Instagram reel (12 cuts, zooms, pasted images) | real | **REAL** |
| Real interview 1 (Wikimedia Commons) | real | **REAL** |
| Real interview 2 (Wikimedia Commons) | real | **REAL** |
| NVIDIA real sample (no measurable face) | real | INCONCLUSIVE |

**This is not an accuracy figure.** Thresholds and weights were set on these same clips. A held-out evaluation on labelled real and AI phone videos is the next step. Heavy compression can hide the pulse, so a missing heartbeat alone never makes a video FAKE.

## Browser extension (Phase 2)

[`extension/`](extension/) records 10 s of the video playing on X, Instagram or YouTube, sends it to `/api/scan` (the same workflow, including the debate) and marks the post: red frame for likely AI, green badge for real, grey for can't tell. See [extension/README.md](extension/README.md). It uses the hosted server by default (Local or a custom server can be picked in the popup). Install: download [`pulseproof-extension.zip`](https://amankumararyan--pulseproof-web.us-east.modal.run/pulseproof-extension.zip) from the website, unzip, and **Load unpacked** at `chrome://extensions` with Developer mode on. Rebuild the zip with `deploy/pack_extension.sh`.

## Run locally

```bash
cp .env.example .env          # add GEMINI_API_KEY (and optionally NVIDIA_API_KEY)
cd backend && uv venv --python 3.12 .venv && uv pip install -r requirements.txt
# model files: see the Dockerfile for the three download URLs and SHA-256 checksums (into backend/models/)
PYTHONPATH=. .venv/bin/uvicorn pulseproof.api:app --port 8000
cd ../frontend && npm install && npm run dev   # http://localhost:5173  (analyser: /app.html)
```

Or with Docker (website + API on one port):

```bash
docker build -t pulseproof .
docker run --rm -p 7860:7860 --env-file .env pulseproof   # http://localhost:7860
```

CLI: `cd backend && PYTHONPATH=. .venv/bin/python scripts/analyze.py video.mp4` · Evaluate the labelled clips: `scripts/eval_clips.py` · Tests: `cd backend && PYTHONPATH=. .venv/bin/pytest -q`

## Deploy (Modal)

```bash
modal token new
cd frontend && npm run build && cd ..
modal deploy deploy/modal_app.py
```

[`deploy/modal_app.py`](deploy/modal_app.py) builds the image (ffmpeg, Python deps, the three model files checked by SHA-256), sends `GEMINI_API_KEY` / `NVIDIA_API_KEY` from `.env` as a Modal secret, and serves the website and API from one container (4 CPU, 4 GB). The `Dockerfile` runs the same app anywhere else; `deploy/hf_space.py` targets Hugging Face Spaces (Docker Spaces need HF PRO).

## Repository layout

| Path | Contents |
|---|---|
| `backend/pulseproof/` | FastAPI app, the six models, measurement vote, agent debate |
| `backend/scripts/`, `backend/tests/` | CLI, experiments, tests |
| `frontend/` | Landing page (`index.html`) and analyser (`app.html`), Vite + TypeScript, no framework |
| `extension/` | Chrome/Brave MV3 extension |
| `video/` | HeyGen HyperFrames source of the 35-s explainer film |
| `deploy/`, `Dockerfile` | Modal and Docker / Hugging Face deployment |

## Privacy

Uploaded videos are deleted after analysis. The only third party that receives the clip is the Gemini API (video reasoner and the agents that watch the video). PulseProof gives evidence, not proof, and it can be wrong.

## Credits

Community Forensics ViT ([buildborderless/CommunityForensics-DeepfakeDet-ViT](https://huggingface.co/buildborderless/CommunityForensics-DeepfakeDet-ViT), MIT) · DINOv2-small ([onnx-community/dinov2-small](https://huggingface.co/onnx-community/dinov2-small), Apache-2.0) · MediaPipe Face Landmarker (Apache-2.0) · POS rPPG, Wang et al. 2017 · FakeCatcher, Ciftci et al. 2020 · ReStraV, Interno et al. 2025.

## License

[MIT](LICENSE)
