"""Orders on quote_requests: catalog order → pay page → paid and placed with an ETA → delivered.

The voice feature (W3) may import open_orders, find_order_by_vendor_name, followup_message,
followup_link and mark_delivered: the one allowed cross-feature import.
"""

import html
import math
import re
import secrets
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app import jobs, stock
from app.agent import outbox
from app.agent.types import Button, Reply
from app.config import settings
from app.db import utcnow
from app.features.vendors import catalog, quotes
from app.features.vendors.quotes import money, qty_text, tr
from app.features.vendors.replies import name_variants
from app.features.vendors.whatsapp import wa_link
from app.matching import normalize
from app.models import Product, QuoteRequest, Shop, Vendor

OPEN = ("ordered", "paid")
TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
MATCH_SCORE = 85
DEMO_PAYEE = "StockSense Demo"


def public_url(path: str) -> str:
    base = getattr(settings, "PUBLIC_BASE_URL", "http://localhost:5173")
    return base.rstrip("/") + path


def ref(order: QuoteRequest) -> str:
    return f"SS-{order.id}"


def eta(order: QuoteRequest) -> datetime | None:
    """meta["eta"]: ISO datetime, stored with a UTC offset."""
    try:
        when = datetime.fromisoformat((order.meta or {}).get("eta") or "")
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=UTC)


def _lead_hours(order: QuoteRequest, vendor: Vendor) -> int:
    return int((order.meta or {}).get("lead_hours") or catalog.lead_hours(vendor))


def _parts(db: Session, order: QuoteRequest) -> tuple[Shop, Vendor, Product]:
    return (
        db.get(Shop, order.shop_id),
        db.get(Vendor, order.vendor_id),
        db.get(Product, order.product_id),
    )


# --- for the voice feature -------------------------------------------------------------------


def open_orders(db: Session, shop_id: int) -> list[QuoteRequest]:
    """Placed (ordered or paid) and not delivered yet, newest first."""
    rows = db.scalars(
        select(QuoteRequest)
        .where(QuoteRequest.shop_id == shop_id, QuoteRequest.status.in_(OPEN))
        .order_by(QuoteRequest.id.desc())
    )
    return list(rows)


def find_order_by_vendor_name(db: Session, shop_id: int, name: str) -> QuoteRequest | None:
    """Open order whose vendor or contact name is in `name` (Latin or Devanagari); newest wins."""
    query = normalize(name)
    if len(query) < 3:
        return None
    best, best_score = None, 0.0
    for order in open_orders(db, shop_id):
        vendor = db.get(Vendor, order.vendor_id)
        for variant in name_variants(vendor.name, vendor.contact_name):
            score = fuzz.partial_ratio(normalize(variant), query)
            if score > best_score:
                best, best_score = order, score
    return best if best_score >= MATCH_SCORE else None


def followup_message(order: QuoteRequest, lang: str) -> str:
    """'Your order was due today; please share the expected delivery time' for WhatsApp."""
    db = object_session(order)
    shop, vendor, product = _parts(db, order)
    who = (vendor.contact_name or vendor.name).split()[0]
    amount = qty_text(order.quantity, product.unit)
    when = eta(order)
    due_en, due_hi = "", ""
    if when is not None:
        tz = ZoneInfo(shop.timezone or settings.TIMEZONE)
        day = when.astimezone(tz).date()
        if day == datetime.now(tz).date():
            due_en, due_hi = " today", " आज"
        else:
            due_en, due_hi = f" on {day:%d %b}", f" {day:%d/%m} को"
    if lang == "hi":
        return (
            f"नमस्ते {who} जी, {shop.name or 'हमारी दुकान'} से। हमारा ऑर्डर ({product.name}, "
            f"{amount}){due_hi} आना था, पर अभी तक नहीं आया। कृपया बताइए कि डिलीवरी कब तक होगी। "
            "धन्यवाद।"
        )
    return (
        f"Hello {who} ji, this is {shop.name or 'your customer'}. Our order ({product.name}, "
        f"{amount}) was due{due_en} but hasn't arrived yet. Please share the expected delivery "
        "time. Thank you."
    )


def followup_link(order: QuoteRequest, lang: str) -> str | None:
    vendor = object_session(order).get(Vendor, order.vendor_id)
    return wa_link(vendor.phone, followup_message(order, lang))


def mark_delivered(db: Session, order: QuoteRequest, *, source: str = "voice") -> bool:
    """ordered/paid → delivered and the quantity added to stock; False when already delivered.

    Raises quotes.IllegalTransition for orders that were never placed."""
    if order.status == "delivered":
        return False
    quotes.transition(db, order, "delivered")
    order.meta = {**(order.meta or {}), "delivered_at": utcnow().isoformat()}
    product = db.get(Product, order.product_id)
    stock.change_stock(
        db, product, order.quantity, reason="received", source=source, note=f"order {ref(order)}"
    )
    jobs.enqueue(db, order.shop_id, "forecast.refresh", payload={"product_ids": [product.id]})
    return True


