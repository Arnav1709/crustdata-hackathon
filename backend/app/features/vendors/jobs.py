import html
import logging
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import outbox
from app.agent.types import Button, Reply
from app.events import emit
from app.features.vendors import catalog, orders, quotes, search, shortage
from app.features.vendors.quotes import tr
from app.jobs import enqueue, job
from app.models import Job, Product, Shop

log = logging.getLogger(__name__)


def search_running(db: Session, shop_id: int, product_id: int) -> bool:
    rows = db.scalars(
        select(Job).where(
            Job.shop_id == shop_id,
            Job.job_type == "vendors.search",
            Job.status.in_(("pending", "running")),
        )
    )
    return any((j.payload or {}).get("product_id") == product_id for j in rows)


def start_search(
    db: Session, shop: Shop, product: Product, quantity: float | None, channel: str | None
) -> Job:
    payload = {"product_id": product.id, "quantity": quantity, "channel": channel}
    return enqueue(db, shop.id, "vendors.search", payload=payload)


@job("vendors.search")
def vendors_search(db: Session, j: Job) -> None:
    started = time.perf_counter()
    shop = db.get(Shop, j.shop_id)
    product = db.get(Product, j.payload.get("product_id"))
    if shop is None or product is None or product.shop_id != shop.id:
        return
    channel = j.payload.get("channel")
    qty = j.payload.get("quantity") or quotes.default_quantity(db, product)
    emit(db, shop.id, "vendor.search", {"product_id": product.id, "status": "started"})
    db.commit()

    def progress(stage: str, info: dict) -> None:
        if stage == "companies" and info["count"]:
            text = tr(
                shop,
                f"Found {info['count']} distributors within {info['radius_km']} km. "
                "Getting their phone numbers…",
                f"{info['radius_km']} किमी में {info['count']} डिस्ट्रीब्यूटर मिले। उनके फ़ोन नंबर ला रहा हूँ…",
            )
            outbox.deliver(db, shop, [Reply(text)], channel=channel)
            db.commit()

    result = search.find_vendors(db, shop, product, progress=progress)
    requests = quotes.ensure_requests(db, shop, product, result.vendors, qty)
    credits = result.stats.get("credits", 0)
    ms = round((time.perf_counter() - started) * 1000)
    done = {
        "product_id": product.id,
        "status": "done",
        "count": len(result.vendors),
        "credits": credits,
        "source": result.source,
        "ms": ms,
    }
    if result.error:
        done["error"] = result.error
    emit(db, shop.id, "vendor.search", done)
    outbox.deliver(db, shop, [result_reply(shop, product, result, requests, qty)], channel=channel)
    db.commit()
    log.info(
        "vendor search shop %s product %s: %d vendors from %s in %d ms, %.2f credits",
        shop.id,
        product.id,
        len(result.vendors),
        result.source,
        ms,
        credits,
    )


@job("vendors.shortage")
def vendors_shortage(db: Session, j: Job) -> None:
    """Queued by alerts.check after an end-of-day sales upload."""
    shop = db.get(Shop, j.shop_id)
    if shop is None:
        return
    result = shortage.reply(db, shop)
    if result is None:
        return
    reply, product_ids = result
    outbox.deliver(db, shop, [reply], channel=j.payload.get("channel"))
    payload = {"kind": "stockout", "text": reply.text, "product_ids": product_ids}
    emit(db, shop.id, "alert.raised", payload)


@job("vendors.seed_demo")
def vendors_seed_demo(db: Session, j: Job) -> None:
    """Queued by the demo preload: catalog vendors and Mahesh's order due today."""
    shop = db.get(Shop, j.shop_id)
    if shop is None:
        return
    catalog.seed(db, shop)
    if j.payload.get("order") and not orders.open_orders(db, shop.id):
        orders.seed_demo_order(db, shop)


def result_reply(shop: Shop, product: Product, result, requests, qty: float) -> Reply:
    name = html.escape(product.name)
    if not result.vendors:
        reason = {
            "no_location": tr(
                shop,
                "I need your shop's location first (Settings or /start).",
                "पहले दुकान की लोकेशन चाहिए (Settings या /start)।",
            ),
            "no_key": tr(
                shop,
                "Vendor search is not set up (no Crustdata key).",
                "विक्रेता खोज चालू नहीं है (Crustdata key नहीं है)।",
            ),
        }.get(result.error or "", tr(shop, "Please try again later.", "थोड़ी देर बाद फिर कोशिश करें।"))
        return Reply(
            tr(
                shop,
                f"No distributors found for {name}. ",
                f"{name} के लिए कोई डिस्ट्रीब्यूटर नहीं मिला। ",
            )
            + reason
        )
    by_vendor = {q.vendor_id: q for q in requests}
    n, amount = len(result.vendors), quotes.qty_text(qty, product.unit)
    lines = [
        tr(
            shop,
            f"<b>{n} distributors for {name}</b> ({amount})",
            f"<b>{name} ({amount}) के लिए {n} डिस्ट्रीब्यूटर</b>",
        )
    ]
    buttons = []
    for i, v in enumerate(result.vendors, 1):
        bits = [f"{i}. <b>{html.escape(v.name)}</b>"]
        if v.contact_name:
            title = f", {html.escape(v.contact_title)}" if v.contact_title else ""
            bits.append(f"{html.escape(v.contact_name)}{title}")
        if v.city:
            bits.append(html.escape(v.city))
        if v.is_supplier:
            bits.append(tr(shop, "⭐ your supplier", "⭐ आपके सप्लायर"))
        if not v.phone:
            bits.append(tr(shop, "no phone", "फ़ोन नहीं"))
        lines.append(" · ".join(bits))
        q = by_vendor.get(v.id)
        link = quotes.quote_wa_link(shop, q, v, product) if q else None
        if link:
            label = tr(shop, f"💬 Ask {v.name}", f"💬 {v.name} से पूछें")
            buttons.append([Button(label[:60], url=link)])
    lines.append(
        tr(
            shop,
            "Tap a WhatsApp button: the message is ready, just press send. "
            "Then forward or paste their reply here.",
            "WhatsApp बटन दबाएँ: मैसेज तैयार है, बस भेजें। फिर उनका जवाब यहाँ फ़ॉरवर्ड या पेस्ट करें।",
        )
    )
    buttons.append(
        [
            Button(
                tr(shop, "📝 Add a vendor reply", "📝 विक्रेता का जवाब जोड़ें"),
                action=f"quotes.reply:{product.id}",
            )
        ]
    )
    return Reply("\n".join(lines), buttons)
