import asyncio
import logging
import threading

from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

from app.models import Event

log = logging.getLogger(__name__)

_PENDING = "pending_events"
QUEUE_SIZE = 1000


class Bus:
    """In-memory fan-out of committed events to asyncio subscribers (one process only)."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subs: dict[asyncio.Queue, int | None] = {}
        self._lock = threading.Lock()

    def bind_loop(self, loop: asyncio.AbstractEventLoop | None) -> None:
        self._loop = loop

    def subscribe(self, shop_id: int | None) -> asyncio.Queue:
        """shop_id=None receives every shop's events."""
        q: asyncio.Queue = asyncio.Queue(QUEUE_SIZE)
        with self._lock:
            self._subs[q] = shop_id
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs.pop(q, None)

    def publish(self, event: dict) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._fan_out, event)
        except RuntimeError:  # loop closed between the check and the call
            pass

    def _fan_out(self, event: dict) -> None:
        with self._lock:
            subs = list(self._subs.items())
        for q, shop_id in subs:
            if shop_id is None or event["shop_id"] in (shop_id, None):
                try:
                    q.put_nowait(event)
                except asyncio.QueueFull:
                    log.warning("event subscriber queue full; dropping event %s", event["id"])


bus = Bus()


def emit(db: Session, shop_id: int | None, type: str, payload: dict) -> Event:
    """Insert + flush; broadcast after commit, dropped on rollback.

    Do not emit inside begin_nested(): a savepoint rollback does not drop the broadcast.
    """
    ev = Event(shop_id=shop_id, type=type, payload=payload)
    db.add(ev)
    db.flush()
    db.info.setdefault(_PENDING, []).append(ev.to_dict())
    return ev


@sa_event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    for ev in session.info.pop(_PENDING, []):
        bus.publish(ev)


@sa_event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    session.info.pop(_PENDING, None)
