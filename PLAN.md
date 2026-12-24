# PulseProof: plan (v2)

**One line:** upload a video of a person. Two detectors examine it: a **biology model** (is there a real heartbeat in the skin?) and a **physics model** (does anything break physics or anatomy?). Then **three AI agents debate the evidence and vote**: real, AI-generated, or inconclusive. You see every model output and every agent argument live.

**Hackathon:** GenHacks, track "AI, Agentic Systems, Cybersecurity & Dev Tools". Deadline **Sun Dec 27, 3:30 AM IST**. Target submit Dec 26, 23:00 IST.

---

## Phase 1: website

### Pipeline

```
upload video
  │
  ├─ prepare (ffmpeg): probe, trim to ≤20 s, make a 4 fps low-res copy for the VLM
  │
  ├─ in parallel ───────────────────────────────────────────────┐
  │   A. Biology model        (our code, CPU, ~5-10 s)          │
  │   B1. Physics checks      (our code, CPU, ~2 s)             │
  │   B2. Physics reasoner    (Gemini video model, ~10-20 s)    │
  │   C. Provenance           (metadata + C2PA credentials, <1 s)│
  └──────────────────────────────────────────────────────────────┘
  │
  ├─ Debate: 3 agents, max 2 rounds, each sees all reports + key frames
  │
  └─ Vote → verdict + confidence + full transcript
```

### A. Biology model: "PulseProof Bio"

This is **not a neural network**. It is a signal-processing model built on published research, plus a small classifier trained on our clips:

1. **Face tracking:** MediaPipe Face Landmarker, 478 points per frame.
2. **Pulse extraction:** POS remote-photoplethysmography (Wang et al., *IEEE TBME* 2017) on **~24 skin patches** across the face, plus 4 background patches as a control.
3. **Evidence, per 8-second window** (the idea comes from FakeCatcher: Ciftci, Demir & Yin, *IEEE TPAMI* 2020):
   - pulse strength (signal-to-noise ratio) per patch
   - do the patches agree on one heart rate?
   - are their waves in phase? A real heartbeat reaches the whole face within a few milliseconds.
   - is the skin pulse stronger than any "pulse" in the background? If not, it's lighting or compression, not blood.
   - does the heart rate stay plausible (40–180 bpm) and change smoothly over time?
4. **Classifier:** logistic regression on those features, fitted on your labelled clips. Every feature's contribution is shown, so there's no black box.
5. **Quality gate:** face size, brightness, motion and compression strength decide when the honest answer is **"can't tell"**.

Reuses PulseCam's tested code (POS, filters, SNR, beat detection), ported to Python.

### B. Physics model: two parts

**B1. Measured physics checks (our code, deterministic):**

| Check | Real faces | Typical AI failure |
|---|---|---|
| **Rigid-head consistency:** fit a 3D rigid motion to bone-anchored landmarks (nose bridge, eye corners, forehead) | small leftover error | the face warps non-rigidly, especially at the face-swap boundary |
| **Blinks:** rate, duration, closing speed | 8–21 blinks/min, 100–400 ms each | too few, too regular, or impossibly fast |
| **Temporal jitter:** high-frequency landmark shake and boundary flicker | smooth | frame-to-frame flicker |
| **Lighting consistency:** face brightness vs. neck/background over time | change together | the face is lit on its own |

**B2. Physics reasoner (vision-language model with native video input):**
- **Primary: Google Gemini Flash** (video input, fast, free tier via AI Studio key).
- Prompt: list concrete violations with timestamps: gravity, object permanence, hands and fingers, teeth and tongue, hair, reflections, shadows, text, background warping, lip-sync. Return structured JSON, including "nothing found".
- **Fallback: NVIDIA Nemotron-3 Nano Omni** (accepts video) when NIM vision is healthy.

### C. Provenance (cheap, sometimes decisive)

- `ffprobe` metadata: encoder, creation software, odd frame rates
- **C2PA Content Credentials:** Sora, Adobe Firefly and some others sign their output. If present, it can say "made by AI" outright.

### D. The agents and the debate

Three agents with different jobs, and where possible **different model providers**, so they don't share the same blind spots:

| Agent | Role | Model |
|---|---|---|
| **Dr. Pulse** | Physiologist: argues from the biology report | NVIDIA Nemotron |
| **Newton** | Physicist: argues from the physics checks + reasoner + key frames | Gemini Flash |
| **Sherlock** | Forensic skeptic: checks provenance and visual artifacts, attacks the weakest argument | NVIDIA (a different model) or Gemini |

