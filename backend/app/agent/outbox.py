"""Every outbound message becomes a chat.message event; channel adapters send from the bus."""

import base64
from dataclasses import asdict

from sqlalchemy.orm import Session

from app.agent.types import Button, Reply
from app.events import emit
from app.models import Event, Shop


def button_dict(button: Button) -> dict:
    return {k: v for k, v in asdict(button).items() if v is not None}


def deliver(
    db: Session,
    shop: Shop,
    replies: list[Reply],
    *,
    channel: str | None = None,
    latency_ms: int | None = None,
    timings: dict | None = None,
) -> list[Event]:
    """channel=None: telegram when the shop is linked, else web. Latency goes on the first reply."""
    channel = channel or ("telegram" if shop.telegram_chat_id else "web")
    events = []
    for i, reply in enumerate(replies):
        payload = {
            "direction": "out",
            "channel": channel,
            "kind": "text",
            "text": reply.text,
            "buttons": [[button_dict(b) for b in row] for row in reply.buttons],
        }
        if reply.image:
            payload["kind"] = "image"
            payload["image"] = "data:image/png;base64," + base64.b64encode(reply.image).decode()
        if i == 0 and latency_ms is not None:
            payload["latency_ms"] = latency_ms
        if i == 0 and timings:
            payload["timings"] = timings
        events.append(emit(db, shop.id, "chat.message", payload))
    return events
