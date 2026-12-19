"""Sends the forecast graph once, when a newly onboarded shop's first forecast is saved.

Onboarding sets shops.meta["forecast_graph"] = "pending"; ingest moves the step to "done" when the
sales history is confirmed and enqueues forecast.refresh, whose forecast.updated event lands here.
"""

import asyncio
import html
import logging

from sqlalchemy.orm import Session

from app import db as database
from app.agent import outbox
from app.agent.types import Button, Reply
from app.config import settings
from app.events import bus
from app.features import on_startup
from app.features.forecasting import chart, service
from app.models import Shop

log = logging.getLogger(__name__)


def _when(shop: Shop, runout: int) -> str:
    en = {0: "today", 1: "tomorrow"}.get(runout, f"in {runout} days")
    hi = {0: "आज", 1: "कल"}.get(runout, f"{runout} दिन में")
    return hi if shop.language == "hi" else en


def forecast_reply(db: Session, shop: Shop) -> Reply:
    """Graph + 3-line summary + a link to the dashboard's forecast page."""

    def t(en: str, hi: str) -> str:
        return hi if shop.language == "hi" else en

    rows = chart.lines(db, shop)
    risky = sorted((r for r in rows if r.runout is not None), key=lambda r: (r.runout, -r.demand))
    days = chart.DAYS
    lines = [
        t(
            f"📈 <b>Your {days}-day forecast is ready.</b>",
            f"📈 <b>अगले {days} दिन का अनुमान तैयार है।</b>",
        )
    ]
    if risky:
        n = len(risky)
        names = ", ".join(f"{html.escape(r.name)} ({_when(shop, r.runout)})" for r in risky[:3])
        lines.append(t(f"⚠️ {n} items may run out: {names}", f"⚠️ {n} सामान खत्म हो सकते हैं: {names}"))
    else:
        lines.append(
            t(f"✅ Nothing should run out in {days} days.", f"✅ {days} दिन में कुछ खत्म नहीं होगा।")
        )
    lines.append(
        t(
            "Send each day's sales in the evening and I'll warn you before anything runs out.",
            "रोज़ शाम उस दिन की बिक्री भेजें, कुछ खत्म होने से पहले मैं बता दूँगा।",
        )
    )
    url = f"{settings.PUBLIC_BASE_URL.rstrip('/')}/forecasts?shop={shop.id}"
    button = Button(t("📊 See detailed forecast", "📊 पूरा अनुमान देखें"), url=url)
    png = chart.render(shop, rows, today=service.local_today(shop))
    return Reply("\n".join(lines), [[button]], image=png)


def send_if_pending(shop_id: int) -> bool:
    with database.write_session() as db:
        shop = db.get(Shop, shop_id)
        meta = (shop.meta or {}) if shop else {}
        if meta.get("forecast_graph") != "pending" or shop.onboarding_step != "done":
            return False
        shop.meta = {**meta, "forecast_graph": "sent", "alerts_enabled": False}
        outbox.deliver(db, shop, [forecast_reply(db, shop)])
        db.commit()
        return True


@on_startup
async def watch_forecasts() -> None:
    queue = bus.subscribe(None)
    try:
        while True:
            event = await queue.get()
            if event.get("type") != "forecast.updated" or not event.get("shop_id"):
                continue
            try:
                await asyncio.to_thread(send_if_pending, event["shop_id"])
            except Exception:
                log.exception("first forecast graph failed for shop %s", event["shop_id"])
    finally:
        bus.unsubscribe(queue)
