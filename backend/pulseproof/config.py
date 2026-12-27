from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(ROOT / ".env")
load_dotenv(ROOT / "backend" / ".env")


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip().strip('"').strip("'")


GEMINI_API_KEY = lambda: env("GEMINI_API_KEY")  # noqa: E731  (read lazily so a key added later is picked up on restart)
NVIDIA_API_KEY = lambda: env("NVIDIA_API_KEY")  # noqa: E731
GEMINI_MODEL = env("GEMINI_MODEL", "gemini-3-flash-preview")
GEMINI_FAST_MODEL = env("GEMINI_FAST_MODEL", "gemini-flash-lite-latest")
GEMINI_FALLBACKS = [m for m in env("GEMINI_FALLBACKS", "gemini-3-flash-preview,gemini-flash-lite-latest,gemini-3.5-flash").split(",") if m]
NVIDIA_BASE = env("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
# All three agents run on Gemini; NVIDIA is the fallback when no Gemini key is set.
DR_PULSE_MODEL = env("DR_PULSE_MODEL", GEMINI_FAST_MODEL)
NEWTON_MODEL = env("NEWTON_MODEL", GEMINI_MODEL)
SHERLOCK_MODEL = env("SHERLOCK_MODEL", GEMINI_MODEL)
NVIDIA_AGENT_MODEL = env("NVIDIA_AGENT_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning")
MAX_SECONDS = float(env("MAX_SECONDS", "30"))
MAX_UPLOAD_MB = int(env("MAX_UPLOAD_MB", "200"))
DEBATE_ROUNDS = int(env("DEBATE_ROUNDS", "2"))
AGENT_TIMEOUT = float(env("AGENT_TIMEOUT", "25"))  # per model attempt; then the next fallback is tried
UPLOAD_DIR = Path(env("UPLOAD_DIR")) if env("UPLOAD_DIR") else ROOT / "backend" / "uploads"
MAX_CONCURRENT_JOBS = max(1, int(env("MAX_CONCURRENT_JOBS", "1")))  # one job at a time finishes each one sooner on a laptop
STATIC_DIR = env("STATIC_DIR")  # built frontend (frontend/dist); empty in dev, where Vite serves it
MAX_PER_IP_HOUR = int(env("MAX_PER_IP_HOUR", "12"))
MAX_PER_DAY = int(env("MAX_PER_DAY", "150"))
