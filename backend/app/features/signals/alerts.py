"""Stockout and expiry alerts, the morning summary and snoozing."""

import html
import math
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import jobs
from app.agent import outbox
from app.agent.types import Button, Reply
from app.config import settings
from app.db import utcnow
from app.events import emit
from app.features.signals.signals import signal_text
from app.models import Event, Forecast, Product, ProductBatch, Sale, Shop, Signal

AVG_DAYS = 14
EXPIRY_DAYS = 30
SUMMARY_LOW_EXTRA_DAYS = 2  # summary lists items a little before they become urgent
SUMMARY_MAX = 5


def tr(shop: Shop, en: str, hi: str) -> str:
    return hi if shop.language == "hi" else en


def qty(value: float) -> str:
    return f"{value:g}" if value != int(value) else str(int(value))


def avg_daily_sales(db: Session, product: Product, day: date) -> float:
    total = db.scalar(
        select(func.sum(Sale.qty)).where(
            Sale.product_id == product.id,
            Sale.day >= day - timedelta(days=AVG_DAYS),
            Sale.day < day,
        )
    )
    return (total or 0) / AVG_DAYS


def days_left(db: Session, product: Product, day: date) -> float | None:
    """Forecast's days_to_stockout; when not computed yet, stock / 14-day average."""
    if product.days_to_stockout is not None:
        return product.days_to_stockout
    avg = avg_daily_sales(db, product, day)
    return product.stock_qty / avg if avg > 0 else None


def is_urgent(db: Session, product: Product, day: date) -> bool:
    left = days_left(db, product, day)
    return left is not None and left <= product.lead_time_days + 1


def alerts_enabled(shop: Shop) -> bool:
    """Off from the end of onboarding until the first end-of-day sales upload."""
    return (shop.meta or {}).get("alerts_enabled") is not False


def is_snoozed(product: Product) -> bool:
    return product.alert_snoozed_until is not None and product.alert_snoozed_until > utcnow()


def snooze_until(shop: Shop, day: date) -> datetime:
    """Start of the next local day, as naive UTC."""
    tz = ZoneInfo(shop.timezone or settings.TIMEZONE)
    start = datetime.combine(day + timedelta(days=1), time(), tz)
    return start.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


def suggested_order(db: Session, product: Product, day: date) -> float | None:
    if product.order_qty:
        return product.order_qty
    need = (
        avg_daily_sales(db, product, day) * (product.lead_time_days + product.review_period_days)
        - product.stock_qty
    )
    if need <= 0:
        return None
    moq = max(product.min_order_qty, 1)
    return math.ceil(need / moq) * moq


def today_signals(db: Session, shop: Shop, day: date) -> list[Signal]:
    return list(
        db.scalars(
            select(Signal)
            .where(Signal.shop_id == shop.id, Signal.day == day)
            .order_by(Signal.multiplier.desc(), Signal.id)
        )
    )


def reasons(db: Session, shop: Shop, product: Product, day: date) -> list[str]:
    """Reason lines from the product's forecast; else today's signals for its category."""
    rows = db.scalars(
        select(Forecast.reasons).where(Forecast.product_id == product.id, Forecast.day >= day)
    )
    ids, texts = [], []
    for row in rows:
        for r in row or []:
            if not isinstance(r, dict):
                continue
            if r.get("signal_id") is not None and r["signal_id"] not in ids:
                ids.append(r["signal_id"])
            elif r.get("signal_id") is None and r.get("text") and r["text"] not in texts:
                texts.append(str(r["text"]))
    signals = [s for s in (db.get(Signal, i) for i in ids) if s and s.shop_id == shop.id]
    if not ids:
        signals = [s for s in today_signals(db, shop, day) if product.category in s.categories]
    lines = [signal_text(s, shop.language) for s in signals] + texts
    return [html.escape(line) for line in lines[:3]]


def find_vendors_buttons(shop: Shop, product: Product) -> list[list[Button]]:
    return [
        [
            Button(tr(shop, "Find vendors", "विक्रेता ढूंढें"), action=f"vendors.find:{product.id}"),
            Button(
                tr(shop, "Remind me tomorrow", "कल याद दिलाएं"), action=f"alerts.snooze:{product.id}"
            ),
        ]
    ]


