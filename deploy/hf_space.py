"""
Deploy PulseProof (website + API in one Docker image) to a Hugging Face Space.

Prerequisite: `hf auth login` with a Write token. Then, from the repo root:
    ~/.local/share/uv/tools/huggingface-hub/bin/python deploy/hf_space.py [space-name]

Uploads only what the Dockerfile needs, sets GEMINI_API_KEY / NVIDIA_API_KEY from .env as
Space *secrets* (never written to the repo), and prints the public URL.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
import shutil

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parent.parent
NAME = sys.argv[1] if len(sys.argv) > 1 else "pulseproof"

SPACE_README = """---
title: PulseProof
emoji: 🫀
colorFrom: gray
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: Deepfake detection from biology + physics, with an AI debate
---

# PulseProof

Does this face have a heartbeat? Six models (rPPG pulse, measured physics, Gemini video reasoner,
pixel-artifact ViT, DINOv2 motion path, provenance) examine a video, then three AI agents debate
the evidence and vote. Open the app and upload a 10–30 s clip of a person.

Source and details: see the project repository.
"""

KEEP = ["Dockerfile", ".dockerignore", "backend/requirements.txt", "backend/pulseproof", "frontend"]
SKIP_DIRS = {"node_modules", "dist", "__pycache__", ".venv"}
SECRETS = ["GEMINI_API_KEY", "NVIDIA_API_KEY"]
VARIABLES = ["GEMINI_MODEL", "NVIDIA_AGENT_MODEL"]


def read_env() -> dict[str, str]:
    out = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def stage(dst: Path) -> None:
    for rel in KEEP:
        src = ROOT / rel
        if src.is_dir():
            shutil.copytree(src, dst / rel, ignore=lambda d, names: [n for n in names if n in SKIP_DIRS or n.endswith(".pyc")])
        else:
            (dst / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst / rel)
    (dst / "README.md").write_text(SPACE_README)


def main() -> None:
    api = HfApi()
    user = api.whoami()["name"]
    repo = f"{user}/{NAME}"
    api.create_repo(repo, repo_type="space", space_sdk="docker", exist_ok=True)
    env = read_env()
    for k in SECRETS:
        if env.get(k):
            api.add_space_secret(repo, k, env[k])
            print(f"secret set: {k}")
    for k in VARIABLES:
        if env.get(k):
            api.add_space_variable(repo, k, env[k])
    with tempfile.TemporaryDirectory() as d:
        stage(Path(d))
        api.upload_folder(repo_id=repo, repo_type="space", folder_path=d, commit_message="Deploy PulseProof")
    sub = repo.replace("/", "-").replace("_", "-").lower()
    print(f"Space:   https://huggingface.co/spaces/{repo}")
    print(f"App URL: https://{sub}.hf.space")


if __name__ == "__main__":
    main()
