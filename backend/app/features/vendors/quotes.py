"""Quote requests: state machine, WhatsApp/UPI links, messages and the comparison."""

import html
import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import quote as urlquote

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.types import Button, Reply
from app.db import utcnow
from app.events import emit
from app.features.vendors.whatsapp import wa_link
from app.models import Product, QuoteRequest, Sale, Shop, Vendor

EXPIRE_HOURS = 48
OPEN = ("drafted", "sent", "replied", "approved")
AWAITING = ("drafted", "sent")
TRANSITIONS = {
    "drafted": {"sent", "cancelled", "expired"},
    "sent": {"replied", "cancelled", "expired"},
    "replied": {"replied", "approved", "cancelled"},
    "approved": {"replied", "ordered", "cancelled"},  # back to replied when another is approved
    "ordered": {"paid", "delivered"},
    "paid": {"delivered"},
}
VPA = re.compile(r"^[\w.\-]{2,256}@[A-Za-z]{2,64}$")


class IllegalTransition(Exception):
    def __init__(self, current: str, target: str):
        super().__init__(f"{current} → {target}")
        self.current, self.target = current, target


def tr(shop: Shop, en: str, hi: str) -> str:
    return hi if shop.language == "hi" else en


def effective_status(q: QuoteRequest) -> str:
    """Unanswered requests older than 48 h read as expired."""
    if q.status in AWAITING and q.expires_at and q.expires_at < utcnow():
        return "expired"
    return q.status


def emit_quote(db: Session, q: QuoteRequest) -> None:
    payload = {
        "quote_id": q.id,
        "product_id": q.product_id,
        "vendor_id": q.vendor_id,
        "status": q.status,
    }
    if q.total is not None:
        payload["total"] = q.total
    emit(db, q.shop_id, "quote.updated", payload)


def transition(db: Session, q: QuoteRequest, target: str) -> None:
    if effective_status(q) == "expired" and q.status != "expired":
        q.status = "expired"
        emit_quote(db, q)
    if target not in TRANSITIONS.get(q.status, set()):
        raise IllegalTransition(q.status, target)
    q.status = target
    now = utcnow()
    stamp = {
        "sent": "sent_at",
        "replied": "replied_at",
        "approved": "approved_at",
        "ordered": "ordered_at",
        "paid": "paid_at",
    }.get(target)
    if stamp:
        setattr(q, stamp, now)
    db.flush()
    emit_quote(db, q)


# --- quantities and timing -------------------------------------------------------------------


def avg_daily_sales(db: Session, product: Product, days: int = 14) -> float:
    since = date.today() - timedelta(days=days)
    total = db.scalar(
        select(func.sum(Sale.qty)).where(Sale.product_id == product.id, Sale.day >= since)
    )
    return float(total or 0) / days


def default_quantity(db: Session, product: Product) -> float:
    if product.order_qty:
        return float(product.order_qty)
    avg = avg_daily_sales(db, product)
    cover = (product.lead_time_days or 3) + (product.review_period_days or 7)
    qty = math.ceil(avg * cover) if avg else 10
    return float(max(product.min_order_qty or 1, qty))


def days_left(db: Session, product: Product) -> float | None:
    if product.days_to_stockout is not None:
        return product.days_to_stockout
    avg = avg_daily_sales(db, product)
    return (product.stock_qty or 0) / avg if avg else None


# --- links ----------------------------------------------------------------------------------


def upi_link(vpa: str, name: str, amount: float, note: str) -> str:
    def q(value: str) -> str:
        return urlquote(value, safe="@.-_")

    return f"upi://pay?pa={q(vpa)}&pn={q(name)}&am={amount:.2f}&cu=INR&tn={q(note)}"


def quote_upi_link(q: QuoteRequest, vendor: Vendor, product: Product) -> str | None:
    if not vendor.upi_vpa or not q.total or q.status not in ("ordered", "paid"):
        return None
    return upi_link(vendor.upi_vpa, vendor.name[:50], q.total, f"Order {q.id} {product.name}"[:50])


def valid_vpa(text: str) -> str | None:
    vpa = (text or "").strip()
    return vpa if VPA.match(vpa) else None


# --- messages -------------------------------------------------------------------------------


def qty_text(qty: float, unit: str | None) -> str:
    n = int(qty) if float(qty).is_integer() else round(qty, 2)
    return f"{n} {unit or ''}".strip()


def money(amount: float | None) -> str:
    return "—" if amount is None else f"₹{amount:,.2f}"