def send(db: Session, shop: Shop, kind: str, reply: Reply, **extra) -> None:
    outbox.deliver(db, shop, [reply])
    emit(db, shop.id, "alert.raised", {"kind": kind, "text": reply.text, **extra})


# --- alerts.check --------------------------------------------------------------------------


def check(db: Session, shop: Shop, product_ids: list[int] | None, day: date) -> int:
    """Queues one stockout alert per product per day and one expiry alert per batch.

    After an end-of-day sales upload (meta shortage_due) one vendors.shortage summary replaces
    that day's stockout alerts."""
    if not alerts_enabled(shop):
        return 0
    shortage = (shop.meta or {}).get("shortage_due")
    if shortage is not None:
        shop.meta = {k: v for k, v in shop.meta.items() if k != "shortage_due"}
        jobs.enqueue(db, shop.id, "vendors.shortage", key=f"upload-{shortage}", payload={})
    q = select(Product).where(Product.shop_id == shop.id)
    if product_ids is not None:
        q = q.where(Product.id.in_(product_ids))
    products = list(db.scalars(q))
    queued = 0
    for p in products:
        if shortage is None and not is_snoozed(p) and is_urgent(db, p, day):
            jobs.enqueue(db, shop.id, "alerts.stockout", key=f"{p.id}:{day}", payload={})
            queued += 1
    batches = db.scalars(
        select(ProductBatch).where(
            ProductBatch.shop_id == shop.id,
            ProductBatch.product_id.in_([p.id for p in products]),
            ProductBatch.qty > 0,
            ProductBatch.expiry.is_not(None),
            ProductBatch.expiry <= day + timedelta(days=EXPIRY_DAYS),
        )
    )
    for b in batches:
        jobs.enqueue(db, shop.id, "alerts.expiry", key=f"expiry:{b.id}", payload={})
        queued += 1
    return queued


def stockout_alert(db: Session, shop: Shop, product: Product, day: date) -> bool:
    """Re-checked at send time: a snooze or a restock since queueing cancels it."""
    if not alerts_enabled(shop) or is_snoozed(product) or not is_urgent(db, product, day):
        return False
    left = days_left(db, product, day) or 0
    name = html.escape(product.name)
    if product.stock_qty <= 0:
        head = tr(shop, f"⚠️ <b>{name}</b> is out of stock.", f"⚠️ <b>{name}</b> का स्टॉक ख़त्म है।")
    elif left < 1:
        head = tr(shop, f"⚠️ <b>{name}</b> runs out today.", f"⚠️ <b>{name}</b> आज ख़त्म हो जाएगा।")
    else:
        n = round(left)
        head = tr(
            shop,
            f"⚠️ <b>{name}</b> runs out in ~{n} day{'s' if n != 1 else ''}.",
            f"⚠️ <b>{name}</b> ~{n} दिन में ख़त्म हो जाएगा।",
        )
    lines = [head]
    why = reasons(db, shop, product, day)
    if why:
        lines.append(tr(shop, "Why: {}.", "कारण: {}।").format("; ".join(why)))
    order = suggested_order(db, product, day)
    if order:
        unit = html.escape(product.unit)
        n = qty(order)
        lines.append(tr(shop, f"Suggested order: {n} {unit}.", f"सुझाया ऑर्डर: {n} {unit}।"))
    reply = Reply("\n".join(lines), find_vendors_buttons(shop, product))
    send(db, shop, "stockout", reply, product_id=product.id, day=day.isoformat())
    return True


def expiry_alert(db: Session, shop: Shop, batch: ProductBatch, day: date) -> bool:
    product = db.get(Product, batch.product_id)
    if product is None or batch.qty <= 0 or batch.expiry is None:
        return False
    days = (batch.expiry - day).days
    name, unit = html.escape(product.name), html.escape(product.unit)
    label = f" ({html.escape(batch.batch_no)})" if batch.batch_no else ""
    when = f"{batch.expiry.day}/{batch.expiry.month}"
    if days < 0:
        head = tr(
            shop,
            f"⏳ <b>{name}</b>{label}: {qty(batch.qty)} {unit} expired on {when}.",
            f"⏳ <b>{name}</b>{label}: {qty(batch.qty)} {unit} की एक्सपायरी {when} को निकल गई।",
        )
        action = tr(shop, "Take it off the shelf.", "इसे शेल्फ़ से हटा दें।")
    else:
        head = tr(
            shop,
            f"⏳ <b>{name}</b>{label}: {qty(batch.qty)} {unit} expire on {when} ({days} days).",
            f"⏳ <b>{name}</b>{label}: {qty(batch.qty)} {unit} {when} को एक्सपायर ({days} दिन)।",
        )
        will_sell = avg_daily_sales(db, product, day) * days
        if will_sell >= batch.qty:
            action = tr(shop, "Sell this batch first.", "यह बैच पहले बेचें।")
        elif days > 7:
            action = tr(shop, "Return it to the supplier.", "इसे सप्लायर को वापस करें।")
        else:
            action = tr(shop, "Sell it at a discount.", "इसे छूट पर बेचें।")
    text = f"{head}\n{tr(shop, 'Suggestion: ', 'सुझाव: ')}{action}"
    send(db, shop, "expiry", Reply(text), product_id=product.id, batch_id=batch.id)
    return True


