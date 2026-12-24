# PulseProof

Upload a video of a person. PulseProof checks whether the face has a real heartbeat and obeys physics, then three AI agents debate the evidence and vote: **real**, **AI-generated**, or **inconclusive**. Every model output and every agent argument is shown live.

## How it works

| Step | What | Runs on |
|---|---|---|
| Biology model | MediaPipe face mesh (478 points) → POS rPPG pulse from 24 skin patches + 4 background controls → phase coherence, rate agreement, background leakage → logistic score | CPU, our code |
| Measured physics | Rigid-skull stability, blink dynamics, temporal smoothness, face-vs-head optical flow, lighting consistency | CPU, our code |
| Video physics reasoner | Gemini watches the clip and lists physical/anatomical impossibilities with timestamps | Gemini API |
| Provenance | ffprobe metadata + scan for C2PA / generator markers | CPU |
| Debate | Dr. Pulse (physiologist), Newton (physicist, watches the video), Sherlock (forensic skeptic). Round 1 independent, early stop if unanimous, round 2 rebuttals, confidence-weighted vote; claims must cite evidence IDs | NVIDIA NIM + Gemini |

## Run locally

```bash
cp .env.example .env          # add GEMINI_API_KEY and NVIDIA_API_KEY
cd backend && uv venv --python 3.12 .venv && uv pip install -r requirements.txt
PYTHONPATH=. .venv/bin/uvicorn pulseproof.api:app --port 8000
cd ../frontend && npm install && npm run dev   # http://localhost:5173
```

CLI: `cd backend && PYTHONPATH=. .venv/bin/python scripts/analyze.py video.mp4`

Uploaded videos are deleted after analysis. PulseProof gives evidence, not proof.