# --- catalog orders and the pay page ---------------------------------------------------------


def order_text(shop: Shop, vendor: Vendor, product: Product, qty: float, price: float) -> str:
    who = (vendor.contact_name or "").split()[0] if vendor.contact_name else ""
    where = f" ({shop.city})" if shop.city else ""
    amount = qty_text(qty, product.unit)
    total = money(round(price * qty, 2))
    unit = product.unit or tr(shop, "unit", "यूनिट")
    return tr(
        shop,
        f"Hello {who} ji, this is {shop.name or 'a shop'}{where}. Please send {product.name}, "
        f"{amount} at {money(price)} per {unit} (total {total}). "
        "Please confirm the delivery time. Thank you.",
        f"नमस्ते {who} जी, मैं {shop.name or 'एक दुकान'}{where} से। कृपया {product.name}, {amount} "
        f"भेज दीजिए, रेट {money(price)} प्रति {unit} (कुल {total})। डिलीवरी का समय बता दीजिए। "
        "धन्यवाद।",
    )


def create_order(
    db: Session, shop: Shop, product: Product, vendor: Vendor, qty: float
) -> QuoteRequest | None:
    """Approved order at the catalog price, awaiting payment; a repeated tap reuses it."""
    price = catalog.price(vendor, product)
    if price is None:
        return None
    for q in quotes.open_quotes(db, shop.id, product_id=product.id, statuses=("approved",)):
        if q.vendor_id == vendor.id and q.quantity == qty and (q.meta or {}).get("pay_token"):
            return q
    hours = catalog.lead_hours(vendor)
    q = QuoteRequest(
        shop_id=shop.id,
        product_id=product.id,
        vendor_id=vendor.id,
        quantity=qty,
        status="approved",
        channel="link",
        message=order_text(shop, vendor, product, qty, price),
        price_per_unit=price,
        total=round(price * qty, 2),  # server-side amount; the pay page never sends one
        delivery_days=max(1, math.ceil(hours / 24)),
        approved_at=utcnow(),
        meta={"pay_token": secrets.token_urlsafe(18), "catalog": True, "lead_hours": hours},
    )
    db.add(q)
    db.flush()
    quotes.emit_quote(db, q)
    return q


def ensure_token(order: QuoteRequest) -> str:
    token = (order.meta or {}).get("pay_token")
    if not token:
        token = secrets.token_urlsafe(18)
        order.meta = {**(order.meta or {}), "pay_token": token}
    return token


def pay_url(order: QuoteRequest) -> str:
    return public_url(f"/pay/{ensure_token(order)}")


def by_token(db: Session, token: str) -> QuoteRequest | None:
    if not TOKEN.match(token or ""):
        return None
    return db.scalar(
        select(QuoteRequest).where(QuoteRequest.meta["pay_token"].as_string() == token)
    )


def payee(order: QuoteRequest, vendor: Vendor) -> tuple[str, str]:
    """Catalog (demo) orders pay DEMO_UPI_VPA; a real vendor's own VPA wins otherwise."""
    if not (order.meta or {}).get("catalog") and vendor.upi_vpa:
        return vendor.upi_vpa, vendor.name[:50]
    return quotes.valid_vpa(settings.DEMO_UPI_VPA) or "9798464041@upi", DEMO_PAYEE


def pay_reply(db: Session, shop: Shop, order: QuoteRequest) -> Reply:
    _, vendor, product = _parts(db, order)
    when = catalog.eta_text(shop, catalog.eta_after(_lead_hours(order, vendor)))
    amount = qty_text(order.quantity, product.unit)
    text = tr(
        shop,
        f"🧾 <b>{html.escape(product.name)}</b>, {amount} from <b>{html.escape(vendor.name)}</b>\n"
        f"{money(order.price_per_unit)} × {amount} = <b>{money(order.total)}</b>\n"
        f"🚚 Arrives by ~{when} if you pay now.",
        f"🧾 <b>{html.escape(vendor.name)}</b> से <b>{html.escape(product.name)}</b>, {amount}\n"
        f"{money(order.price_per_unit)} × {amount} = <b>{money(order.total)}</b>\n"
        f"🚚 अभी भुगतान करें तो ~{when} तक पहुँचेगा।",
    )
    label = tr(shop, f"💳 Pay {money(order.total)}", f"💳 {money(order.total)} भुगतान करें")
    return Reply(text, [[Button(label, url=pay_url(order))]])


