import asyncio
import json

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import db as database
from app.api.deps import current_shop, get_db, resolve_shop
from app.events import bus
from app.models import Event, Shop

router = APIRouter(prefix="/api", tags=["events"])

PING_S = 15.0
REPLAY_MAX = 200


def _shop_filter(shop_id: int):
    return (Event.shop_id == shop_id) | Event.shop_id.is_(None)


@router.get("/events")
def list_events(
    limit: int = Query(50, ge=1, le=500),
    before_id: int | None = None,
    types: str | None = None,
    shop: Shop = Depends(current_shop),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Newest first."""
    q = select(Event).where(_shop_filter(shop.id)).order_by(Event.id.desc()).limit(limit)
    if before_id:
        q = q.where(Event.id < before_id)
    if types:
        q = q.where(Event.type.in_([t.strip() for t in types.split(",") if t.strip()]))
    return [e.to_dict() for e in db.scalars(q)]


def _replay(shop_id: int, after_id: int) -> list[dict]:
    with database.session() as db:
        rows = db.scalars(
            select(Event)
            .where(_shop_filter(shop_id), Event.id > after_id)
            .order_by(Event.id.desc())
            .limit(REPLAY_MAX)
        )
        return [e.to_dict() for e in reversed(list(rows))]


def sse(event: dict) -> str:
    data = f"data: {json.dumps(event, default=str, ensure_ascii=False)}\n\n"
    return data if event["id"] is None else f"id: {event['id']}\n{data}"


async def stream_events(request: Request, shop_id: int, last_event_id: int | None):
    queue = bus.subscribe(shop_id)
    try:
        yield "retry: 2000\n: connected\n\n"
        replayed = 0
        if last_event_id is not None:
            for event in await asyncio.to_thread(_replay, shop_id, last_event_id):
                replayed = event["id"]
                yield sse(event)
        while not await request.is_disconnected():
            try:
                event = await asyncio.wait_for(queue.get(), PING_S)
            except TimeoutError:
                yield ": ping\n\n"
                continue
            if event["id"] is None or event["id"] > replayed:
                yield sse(event)
    finally:
        bus.unsubscribe(queue)


@router.get("/stream")
def stream(
    request: Request,
    shop_id: int | None = None,
    x_shop_id: int | None = Header(None),
    last_event_id: int | None = Header(None),
):
    # Own short session: a request-scoped one would pin a WAL snapshot for the stream's lifetime.
    with database.session() as db:
        shop_id = resolve_shop(db, shop_id or x_shop_id).id
    return StreamingResponse(
        stream_events(request, shop_id, last_event_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
