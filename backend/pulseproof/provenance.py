"""File metadata and embedded content credentials. Cheap and sometimes decisive."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

GENERATOR_HINTS = {
    b"c2pa": "C2PA content-credentials manifest present",
    b"contentauth": "Content Authenticity Initiative data present",
    b"OpenAI": "mentions OpenAI (Sora)",
    b"Sora": "mentions Sora",
    b"Google Veo": "mentions Google Veo",
    b"SynthID": "mentions SynthID watermark",
    b"Runway": "mentions Runway",
    b"Kling": "mentions Kling",
    b"HeyGen": "mentions HeyGen",
    b"Synthesia": "mentions Synthesia",
    b"Pika": "mentions Pika",
    b"Luma": "mentions Luma",
    b"Hailuo": "mentions Hailuo/MiniMax",
}


def probe(path: Path) -> dict:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                             capture_output=True, text=True, timeout=20, check=True).stdout
        return json.loads(out)
    except (subprocess.SubprocessError, json.JSONDecodeError):
        return {}


def scan(path: Path, limit: int = 256 * 1024 * 1024) -> list[str]:
    """Look for generator names / C2PA markers in the raw bytes (metadata boxes live at the start or end)."""
    found: set[str] = set()
    size = path.stat().st_size
    chunk = 4 * 1024 * 1024
    with path.open("rb") as f:
        regions = [(0, min(size, chunk))]
        if size > chunk:
            regions.append((max(0, size - chunk), size))
        for a, b in regions:
            if a >= limit:
                break
            f.seek(a)
            data = f.read(b - a)
            for marker, desc in GENERATOR_HINTS.items():
                if marker in data:
                    found.add(desc)
    return sorted(found)


def analyse(path: Path) -> dict:
    info = probe(path)
    fmt = info.get("format", {})
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    vstreams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    v = vstreams[0] if vstreams else {}
    vtags = {k.lower(): str(val) for k, val in (v.get("tags") or {}).items()}
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
    markers = scan(path)
    findings = []
    encoder = tags.get("encoder") or vtags.get("encoder") or ""
    software = tags.get("software") or tags.get("com.apple.quicktime.software") or ""
    if markers:
        findings.extend(markers)
    if "lavf" in encoder.lower():
        findings.append("re-encoded with FFmpeg (common for downloads and edits; not proof of AI)")
    if tags.get("com.apple.quicktime.make") or tags.get("com.android.version") or tags.get("com.apple.quicktime.model"):
        findings.append("camera/phone maker tags present (" + ", ".join(
            x for x in [tags.get("com.apple.quicktime.make"), tags.get("com.apple.quicktime.model"), tags.get("com.android.version") and "Android"] if x) + ")")
    if not has_audio:
        findings.append("no audio track")
    strong_ai = any(m for m in markers if "C2PA" not in m and "Content Authenticity" not in m)
    return {
        "model": "Provenance (ffprobe metadata + embedded credential scan)",
        "container": fmt.get("format_name"),
        "codec": v.get("codec_name"),
        "resolution": f"{v.get('width')}x{v.get('height')}" if v else None,
        "fps": v.get("avg_frame_rate"),
        "duration_s": round(float(fmt.get("duration", 0) or 0), 1),
        "encoder": encoder or None,
        "software": software or None,
        "creation_time": tags.get("creation_time"),
        "has_audio": has_audio,
        "findings": findings,
        "ai_marker": strong_ai,
        "summary": ("Generator name found in file: " + ", ".join(markers)) if strong_ai
        else ("Content credentials present (may describe AI or camera origin)" if markers
              else "No generator or credential markers found (absence proves nothing: most platforms strip metadata)."),
    }
