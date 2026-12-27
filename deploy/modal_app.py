"""
Deploy PulseProof (website + API) on Modal.

    cd frontend && npm run build && cd ..        # the site is served from frontend/dist
    modal deploy deploy/modal_app.py             # prints the public URL

One container serves everything: jobs and their event streams live in memory, so
max_containers=1 keeps every request on the same box. It scales to zero after
SCALEDOWN seconds without traffic; the next visit cold-starts in about 20-40 s.
GEMINI_API_KEY / NVIDIA_API_KEY are read from the local .env and stored as a Modal secret.
"""

from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parent.parent
SCALEDOWN = 5 * 60  # keep the box warm 5 min after the last request (keeps idle cost low)

MODELS = [
    ("community_forensics_vit.onnx", "https://huggingface.co/buildborderless/CommunityForensics-DeepfakeDet-ViT/resolve/main/onnx/model.onnx",
     "a42c7d740fbb345ba9a26d469b22f301d73089ce3c6da993877ed2b6965a8ba1"),
    ("dinov2_small.onnx", "https://huggingface.co/onnx-community/dinov2-small/resolve/main/onnx/model.onnx",
     "f22797eabf810a75e41de68d378541ebea372122b25c4ce3ef25ff618250c20a"),
    ("face_landmarker.task", "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
     "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"),
]
fetch = " && ".join(f"curl -fsSL -o /app/backend/models/{n} {u} && echo '{h}  /app/backend/models/{n}' | sha256sum -c -"
                    for n, u, h in MODELS)

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg", "libgl1", "libglib2.0-0", "libegl1", "libgles2", "curl", "ca-certificates")
    .pip_install_from_requirements(str(ROOT / "backend" / "requirements.txt"))
    .run_commands("mkdir -p /app/backend/models /tmp/pulseproof-uploads", fetch)
    .env({"PYTHONPATH": "/app/backend", "STATIC_DIR": "/app/site", "UPLOAD_DIR": "/tmp/pulseproof-uploads",
          "MAX_CONCURRENT_JOBS": "1", "MAX_UPLOAD_MB": "100", "GLOG_minloglevel": "2"})
    .add_local_dir(str(ROOT / "backend" / "pulseproof"), "/app/backend/pulseproof", ignore=["__pycache__", "*.pyc"])
    .add_local_dir(str(ROOT / "frontend" / "dist"), "/app/site")
)

app = modal.App("pulseproof", image=image)
secrets = [modal.Secret.from_dotenv(str(ROOT))]


@app.function(cpu=4.0, memory=4096, timeout=900, max_containers=1, scaledown_window=SCALEDOWN, secrets=secrets)
@modal.concurrent(max_inputs=50)
@modal.asgi_app()
def web():
    from pulseproof.api import app as fastapi_app
    return fastapi_app