def request_message(shop: Shop, vendor: Vendor, product: Product, qty: float) -> str:
    who = f" {vendor.contact_name.split()[0]}" if vendor.contact_name else ""
    shop_name = shop.name or tr(shop, "a medical store", "एक मेडिकल स्टोर")
    where = f" ({shop.city})" if shop.city else ""
    amount = qty_text(qty, product.unit)
    return tr(
        shop,
        f"Hello{who}, this is {shop_name}{where}. Do you have {product.name}, {amount}? "
        f"Please share your price per {product.unit or 'unit'} and when you can deliver. "
        "Thank you.",
        f"नमस्ते{who} जी, मैं {shop_name}{where} से बोल रहा हूँ। क्या आपके पास {product.name}, "
        f"{amount} है? कृपया प्रति {product.unit or 'यूनिट'} रेट और डिलीवरी कब तक होगी, बताइए। "
        "धन्यवाद।",
    )


def order_message(shop: Shop, q: QuoteRequest, product: Product) -> str:
    from app.features.vendors import catalog, orders  # both import this module

    amount = qty_text(q.quantity, product.unit)
    shop_name = shop.name or ""
    day = None
    if (eta := orders.eta(q)) is not None:
        day = catalog.eta_text(shop, eta)  # the same ETA the shopkeeper was told
    elif q.delivery_days is not None:
        day = (date.today() + timedelta(days=q.delivery_days)).strftime("%d %b")
    when = tr(shop, f" Please deliver by {day}.", f" कृपया {day} तक डिलीवरी कर दें।") if day else ""
    return tr(
        shop,
        f"Order confirmed from {shop_name}: {product.name}, {amount} at "
        f"{money(q.price_per_unit)} per {product.unit or 'unit'} (total {money(q.total)}).{when} "
        "Thank you.",
        f"{shop_name} से ऑर्डर पक्का: {product.name}, {amount}, रेट {money(q.price_per_unit)} "
        f"प्रति {product.unit or 'यूनिट'} (कुल {money(q.total)})।{when} धन्यवाद।",
    )


def quote_wa_link(shop: Shop, q: QuoteRequest, vendor: Vendor, product: Product) -> str | None:
    if q.status in ("ordered", "paid"):
        return wa_link(vendor.phone, order_message(shop, q, product))
    return wa_link(vendor.phone, q.message or request_message(shop, vendor, product, q.quantity))


# --- quote requests -------------------------------------------------------------------------


def open_quotes(
    db: Session, shop_id: int, *, product_id: int | None = None, statuses=OPEN
) -> list[QuoteRequest]:
    q = select(QuoteRequest).where(
        QuoteRequest.shop_id == shop_id, QuoteRequest.status.in_(statuses)
    )
    if product_id is not None:
        q = q.where(QuoteRequest.product_id == product_id)
    rows = db.scalars(q.order_by(QuoteRequest.id))
    return [r for r in rows if effective_status(r) != "expired"]


def ensure_requests(
    db: Session, shop: Shop, product: Product, vendors: list[Vendor], qty: float
) -> list[QuoteRequest]:
    """One open request per vendor (with a phone) × product; existing open ones are reused."""
    existing = {q.vendor_id: q for q in open_quotes(db, shop.id, product_id=product.id)}
    out = []
    now = utcnow()
    for vendor in vendors:
        if not vendor.phone:
            continue
        q = existing.get(vendor.id)
        if q is None:
            q = QuoteRequest(
                shop_id=shop.id,
                product_id=product.id,
                vendor_id=vendor.id,
                quantity=qty,
                status="sent",
                channel="link",
                message=request_message(shop, vendor, product, qty),
                sent_at=now,
                expires_at=now + timedelta(hours=EXPIRE_HOURS),
            )
            db.add(q)
            db.flush()
            emit_quote(db, q)
        out.append(q)
    return out


def record_reply(
    db: Session, q: QuoteRequest, text: str, parsed: dict, product: Product
) -> QuoteRequest:
    transition(db, q, "replied")
    price, stated = parsed.get("price_per_unit"), parsed.get("total")
    if price is None and stated is not None and q.quantity:
        price = round(stated / q.quantity, 2)
    # We pay price × quantity; a vendor total that disagrees is kept only as a warning.
    total = round(price * q.quantity, 2) if price is not None else None
    mismatch = stated is not None and total and abs(stated - total) > 0.01 * total
    q.price_per_unit, q.total = price, total
    q.delivery_days = parsed.get("delivery_days")
    q.reply_raw = (text or "")[:2000]
    q.meta = {
        **(q.meta or {}),
        "parsed_by": parsed.get("method"),
        "stated_total": stated if mismatch else None,
    }
    db.flush()
    emit_quote(db, q)
    return q


