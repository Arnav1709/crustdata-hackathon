"""Channel-agnostic dispatch: one call per inbound message."""

import logging
import time

from sqlalchemy import select

from app.agent import outbox, registry
from app.agent.types import Ctx, Inbound, NotFound, Reply
from app.db import utcnow, write_session
from app.events import bus, emit
from app.models import Shop, iso

log = logging.getLogger(__name__)

_DEFERRED_LOG = {"voice", "audio"}  # logged after dispatch so the payload carries the transcript


APOLOGY = (
    "Sorry, something went wrong. Please try again.",
    "माफ़ कीजिए, कुछ गड़बड़ हो गई। कृपया फिर से कोशिश करें।",
)


def handle(inbound: Inbound) -> list[dict]:
    """Resolve the shop, log the inbound message, dispatch, deliver replies, commit.

    Returns the persisted chat.message event dicts (inbound first, then replies).
    """
    try:
        return _handle(inbound)
    except Exception:
        log.exception("chat handling failed (%s, %s)", inbound.channel, inbound.kind)
        return [_unpersisted_apology(inbound)]


def _unpersisted_apology(inbound: Inbound) -> dict:
    """Reply when the database itself failed (e.g. lock timeout); id is None, nothing is stored."""
    payload = {
        "direction": "out",
        "channel": inbound.channel,
        "kind": "text",
        "text": f"{APOLOGY[1]}\n{APOLOGY[0]}",
        "buttons": [],
    }
    if inbound.chat_id:
        payload["chat_id"] = inbound.chat_id
    event = {
        "id": None,
        "type": "chat.message",
        "shop_id": inbound.shop_id,
        "payload": payload,
        "created_at": iso(utcnow()),
    }
    bus.publish(event)
    return event


def _handle(inbound: Inbound) -> list[dict]:
    with write_session() as db:
        shop = _resolve_shop(db, inbound)
        logged = []
        if inbound.kind not in _DEFERRED_LOG:
            logged.append(_log_inbound(db, shop, inbound))
        db.commit()  # keeps a new shop through a handler rollback; echoes the message at once

        ctx = Ctx(db=db, shop=shop, inbound=inbound, timings={})
        try:
            replies = _dispatch(ctx)
        except NotFound:
            db.rollback()
            replies = [Reply(ctx.t("That item isn't available.", "यह आइटम उपलब्ध नहीं है।"))]
        except Exception:
            log.exception("handler failed for shop %s (%s)", shop.id, inbound.kind)
            db.rollback()
            replies = [Reply(ctx.t(*APOLOGY))]
        if inbound.kind in _DEFERRED_LOG:
            logged.append(_log_inbound(db, shop, inbound))
        latency_ms = round((time.perf_counter() - inbound.started) * 1000)
        timings = {k: round(v) for k, v in ctx.timings.items()} or None
        out = outbox.deliver(
            db, shop, replies, channel=inbound.channel, latency_ms=latency_ms, timings=timings
        )
        db.commit()
        return [e.to_dict() for e in logged + out]


def _resolve_shop(db, inbound: Inbound) -> Shop:
    if inbound.shop_id is not None:
        shop = db.get(Shop, inbound.shop_id)
        if shop is None:
            raise NotFound(f"shop {inbound.shop_id}")
        return shop
    if not inbound.chat_id:
        raise ValueError("inbound needs shop_id or chat_id")
    shop = db.scalar(select(Shop).where(Shop.telegram_chat_id == inbound.chat_id))
    if shop is None:
        shop = Shop(telegram_chat_id=inbound.chat_id, onboarding_step="phone")
        db.add(shop)
        db.flush()
    return shop


def _log_inbound(db, shop: Shop, inbound: Inbound):
    payload = {
        "direction": "in",
        "channel": inbound.channel,
        "kind": inbound.kind,
        "text": inbound.text if inbound.kind not in _DEFERRED_LOG else None,
        "buttons": [],
    }
    if inbound.kind in _DEFERRED_LOG and inbound.text:
        payload["transcript"] = inbound.text
    if inbound.file is not None:
        payload["file_name"] = inbound.file.filename
    if inbound.action:
        payload["action"] = inbound.action
    return emit(db, shop.id, "chat.message", payload)


def _dispatch(ctx: Ctx) -> list[Reply]:
    inbound, shop = ctx.inbound, ctx.shop
    if inbound.command == "/cancel":
        ctx.clear_expect()
        return [Reply(ctx.t("Cancelled.", "रद्द कर दिया।"))]

    if inbound.kind == "callback":
        found = registry.find_action(inbound.action or "")
        if found is None:
            return [Reply(ctx.t("That button has expired.", "यह बटन अब काम नहीं करता।"))]
        fn, args = found
        return fn(ctx, args) or []

    expected = (shop.chat_state or {}).get("expect")
    if expected and inbound.kind != "command":
        fn = registry.find_expect(expected)
        replies = fn(ctx, (shop.chat_state or {}).get("data") or {}) if fn else None
        if replies is not None:
            return replies
        ctx.clear_expect()

    for spec in registry.handlers():
        if inbound.kind in spec.kinds:
            replies = spec.fn(ctx)
            if replies is not None:
                return replies

    return [Reply(ctx.t("Sorry, I didn't get that. Send /help.", "समझ नहीं आया। /help भेजें।"))]
