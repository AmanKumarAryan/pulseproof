# PulseProof

Upload a video of a person. PulseProof checks whether the face has a real heartbeat and obeys physics, then three AI agents debate the evidence and vote: **real**, **AI-generated**, or **inconclusive**. Every model output and every agent argument is shown live.

## How it works

| Step | What | Runs on |
|---|---|---|
| Biology model | MediaPipe face mesh (478 points) → POS rPPG pulse from 24 skin patches + 4 background controls → phase coherence, rate agreement, background leakage → logistic score | CPU, our code |
| Measured physics | Rigid-skull stability, blink dynamics, temporal smoothness, face-vs-head optical flow, lighting consistency | CPU, our code |
| Video physics reasoner | Gemini watches the clip and lists physical/anatomical impossibilities with timestamps | Gemini API |
| Pixel-artifact detector | Community Forensics ViT (CVPR 2025, 4,803 generators) on 16 sampled frames | CPU, local ONNX |
| Temporal straightness | DINOv2-small embeddings of six 2-s clips; curvature of the frame-to-frame trajectory (after ReStraV, NeurIPS 2025). Provisional threshold | CPU, local ONNX |
| Provenance | ffprobe metadata + scan for C2PA / generator markers | CPU |
| Measurement vote | Deterministic weighted vote from the models above, 60% of the verdict | our code |
| Debate | Dr. Pulse (physiologist), Newton (physicist, watches the video), Sherlock (forensic skeptic). Round 1 independent, early stop if unanimous, round 2 rebuttals, confidence-weighted vote (40% of the verdict); claims must cite evidence IDs | NVIDIA NIM + Gemini |

## Run locally

```bash
cp .env.example .env          # add GEMINI_API_KEY and NVIDIA_API_KEY
cd backend && uv venv --python 3.12 .venv && uv pip install -r requirements.txt
PYTHONPATH=. .venv/bin/uvicorn pulseproof.api:app --port 8000
cd ../frontend && npm install && npm run dev   # http://localhost:5173
```

CLI: `cd backend && PYTHONPATH=. .venv/bin/python scripts/analyze.py video.mp4`

Uploaded videos are deleted after analysis. PulseProof gives evidence, not proof.

## Deploy (Hugging Face Space, free CPU)

One Docker image serves the website and the API on port 7860. Model weights are downloaded from their public sources at build time and checked against SHA-256.

```bash
docker build --network=host -t pulseproof .          # optional local test
docker run --rm -p 7860:7860 --env-file .env pulseproof
hf auth login                                         # Write token
~/.local/share/uv/tools/huggingface-hub/bin/python deploy/hf_space.py pulseproof
```

`deploy/hf_space.py` uploads only what the Dockerfile needs and sets `GEMINI_API_KEY` / `NVIDIA_API_KEY` from `.env` as Space secrets.