**Protocol (limits fixed):**
1. **Round 1, independent:** each agent writes its verdict (REAL / FAKE / UNSURE), confidence 0–100, and at most 3 pieces of evidence, each citing a report field. Max ~250 tokens.
2. **Early stop:** if all three agree with confidence ≥ 80, skip the debate. This saves time on clear cases.
3. **Round 2, rebuttal:** each agent sees the others' arguments, rebuts or changes its vote, and must say why.
4. **Vote:** a confidence-weighted vote with no extra LLM, so it's auditable. If agents split or confidence is low, the verdict is **Inconclusive**.
5. **Guardrails:** the agents must cite evidence that exists in the reports. A claim with no citation is dropped from the vote.

**The UI shows:** each model's report card, the agents' messages streaming in as chat bubbles with their votes and confidence, how votes changed between rounds, and the final tally.

### Architecture

- **Backend:** Python + FastAPI. OpenCV/ffmpeg decode, MediaPipe, numpy/scipy for the signal processing, async calls to Gemini and NVIDIA, results streamed to the browser with Server-Sent Events. The same code runs the **batch evaluation** over your clip folder, and serves the extension in phase 2.
- **Frontend:** Vite + TypeScript. Pages: **Upload → Analysis** (video with pulse-map overlay, model cards, live debate) and **Evaluation** (accuracy on labelled clips).
- **Keys** in `.env` (never committed): `GEMINI_API_KEY`, `NVIDIA_API_KEY`, and model names.
- **Privacy:** uploaded videos are deleted after analysis. Only the low-res 4 fps copy and key frames go to the model APIs.

### Speed (phase 1 → "make it fast")

| | First version | Target after optimizing |
|---|---|---|
| Biology + measured physics | ~10 s | ~3 s (analyse ≤12 s, downscale, process every 2nd frame for landmarks) |
| Physics reasoner | ~15 s | ~6 s (4 fps, 360p, structured short output) |
| Debate | ~15 s | ~5 s (early stop, parallel turns, token caps) |
| **Total** | **~45 s** | **~10–15 s** (all streamed, so the first results appear in ~3 s) |

Plus a cache by file hash, so the same video is never analysed twice.

---

## Phase 2: browser extension (only if phase 1 is done by Dec 26 morning)

- Chrome extension (Manifest V3) for Instagram Reels and YouTube Shorts.
- It finds the playing `<video>`, records ~10 s with `MediaRecorder` (or `tabCapture` if the page blocks it), and sends it to our API in **quick mode**: biology + measured physics only, no debate, ~3–5 s.
- A badge on the reel: **❤ pulse found** / **⚠ likely AI** / **? can't tell**. A "Full analysis" button opens the website with the debate.
- **Risk:** reels are filtered and heavily compressed, so many will come out "can't tell". We say so honestly.

---

## Data you collect

```
~/Documents/Hackathon/pulseproof-data/
  real/
  fake/faceswap/  fake/lipsync/  fake/generated/  fake/avatar/
  labels.csv      file, label, type, source_url, generator, notes
```

- Clips should be **15–30 s** of one continuous shot, one face mostly facing the camera, 720p or better, downloaded at original quality with `yt-dlp`.
- Get **at least 20 real + 20 fake**, spread across the fake types.
- Use matched pairs where possible: a fake of a person plus a real clip of the same person.
- Make the real clips varied: skin tones, lighting, some movement. Add 3–5 webcam clips of yourself.
- **30% held out** for the final accuracy number.

---

## Timeline (IST)

| When | Me | You |
|---|---|---|
| Dec 24 night | Repo; Python biology model (patch grid, evidence features); measured physics checks; CLI that runs on a folder | Gemini key into `.env`; collect clips |
| Dec 25 morning | Run on your clips, fit the classifier, tune the quality gate; Gemini physics reasoner | More clips of the weak type |
| Dec 25 afternoon | Agents + debate + vote, streaming; Analysis page UI | Test, tell me what's confusing |
| Dec 25 night | Evaluation page; speed pass; deploy | Webcam clips of yourself |
| Dec 26 morning | Phase 2 extension (time-boxed, 5 h) | |
| Dec 26 afternoon | Final accuracy on held-out clips, README | Record video, Devpost page |
| **Dec 26, 23:00** | | **Submit** |

## Checked on Dec 24, 21:50 IST

- NVIDIA lists `ai-synthetic-video-detector`, but it's gRPC and private-access only; not usable now.
- `cosmos-reason2-8b` (physics reasoning) returns "not found for account".
- NVIDIA vision calls (Nemotron Omni, Qwen4, Kimi) timed out or returned "content safety screening temporarily unavailable". Text calls work: Nemotron-3 Nano Omni answered in 2 s.
- So: **Gemini for video**, NVIDIA for text agents, NVIDIA vision as a fallback when it's healthy.
