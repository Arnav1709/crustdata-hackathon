import asyncio
import threading
import time

import anyio
import pytest

from app import db as database
from app import stock
from app.api.events import stream_events
from app.events import bus, emit
from app.models import Event, Shop


@pytest.fixture
async def bound_bus():
    bus.bind_loop(asyncio.get_running_loop())
    yield bus
    bus.bind_loop(None)


class FakeRequest:
    def __init__(self):
        self.disconnected = False

    async def is_disconnected(self):
        return self.disconnected


@pytest.mark.anyio
async def test_emit_reaches_subscriber_only_after_commit(bound_bus, db, shop):
    q = bus.subscribe(shop.id)
    emit(db, shop.id, "x.happened", {"n": 1})
    await asyncio.sleep(0.01)
    assert q.empty()
    db.commit()
    event = await asyncio.wait_for(q.get(), 1)
    assert event["type"] == "x.happened" and event["payload"] == {"n": 1}
    assert set(event) == {"id", "type", "shop_id", "payload", "created_at"}


@pytest.mark.anyio
async def test_rollback_drops_event(bound_bus, db, shop):
    q = bus.subscribe(shop.id)
    emit(db, shop.id, "x.happened", {})
    db.rollback()
    emit(db, shop.id, "y.happened", {})
    db.commit()
    assert (await asyncio.wait_for(q.get(), 1))["type"] == "y.happened"
    assert db.query(Event).count() == 1


@pytest.mark.anyio
async def test_subscribers_are_scoped_to_their_shop(bound_bus, db, shop):
    other = Shop(name="Other")
    db.add(other)
    db.commit()
    await asyncio.sleep(0.01)
    mine, everyone = bus.subscribe(shop.id), bus.subscribe(None)
    emit(db, other.id, "other.shop", {})
    emit(db, None, "global.thing", {})
    db.commit()
    await asyncio.sleep(0.01)
    assert [mine.get_nowait()["type"] for _ in range(mine.qsize())] == ["global.thing"]
    assert [everyone.get_nowait()["type"] for _ in range(everyone.qsize())] == [
        "other.shop",
        "global.thing",
    ]


@pytest.mark.anyio
async def test_stock_write_in_worker_thread_reaches_subscriber_fast(bound_bus, shop, make_product):
    product = make_product()
    await asyncio.sleep(0.01)  # let product.created fan out before subscribing
    q = bus.subscribe(shop.id)
    started = {}

    def worker():
        with database.write_session() as s:
            p = s.get(type(product), product.id)
            started["t"] = time.perf_counter()
            stock.change_stock(s, p, -3, reason="sale", source="voice")
            s.commit()

    threading.Thread(target=worker).start()
    event = await asyncio.wait_for(q.get(), 1)
    elapsed_ms = (time.perf_counter() - started["t"]) * 1000
    assert event["type"] == "stock.changed" and event["payload"]["qty_after"] == 47
    assert elapsed_ms < 200


async def _collect(gen, n):
    chunks = []
    async for chunk in gen:
        if chunk.startswith("id:"):
            chunks.append(chunk)
            if len(chunks) == n:
                break
    return chunks


@pytest.mark.anyio
async def test_sse_stream_replays_after_last_event_id_then_goes_live(bound_bus, db, shop):
    first = emit(db, shop.id, "a.one", {})
    emit(db, shop.id, "a.two", {})
    emit(db, shop.id, "a.three", {})
    db.commit()
    await asyncio.sleep(0.01)
    gen = stream_events(FakeRequest(), shop.id, first.id)

    async def emit_live():
        await anyio.sleep(0.05)
        emit(db, shop.id, "a.live", {})
        db.commit()

    async with anyio.create_task_group() as tg:
        tg.start_soon(emit_live)
        chunks = await asyncio.wait_for(_collect(gen, 3), 2)
    await gen.aclose()
    assert [c.split('"type": "')[1].split('"')[0] for c in chunks] == ["a.two", "a.three", "a.live"]
    assert chunks[0].startswith(f"id: {first.id + 1}\ndata: ")
    assert bus._subs == {}  # the stream unsubscribed on close


@pytest.mark.anyio
async def test_sse_pings_when_idle(bound_bus, shop, monkeypatch):
    monkeypatch.setattr("app.api.events.PING_S", 0.01)
    gen = stream_events(FakeRequest(), shop.id, None)
    assert (await gen.__anext__()).startswith("retry:")
    assert await asyncio.wait_for(gen.__anext__(), 1) == ": ping\n\n"
    await gen.aclose()


def test_stream_endpoint_headers(client, shop, monkeypatch):
    async def finite(_request, shop_id, last_event_id):
        yield f"shop {shop_id} last {last_event_id}\n\n"

    monkeypatch.setattr("app.api.events.stream_events", finite)
    resp = client.get("/api/stream", params={"shop_id": shop.id}, headers={"Last-Event-ID": "7"})
    assert resp.status_code == 200
    assert resp.text == f"shop {shop.id} last 7\n\n"
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["x-accel-buffering"] == "no"


def test_list_events_newest_first_with_filters(client, db, shop):
    ids = [emit(db, shop.id, t, {}).id for t in ("a.x", "b.y", "a.x")]
    db.commit()
    all_events = client.get("/api/events", params={"shop_id": shop.id}).json()
    assert [e["id"] for e in all_events] == ids[::-1]
    only_a = client.get("/api/events", params={"shop_id": shop.id, "types": "a.x"}).json()
    assert [e["id"] for e in only_a] == [ids[2], ids[0]]
    older = client.get("/api/events", params={"shop_id": shop.id, "before_id": ids[2]}).json()
    assert [e["id"] for e in older] == [ids[1], ids[0]]
