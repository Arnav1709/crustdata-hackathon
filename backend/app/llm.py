"""LLM, vision and speech clients. Every call has a timeout and returns None on failure."""

import base64
import hashlib
import json
import logging
import re
import time
from typing import Any

import httpx

from app.config import settings

log = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
SARVAM_URL = "https://api.sarvam.ai/speech-to-text"

# Groq's free tier caps each model at 100 requests/day, so a 429 moves on to the next model.
CHAT_FALLBACKS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
STT_FALLBACKS = ("whisper-large-v3",)

_client: httpx.Client | None = None
_exhausted: dict[str, float] = {}  # Groq model -> monotonic time it may be tried again
_DURATION = re.compile(r"([\d.]+)(ms|h|m|s)")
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


def _send(name: str, url: str, *, timeout: float, **kwargs) -> httpx.Response | None:
    try:
        return client().post(url, timeout=timeout, **kwargs)
    except httpx.HTTPError as exc:
        log.warning("%s call failed: %s", name, type(exc).__name__)
        return None


def _json(name: str, resp: httpx.Response | None) -> dict | None:
    if resp is None:
        return None
    if resp.status_code >= 400:
        log.warning("%s call failed: HTTP %s", name, resp.status_code)
        return None
    try:
        return resp.json()
    except ValueError:
        log.warning("%s returned non-JSON", name)
        return None


def _post(name: str, url: str, *, timeout: float, **kwargs) -> dict | None:
    return _json(name, _send(name, url, timeout=timeout, **kwargs))


def _seconds(value: str | None) -> float:
    """Groq reset headers: "7.66s", "2m59.56s", "1h2m3s", "250ms"; retry-after is plain seconds."""
    if not value:
        return 0.0
    try:
        return float(value)
    except ValueError:
        pass
    scale = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
    return sum(float(n) * scale[unit] for n, unit in _DURATION.findall(value))


def _rate_limited(model: str, headers: httpx.Headers) -> None:
    wait = _seconds(headers.get("retry-after"))
    if headers.get("x-ratelimit-remaining-requests") == "0":
        wait = max(wait, _seconds(headers.get("x-ratelimit-reset-requests")))
    wait = wait or 60.0
    _exhausted[model] = time.monotonic() + wait
    log.warning("groq %s rate-limited; skipping it for %.0f s", model, wait)


def _groq(name: str, path: str, models: list[str], timeout: float, request) -> dict | None:
    """First model that isn't rate-limited; a 429 moves on to the next within the same timeout."""
    deadline = time.monotonic() + timeout
    for model in models:
        if _exhausted.get(model, 0.0) > time.monotonic():
            continue
        left = deadline - time.monotonic()
        if left < 0.2:
            break
        resp = _send(name, f"{GROQ_URL}{path}", timeout=left, **request(model))
        if resp is not None and resp.status_code == 429:
            _rate_limited(model, resp.headers)
            continue
        return _json(f"{name} {model}", resp)
    return None


def _models(first: str, fallbacks: tuple[str, ...]) -> list[str]:
    return [first, *(m for m in fallbacks if m != first)]


def _groq_chat(system: str, user: str, timeout: float) -> Any | None:
    def request(model: str) -> dict:
        body = {
            "model": model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if model.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = "low"
        return {"json": body, "headers": {"authorization": f"Bearer {settings.GROQ_API_KEY}"}}

    models = _models(settings.GROQ_LLM_MODEL, CHAT_FALLBACKS)
    data = _groq("groq chat", "/chat/completions", models, timeout, request)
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
    """Groq Whisper (next model on a 429), Sarvam if keyed, then (DEMO_MODE) the recording."""
    text = None
    if settings.GROQ_API_KEY:

        def request(model: str) -> dict:
            form = {"model": model, "language": language, "temperature": "0"}
            if prompt:
                form["prompt"] = prompt
            return {
                "data": form,
                "files": {"file": (filename, audio)},
                "headers": {"authorization": f"Bearer {settings.GROQ_API_KEY}"},
            }

        models = [model] if model else _models(settings.GROQ_STT_MODEL, STT_FALLBACKS)
        data = _groq("groq stt", "/audio/transcriptions", models, timeout, request)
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