def approve(db: Session, q: QuoteRequest) -> bool:
    """False when already approved (idempotent)."""
    if q.status == "approved":
        return False
    transition(db, q, "approved")
    for other in open_quotes(db, q.shop_id, product_id=q.product_id, statuses=("approved",)):
        if other.id != q.id:
            transition(db, other, "replied")
    return True


def confirm(db: Session, shop: Shop, q: QuoteRequest, vendor: Vendor, product: Product) -> bool:
    """approved → ordered; False when already ordered or paid. Closes the product's other quotes."""
    if q.status in ("ordered", "paid"):
        return False
    transition(db, q, "ordered")
    vendor.is_supplier = True
    if q.delivery_days is not None:
        vendor.lead_time_days = max(1, q.delivery_days)
        product.lead_time_days = max(1, q.delivery_days)
    q.meta = {**(q.meta or {}), "order_message": order_message(shop, q, product)}
    for other in open_quotes(db, q.shop_id, product_id=q.product_id):
        if other.id != q.id:
            transition(db, other, "cancelled")
    return True


def cancel(db: Session, q: QuoteRequest) -> bool:
    if q.status == "cancelled":
        return False
    transition(db, q, "cancelled")
    return True


def mark_paid(db: Session, q: QuoteRequest) -> bool:
    if q.status == "paid":
        return False
    transition(db, q, "paid")
    return True


# --- comparison -----------------------------------------------------------------------------


@dataclass
class Row:
    quote: QuoteRequest
    vendor: Vendor
    late: bool


def comparison(db: Session, product: Product) -> tuple[list[Row], list[Vendor], float | None]:
    """Answered quotes by total (cheapest first), vendors still awaited, days of stock left."""
    left = days_left(db, product)
    answered, waiting = [], []
    for q in open_quotes(db, product.shop_id, product_id=product.id):
        vendor = db.get(Vendor, q.vendor_id)
        if q.status in ("replied", "approved"):
            late = left is not None and q.delivery_days is not None and q.delivery_days > left
            answered.append(Row(q, vendor, late))
        else:
            waiting.append(vendor)
    answered.sort(key=lambda r: (r.quote.total is None, r.quote.total or 0, r.quote.id))
    return answered, waiting, left


def stated_total(q: QuoteRequest) -> float | None:
    """Vendor's own total when it differs from price × quantity by more than 1%."""
    return (q.meta or {}).get("stated_total")


def comparison_reply(db: Session, shop: Shop, product: Product) -> Reply:
    rows, waiting, left = comparison(db, product)
    name = html.escape(product.name)
    lines = [tr(shop, f"<b>Quotes for {name}</b>", f"<b>{name} के रेट</b>")]
    for i, r in enumerate(rows, 1):
        q, unit = r.quote, html.escape(product.unit or "")
        days = (
            tr(shop, "delivery ?", "डिलीवरी ?")
            if q.delivery_days is None
            else tr(shop, f"delivery {q.delivery_days} d", f"डिलीवरी {q.delivery_days} दिन")
        )
        line = (
            f"{i}. <b>{html.escape(r.vendor.name)}</b>: {money(q.price_per_unit)}/{unit} · "
            f"{tr(shop, 'total', 'कुल')} {money(q.total)} · {days}"
        )
        if q.status == "approved":
            line += tr(shop, " · approved", " · मंज़ूर")
        if stated_total(q) is not None:
            line += tr(
                shop,
                f"\n   ⚠️ vendor wrote total {money(stated_total(q))}; check with them",
                f"\n   ⚠️ विक्रेता ने कुल {money(stated_total(q))} लिखा; उनसे पक्का करें",
            )
        if r.late:
            line += tr(
                shop,
                f"\n   ⚠️ arrives after your stock runs out (~{left:.0f} days left)",
                f"\n   ⚠️ स्टॉक ख़त्म होने (~{left:.0f} दिन) के बाद पहुँचेगा",
            )
        lines.append(line)
    if not rows:
        lines.append(tr(shop, "No prices yet.", "अभी कोई रेट नहीं आया।"))
    if waiting:
        names = ", ".join(html.escape(v.name) for v in waiting)
        lines.append(tr(shop, f"Waiting for: {names}", f"इंतज़ार: {names}"))
    buttons = [
        [
            Button(
                tr(shop, f"✅ Approve {r.vendor.name}", f"✅ {r.vendor.name} मंज़ूर"),
                action=f"quotes.approve:{r.quote.id}",
            )
        ]
        for r in rows
        if r.quote.price_per_unit is not None and r.quote.status == "replied"
    ][:5]
    buttons.append(
        [
            Button(
                tr(shop, "📝 Add a vendor reply", "📝 विक्रेता का जवाब जोड़ें"),
                action=f"quotes.reply:{product.id}",
            )
        ]
    )
    return Reply("\n".join(lines), buttons)