def confirm_payment(db: Session, order: QuoteRequest) -> bool:
    """→ paid, placed with the vendor, ETA set and the shopkeeper told; False when already paid.

    Raises quotes.IllegalTransition for cancelled or unanswered quotes."""
    if order.status in ("paid", "delivered"):
        return False
    shop, vendor, product = _parts(db, order)
    if order.status != "ordered":
        quotes.confirm(db, shop, order, vendor, product)
    quotes.mark_paid(db, order)
    when = catalog.eta_after(_lead_hours(order, vendor))
    order.meta = {**(order.meta or {}), "eta": when.isoformat()}
    outbox.deliver(db, shop, [placed_reply(db, shop, order)])
    return True


def placed_reply(db: Session, shop: Shop, order: QuoteRequest) -> Reply:
    _, vendor, product = _parts(db, order)
    when = catalog.eta_text(shop, eta(order) or catalog.eta_after(_lead_hours(order, vendor)))
    v, p = html.escape(vendor.name), html.escape(product.name)
    amount = qty_text(order.quantity, product.unit)
    text = tr(
        shop,
        f"✅ Paid {money(order.total)}. Order placed with <b>{v}</b>: {p}, {amount}.\n"
        f"🚚 Expected arrival: <b>{when}</b>\n"
        "Send the order on WhatsApp below: the message is ready, just press send.",
        f"✅ {money(order.total)} का भुगतान हो गया। <b>{v}</b> को ऑर्डर दिया: {p}, {amount}।\n"
        f"🚚 पहुँचने का अनुमान: <b>{when}</b>\n"
        "नीचे WhatsApp पर ऑर्डर भेजें: मैसेज तैयार है, बस भेजें।",
    )
    buttons = []
    link = quotes.quote_wa_link(shop, order, vendor, product)
    if link:
        label = tr(shop, f"💬 Send order to {vendor.name}", f"💬 {vendor.name} को ऑर्डर भेजें")
        buttons.append([Button(label[:60], url=link)])
    buttons.append(
        [
            Button(
                tr(shop, "📦 Goods received", "📦 माल आ गया"), action=f"orders.received:{order.id}"
            )
        ]
    )
    return Reply(text, buttons)


def pay_view(db: Session, order: QuoteRequest) -> dict:
    shop, vendor, product = _parts(db, order)
    when = eta(order) or catalog.eta_after(_lead_hours(order, vendor))
    vpa, name = payee(order, vendor)
    return {
        "ref": ref(order),
        "status": quotes.effective_status(order),
        "shop_name": shop.name,
        "language": shop.language,
        "vendor": {"name": vendor.name, "contact_name": vendor.contact_name, "city": vendor.city},
        "items": [
            {
                "name": product.name,
                "unit": product.unit,
                "quantity": order.quantity,
                "price_per_unit": order.price_per_unit,
                "total": order.total,
            }
        ],
        "amount": order.total,
        "payee": vpa,
        "eta": when.isoformat(),
        "eta_text": catalog.eta_text(shop, when),
        "upi_link": quotes.upi_link(vpa, name, order.total, ref(order)) if order.total else None,
    }


# --- demo seed ------------------------------------------------------------------------------


def seed_demo_order(db: Session, shop: Shop) -> QuoteRequest | None:
    """An order from Mahesh, paid yesterday and due today at 10 am, so it reads as overdue."""
    mahesh = next((v for v in catalog.vendors(db, shop) if v.meta.get("catalog") == "mahesh"), None)
    products = list(
        db.scalars(select(Product).where(Product.shop_id == shop.id).order_by(Product.id))
    )
    product = next((p for p in products if normalize(p.name).startswith("ors")), None)
    product = product or (products[0] if products else None)
    if mahesh is None or product is None or catalog.price(mahesh, product) is None:
        return None
    tz = ZoneInfo(shop.timezone or settings.TIMEZONE)
    due = datetime.now(tz).replace(hour=10, minute=0, second=0, microsecond=0)
    price = catalog.price(mahesh, product)
    qty = 200.0
    now = utcnow() - timedelta(days=1)
    q = QuoteRequest(
        shop_id=shop.id,
        product_id=product.id,
        vendor_id=mahesh.id,
        quantity=qty,
        status="paid",
        channel="link",
        message=order_text(shop, mahesh, product, qty, price),
        price_per_unit=price,
        total=round(price * qty, 2),
        delivery_days=1,
        approved_at=now,
        ordered_at=now,
        paid_at=now,
        meta={
            "pay_token": secrets.token_urlsafe(18),
            "catalog": True,
            "lead_hours": catalog.lead_hours(mahesh),
            "eta": due.astimezone(UTC).isoformat(),
            "seeded": True,
        },
    )
    db.add(q)
    db.flush()
    quotes.emit_quote(db, q)
    return q
