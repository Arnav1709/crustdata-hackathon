"""Telegram Bot API over httpx. Calls never raise and never log the token."""

import asyncio
import json
import logging
import re

import httpx

log = logging.getLogger(__name__)

API_URL = "https://api.telegram.org"
MAX_RETRY_AFTER_S = 30
_TOKEN = re.compile(r"bot\d+:[\w-]+")
_PHONE = re.compile(r"\d{4,}(\d{4})")


def redact(text: str) -> str:
    """Bot token removed; phone-like digit runs (wa.me links, VPAs) masked to the last 4."""
    return _PHONE.sub(r"…\1", _TOKEN.sub("bot<redacted>", text))


class Bot:
    def __init__(self, token: str, http: httpx.AsyncClient):
        self._token = token
        self.http = http

    async def call(
        self,
        method: str,
        params: dict | None = None,
        *,
        timeout: float = 10.0,
        attempts: int = 3,
        files: dict | None = None,
    ) -> dict:
        """Telegram's response body; network failures become {"ok": False, "description": ...}.

        A 429 waits retry_after and tries again, up to `attempts` calls in total.
        `files` switches to multipart, where nested params travel as JSON strings."""
        url = f"{API_URL}/bot{self._token}/{method}"
        params = params or {}
        if files:
            form = {k: v if isinstance(v, str) else json.dumps(v) for k, v in params.items()}
        body: dict = {}
        for attempt in range(attempts):
            try:
                if files:
                    resp = await self.http.post(url, data=form, files=files, timeout=timeout)
                else:
                    resp = await self.http.post(url, json=params, timeout=timeout)
                body = resp.json()
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("telegram %s failed: %s", method, type(exc).__name__)
                return {"ok": False, "description": type(exc).__name__}
            if not isinstance(body, dict):
                body = {"ok": False, "description": f"HTTP {resp.status_code}"}
            if body.get("ok"):
                return body
            retry_after = (body.get("parameters") or {}).get("retry_after")
            if body.get("error_code") == 429 and retry_after and attempt < attempts - 1:
                await asyncio.sleep(min(float(retry_after), MAX_RETRY_AFTER_S))
                continue
            break
        log.warning("telegram %s failed: %s", method, redact(str(body.get("description"))))
        return body

    async def download(self, file_id: str, *, max_bytes: int) -> bytes | None:
        info = await self.call("getFile", {"file_id": file_id})
        path = (info.get("result") or {}).get("file_path")
        if not path:
            return None
        try:
            resp = await self.http.get(f"{API_URL}/file/bot{self._token}/{path}", timeout=30.0)
        except httpx.HTTPError as exc:
            log.warning("telegram download failed: %s", type(exc).__name__)
            return None
        if resp.status_code != 200 or len(resp.content) > max_bytes:
            log.warning(
                "telegram download failed: HTTP %s, %d bytes", resp.status_code, len(resp.content)
            )
            return None
        return resp.content
