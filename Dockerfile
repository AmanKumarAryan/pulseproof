# PulseProof: website + API in one image. Built for Hugging Face Spaces (Docker SDK, port 7860), runs anywhere.

# ---- 1. build the website ----
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- 2. API + models ----
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 libegl1 libgles2 curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# Spaces run the container as uid 1000.
RUN useradd -m -u 1000 app
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Model weights come from their public sources (pinned by SHA-256), not from git.
RUN mkdir -p models && \
    curl -fsSL -o models/community_forensics_vit.onnx https://huggingface.co/buildborderless/CommunityForensics-DeepfakeDet-ViT/resolve/main/onnx/model.onnx && \
    curl -fsSL -o models/dinov2_small.onnx https://huggingface.co/onnx-community/dinov2-small/resolve/main/onnx/model.onnx && \
    curl -fsSL -o models/face_landmarker.task https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task && \
    echo "a42c7d740fbb345ba9a26d469b22f301d73089ce3c6da993877ed2b6965a8ba1  models/community_forensics_vit.onnx" | sha256sum -c - && \
    echo "f22797eabf810a75e41de68d378541ebea372122b25c4ce3ef25ff618250c20a  models/dinov2_small.onnx" | sha256sum -c - && \
    echo "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff  models/face_landmarker.task" | sha256sum -c -

COPY backend/pulseproof ./pulseproof
COPY --from=web /web/dist /app/site
RUN mkdir -p /tmp/pulseproof-uploads && chown -R app:app /app /tmp/pulseproof-uploads

USER app
ENV PYTHONPATH=/app/backend STATIC_DIR=/app/site UPLOAD_DIR=/tmp/pulseproof-uploads \
    MAX_CONCURRENT_JOBS=1 MAX_UPLOAD_MB=100 GLOG_minloglevel=2 PYTHONUNBUFFERED=1
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD curl -fs http://127.0.0.1:7860/api/health || exit 1
CMD ["uvicorn", "pulseproof.api:app", "--host", "0.0.0.0", "--port", "7860", "--proxy-headers", "--forwarded-allow-ips", "*"]
