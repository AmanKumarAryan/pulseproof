"""Thin async clients for Gemini (video-capable) and NVIDIA NIM (OpenAI-compatible)."""

from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import dataclass

import httpx

from . import config


class LLMError(RuntimeError):
    pass


@dataclass
class Reply:
    text: str
    thinking: str
    model: str
    ms: int


def parse_json(text: str) -> dict:
    """Extract the first JSON object from model output (handles ```json fences and stray prose)."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    cand = m.group(1) if m else text
    start = cand.find("{")
    if start < 0:
        raise LLMError("no JSON object in reply")
    depth = 0
    for i, ch in enumerate(cand[start:], start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(cand[start:i + 1])
    raise LLMError("unterminated JSON in reply")


RETRYABLE = {429, 500, 503, 504}


async def gemini(prompt: str, *, video: bytes | None = None, images: list[bytes] | None = None, json_mode: bool = True,
                 max_tokens: int = 2048, thinking_budget: int = 1024, fps: float | None = None,
                 timeout: float | None = None, model: str | None = None, system: str | None = None,
                 fallback: bool = True) -> Reply:
    """Call Gemini. On overload/quota errors, falls back through GEMINI_FALLBACKS (unless fallback=False)."""
    key = config.GEMINI_API_KEY()
    if not key:
        raise LLMError("GEMINI_API_KEY is not set")
    parts: list[dict] = []
    if video is not None:
        part: dict = {"inline_data": {"mime_type": "video/mp4", "data": base64.b64encode(video).decode()}}
        if fps:
            part["video_metadata"] = {"fps": fps}
        parts.append(part)
    for img in images or []:
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(img).decode()}})
    parts.append({"text": prompt})
    gen: dict = {"temperature": 0.3, "maxOutputTokens": max_tokens,
                 "thinkingConfig": {"thinkingBudget": thinking_budget, "includeThoughts": True}}
    if json_mode:
        gen["responseMimeType"] = "application/json"
    body: dict = {"contents": [{"role": "user", "parts": parts}], "generationConfig": gen}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    chain = [model or config.GEMINI_MODEL]
    if fallback:
        chain += [m for m in config.GEMINI_FALLBACKS if m != chain[0]]
    errors = []
    async with httpx.AsyncClient(timeout=timeout or config.AGENT_TIMEOUT) as c:
        for m in chain:
            t0 = time.monotonic()
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
            try:
                r = await c.post(url, json=body, headers={"x-goog-api-key": key})
            except httpx.TimeoutException:
                errors.append(f"{m}: timeout")
                continue
            except httpx.TransportError as e:  # DNS / connection failure: try the next model, never crash the job
                errors.append(f"{m}: network error ({type(e).__name__})")
                continue
            if r.status_code in RETRYABLE:
                errors.append(f"{m}: HTTP {r.status_code}")
                continue
            if r.status_code != 200:
                raise LLMError(f"Gemini {m} HTTP {r.status_code}: {r.text[:300]}")
            data = r.json()
            try:
                cparts = data["candidates"][0]["content"]["parts"]
            except (KeyError, IndexError):
                reason = (data.get("candidates") or [{}])[0].get("finishReason") or data.get("promptFeedback")
                raise LLMError(f"Gemini {m} returned no content ({reason})")
            text = "".join(p.get("text", "") for p in cparts if not p.get("thought"))
            thinking = "".join(p.get("text", "") for p in cparts if p.get("thought"))
            return Reply(text, thinking, m, int((time.monotonic() - t0) * 1000))
    raise LLMError("All Gemini models failed (busy, out of quota or unreachable): " + "; ".join(errors))


async def nvidia(model: str, system: str, prompt: str, *, max_tokens: int = 1500, timeout: float | None = None) -> Reply:
    key = config.NVIDIA_API_KEY()
    if not key:
        raise LLMError("NVIDIA_API_KEY is not set")
    body = {"model": model, "max_tokens": max_tokens, "temperature": 0.4,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=timeout or config.AGENT_TIMEOUT) as c:
            r = await c.post(f"{config.NVIDIA_BASE}/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as e:
        raise LLMError(f"NVIDIA network error ({type(e).__name__})") from e
    if r.status_code != 200:
        raise LLMError(f"NVIDIA HTTP {r.status_code}: {r.text[:300]}")
    msg = r.json()["choices"][0]["message"]
    text = msg.get("content") or ""
    thinking = msg.get("reasoning_content") or msg.get("reasoning") or ""
    m = re.search(r"<think>(.*?)</think>", text, flags=re.S)
    if m:
        thinking = thinking or m.group(1).strip()
        text = text.replace(m.group(0), "")
    return Reply(text.strip(), thinking.strip(), model, int((time.monotonic() - t0) * 1000))
