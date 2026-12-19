"""LLM, vision and speech clients. Every call has a timeout and returns None on failure."""

import base64
import hashlib
import json
import logging
import re
from typing import Any

import httpx

from app.config import settings

log = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
SARVAM_URL = "https://api.sarvam.ai/speech-to-text"

_client: httpx.Client | None = None
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")
_THINK = re.compile(r"<think>.*?</think>", re.S)


def client() -> httpx.Client:
    """Shared client: keep-alive saves a TLS handshake per call on the voice fast path."""
    global _client
    if _client is None:
        _client = httpx.Client(
            limits=httpx.Limits(max_keepalive_connections=10, keepalive_expiry=120)
        )
    return _client


def parse_json(text: str | None) -> Any | None:
    if not text:
        return None
    text = _FENCE.sub("", _THINK.sub("", text).strip()).strip()
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if 0 <= start < end:
            try:
                return json.loads(text[start : end + 1])
            except ValueError:
                pass
    return None


def _post(name: str, url: str, *, timeout: float, **kwargs) -> dict | None:
    try:
        resp = client().post(url, timeout=timeout, **kwargs)
    except httpx.HTTPError as exc:
        log.warning("%s call failed: %s", name, type(exc).__name__)
        return None
    if resp.status_code >= 400:
        log.warning("%s call failed: HTTP %s", name, resp.status_code)
        return None
    try:
        return resp.json()
    except ValueError:
        log.warning("%s returned non-JSON", name)
        return None


def _groq_chat(system: str, user: str, timeout: float) -> Any | None:
    body = {
        "model": settings.GROQ_LLM_MODEL,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    headers = {"authorization": f"Bearer {settings.GROQ_API_KEY}"}
    data = _post(
        "groq chat", f"{GROQ_URL}/chat/completions", timeout=timeout, json=body, headers=headers
    )
    try:
        return parse_json(data["choices"][0]["message"]["content"]) if data else None
    except (KeyError, IndexError, TypeError):
        log.warning("groq chat: unexpected response shape")
        return None


def _gemini(parts: list[dict], timeout: float) -> Any | None:
    body = {
        "model": settings.GEMINI_MODEL,
        "input": parts,
        "generation_config": {"temperature": 0, "thinking_level": "minimal"},
    }
    headers = {"x-goog-api-key": settings.GEMINI_API_KEY}
    data = _post("gemini", GEMINI_URL, timeout=timeout, json=body, headers=headers)
    if not data:
        return None
    for step in data.get("steps") or []:
        if step.get("type") == "model_output":
            text = "".join(c.get("text", "") for c in step.get("content") or [])
            return parse_json(text)
    log.warning("gemini: no model output")
    return None


GEMINI_FALLBACK_TIMEOUT = 8.0  # Gemini text takes ~3.3 s, too slow for Groq's budget


def chat_json(system: str, user: str, *, timeout: float = 3.0) -> Any | None:
    """JSON-object completion: Groq first (timeout), Gemini as fallback (its own longer timeout)."""
    result = None
    if settings.GROQ_API_KEY:
        result = _groq_chat(system, user, timeout)
    if result is None and settings.GEMINI_API_KEY:
        prompt = f"{system}\n\nReply only with JSON.\n\n{user}"
        result = _gemini([{"type": "text", "text": prompt}], max(timeout, GEMINI_FALLBACK_TIMEOUT))
    return result


def vision_json(prompt: str, image: bytes, mime: str, *, timeout: float = 25.0) -> Any | None:
    result = None
    if settings.GEMINI_API_KEY:
        parts = [
            {"type": "text", "text": f"{prompt}\n\nReply only with JSON."},
            {"type": "image", "data": base64.b64encode(image).decode(), "mime_type": mime},
        ]
        result = _gemini(parts, timeout)
    if result is None:
        result = _recorded(image, "vision")
    return result


def transcribe(
    audio: bytes,
    filename: str,
    *,
    language: str = "hi",
    prompt: str | None = None,
    timeout: float = 4.0,
    model: str | None = None,
) -> str | None:
    """Groq Whisper, then Sarvam if keyed, then (DEMO_MODE) the recorded transcript."""
    text = None
    if settings.GROQ_API_KEY:
        form = {"model": model or settings.GROQ_STT_MODEL, "language": language, "temperature": "0"}
        if prompt:
            form["prompt"] = prompt
        data = _post(
            "groq stt",
            f"{GROQ_URL}/audio/transcriptions",
            timeout=timeout,
            data=form,
            files={"file": (filename, audio)},
            headers={"authorization": f"Bearer {settings.GROQ_API_KEY}"},
        )
        text = (data or {}).get("text")
    if not text and settings.SARVAM_API_KEY:
        data = _post(
            "sarvam stt",
            SARVAM_URL,
            timeout=timeout,
            data={"model": "saarika:v2.5", "language_code": f"{language}-IN"},
            files={"file": (filename, audio)},
            headers={"api-subscription-key": settings.SARVAM_API_KEY},
        )
        text = (data or {}).get("transcript")
    if not text:
        text = _recorded(audio, "transcript")
    return text.strip() if isinstance(text, str) and text.strip() else None


def _recorded(data: bytes, field: str) -> Any | None:
    """DEMO_MODE fallback: DATA_DIR/demo/recorded.json keyed by sha256 of the file bytes."""
    if not settings.DEMO_MODE:
        return None
    path = settings.DATA_DIR / "demo" / "recorded.json"
    try:
        recorded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return (recorded.get(hashlib.sha256(data).hexdigest()) or {}).get(field)
