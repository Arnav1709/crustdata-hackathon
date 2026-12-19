"""Crustdata REST client. Returns parsed JSON or None; never raises."""

import logging
import time
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app import llm
from app.config import settings
from app.events import emit

log = logging.getLogger(__name__)


def post(
    path: str,
    body: dict,
    *,
    db: Session | None = None,
    shop_id: int | None = None,
    timeout: float = 15.0,
) -> Any | None:
    """Parsed JSON (dict or list) or None. One retry on 5xx/timeout, none on 4xx.

    With db, emits crustdata.call per attempt.
    """
    if not settings.CRUSTDATA_API_KEY:
        return None
    headers = {
        "authorization": f"Bearer {settings.CRUSTDATA_API_KEY}",
        "x-api-version": settings.CRUSTDATA_API_VERSION,
        "content-type": "application/json",
    }
    url = settings.CRUSTDATA_BASE_URL.rstrip("/") + path
    for attempt in range(2):
        started = time.perf_counter()
        status: int | str
        credits = None
        try:
            resp = llm.client().post(url, json=body, headers=headers, timeout=timeout)
            status = resp.status_code
            credits = _credits(resp)
        except httpx.HTTPError as exc:
            resp, status = None, type(exc).__name__
        ms = round((time.perf_counter() - started) * 1000)
        if db is not None:
            payload = {"path": path, "status": status, "ms": ms}
            if credits is not None:
                payload["credits"] = credits
            emit(db, shop_id, "crustdata.call", payload)
        if resp is not None and resp.status_code < 400:
            try:
                return resp.json()
            except ValueError:
                log.warning("crustdata %s returned non-JSON", path)
                return None
        retryable = resp is None or resp.status_code >= 500
        log.warning("crustdata %s failed: %s (attempt %d)", path, status, attempt + 1)
        if not retryable:
            return None
    return None


def _credits(resp: httpx.Response) -> float | None:
    try:
        return float(resp.headers["x-credits-used"])
    except (KeyError, ValueError):
        return None