# --- morning summary ---------------------------------------------------------------------


def morning_sent(db: Session, shop: Shop, day: date) -> bool:
    rows = db.scalars(
        select(Event.payload).where(
            Event.shop_id == shop.id,
            Event.type == "alert.raised",
            Event.created_at >= utcnow() - timedelta(days=2),
        )
    )
    return any(p.get("kind") == "morning" and p.get("day") == day.isoformat() for p in rows)


def morning_summary(db: Session, shop: Shop, day: date) -> Reply:
    products = list(db.scalars(select(Product).where(Product.shop_id == shop.id)))
    low = []
    for p in products:
        left = days_left(db, p, day)
        if left is not None and left <= p.lead_time_days + 1 + SUMMARY_LOW_EXTRA_DAYS:
            low.append((left, p))
    low.sort(key=lambda x: (x[0], x[1].name))
    low = low[:SUMMARY_MAX]

    lines = [tr(shop, "☀️ <b>Good morning! Today's stock check</b>", "☀️ <b>सुप्रभात! आज का स्टॉक</b>")]
    if low:
        lines.append(tr(shop, "🔴 <b>Running low</b>", "🔴 <b>कम स्टॉक</b>"))
        for left, p in low:
            n = max(round(left), 0)
            order = suggested_order(db, p, day)
            extra = tr(shop, f", order {qty(order)}", f", ऑर्डर {qty(order)}") if order else ""
            lines.append(
                f"• {html.escape(p.name)}: "
                + tr(shop, f"~{n} days left{extra}", f"~{n} दिन बचा{extra}")
            )
    else:
        lines.append(tr(shop, "✅ Nothing is running low.", "✅ कुछ भी कम नहीं है।"))

    expiring = list(
        db.execute(
            select(ProductBatch, Product)
            .join(Product, Product.id == ProductBatch.product_id)
            .where(
                ProductBatch.shop_id == shop.id,
                ProductBatch.qty > 0,
                ProductBatch.expiry.is_not(None),
                ProductBatch.expiry <= day + timedelta(days=EXPIRY_DAYS),
            )
            .order_by(ProductBatch.expiry)
        )
    )
    if expiring:
        shown = ", ".join(
            f"{html.escape(p.name)} {qty(b.qty)} ({b.expiry.day}/{b.expiry.month})"
            for b, p in expiring[:3]
        )
        more = f" +{len(expiring) - 3}" if len(expiring) > 3 else ""
        head = tr(shop, "⏳ <b>Expiring in 30 days:</b> ", "⏳ <b>30 दिन में एक्सपायरी:</b> ")
        lines.append(head + shown + more)

    categories = {p.category for p in products}
    signals = [s for s in today_signals(db, shop, day) if categories & set(s.categories or [])]
    if signals:
        lines.append(tr(shop, "📈 <b>Today's signals</b>", "📈 <b>आज के संकेत</b>"))
        for s in signals[:3]:
            lines.append(f"• {html.escape(signal_text(s, shop.language))} (×{s.multiplier:g})")

    buttons = find_vendors_buttons(shop, low[0][1]) if low else []
    return Reply("\n".join(lines), buttons)


def send_morning(db: Session, shop: Shop, day: date, *, force: bool = False) -> bool:
    """Once per local date; force (a manual "Simulate 8 am") sends again."""
    if not alerts_enabled(shop) or (not force and morning_sent(db, shop, day)):
        return False
    reply = morning_summary(db, shop, day)
    send(db, shop, "morning", reply, day=day.isoformat())
    return True
