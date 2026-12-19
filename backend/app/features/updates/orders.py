"""Vendor order follow-ups and deliveries asked for in a message; vendors.orders does the writes."""

import re
import secrets
from html import escape
from urllib.parse import quote as urlquote

from rapidfuzz import fuzz

from app.agent.types import Button, Ctx, Reply
from app.features.updates.service import fmt
from app.matching import normalize
from app.models import Product, QuoteRequest, Vendor

EXPECT = "updates.order"
NAME_SCORE = 80  # "mahesh" ~ "maheshji" 86, ~ "ramesh" 67
GENERIC = {
    "traders", "trader", "trading", "pharma", "medical", "medicals", "medicos", "agency",
    "agencies", "enterprises", "distributors", "distributor", "wholesale", "pvt", "ltd", "store",
    "stores", "and", "company",
}  # fmt: skip


def _orders():
    # The one allowed cross-feature import (wave-3 contract); lazy so updates loads on its own.
    from app.features.vendors import orders

    return orders


def wa_link(phone: str | None, text: str) -> str | None:
    digits = re.sub(r"\D", "", phone or "")
    if not 10 <= len(digits) <= 15:
        return None
    return f"https://wa.me/{digits}?text={urlquote(text, safe='')}"


def _words(text: str | None) -> set[str]:
    return {t for t in normalize(text).split() if len(t) >= 3 and t not in GENERIC}


def _named(vendor: Vendor, wanted: set[str]) -> bool:
    names = _words(f"{vendor.name} {vendor.contact_name or ''}")
    return any(fuzz.ratio(a, b) >= NAME_SCORE for a in wanted for b in names)


def _vendor_name(vendor: Vendor) -> str:
    return vendor.contact_name or vendor.name


def _by_vendor(ctx: Ctx, name: str | None) -> dict[int, list[QuoteRequest]]:
    """Open orders grouped by vendor; only vendors whose name sounds like `name` when given."""
    wanted = _words(name) if name else None
    found: dict[int, list[QuoteRequest]] = {}
    for order in _orders().open_orders(ctx.db, ctx.shop.id):
        if wanted is None or _named(ctx.db.get(Vendor, order.vendor_id), wanted):
            found.setdefault(order.vendor_id, []).append(order)
    return found


def _items(ctx: Ctx, orders: list[QuoteRequest]) -> list[str]:
    products = [ctx.db.get(Product, o.product_id) for o in orders]
    return [f"{p.name} × {fmt(o.quantity)}" for p, o in zip(products, orders, strict=True)]


def handle(ctx: Ctx, intent: str, name: str | None) -> list[Reply]:
    found = _by_vendor(ctx, name)
    if not found:
        ctx.clear_expect()
        if name:
            heard = escape(name)
            none = ctx.t(f"No open order from “{heard}”.", f"“{heard}” का कोई खुला ऑर्डर नहीं है।")
            return [Reply(none)]
        return [Reply(ctx.t("There are no open orders.", "अभी कोई खुला ऑर्डर नहीं है।"))]
    if len(found) == 1:
        return _act(ctx, intent, next(iter(found.values())))
    qid = secrets.token_hex(3)  # ties the buttons to this one question
    vendors = {str(vid): [o.id for o in orders] for vid, orders in found.items()}
    ctx.expect(EXPECT, {"id": qid, "intent": intent, "vendors": vendors})
    rows = [
        [
            Button(
                f"{_vendor_name(ctx.db.get(Vendor, vid))} · {', '.join(_items(ctx, orders))}",
                action=f"updates.order:{qid}:{vid}",
            )
        ]
        for vid, orders in found.items()
    ]
    return [Reply(ctx.t("Which vendor's order?", "किस विक्रेता का ऑर्डर?"), rows)]


def answer(ctx: Ctx, data: dict, choice: str) -> list[Reply]:
    """A tap on a vendor (pick) or on Yes/No (delivery confirm) of the pending question."""
    if "vendors" in data:
        ids = data["vendors"].get(choice)
        if ids is None:
            return [Reply(ctx.t("That question has expired.", "यह सवाल अब पुराना हो गया है।"))]
        return _act(ctx, data["intent"], [ctx.owned(QuoteRequest, i) for i in ids])
    ctx.clear_expect()
    if choice != "yes":
        return [Reply(ctx.t("OK, nothing changed.", "ठीक है, कुछ नहीं बदला।"))]
    return _deliver(ctx, data["orders"])


def _act(ctx: Ctx, intent: str, orders: list[QuoteRequest]) -> list[Reply]:
    if intent == "vendor_followup":
        ctx.clear_expect()
        return [_followup(ctx, orders[0])]
    return [_confirm(ctx, orders)]


def _followup(ctx: Ctx, order: QuoteRequest) -> Reply:
    vendor = ctx.db.get(Vendor, order.vendor_id)
    message = _orders().followup_message(order, ctx.shop.language or "hi")
    link = wa_link(vendor.phone, message)
    name = escape(_vendor_name(vendor))
    text = ctx.t(
        f"Message for <b>{name}</b> is ready. Tap to send it on WhatsApp:",
        f"<b>{name}</b> के लिए मैसेज तैयार है। WhatsApp पर भेजने के लिए दबाएं:",
    )
    text += f"\n\n<i>{escape(message)}</i>"
    if link is None:
        no_phone = ctx.t("No phone number saved for this vendor.", "इस विक्रेता का फ़ोन नंबर सेव नहीं है।")
        return Reply(f"{text}\n\n{no_phone}")
    return Reply(text, [[Button(ctx.t("Send on WhatsApp", "WhatsApp पर भेजें"), url=link)]])


def _confirm(ctx: Ctx, orders: list[QuoteRequest]) -> Reply:
    qid = secrets.token_hex(3)
    ctx.expect(EXPECT, {"id": qid, "intent": "order_received", "orders": [o.id for o in orders]})
    name = escape(_vendor_name(ctx.db.get(Vendor, orders[0].vendor_id)))
    lines = [f"• {escape(line)}" for line in _items(ctx, orders)]
    head = ctx.t(f"Did this order from <b>{name}</b> arrive?", f"<b>{name}</b> का यह ऑर्डर आ गया?")
    foot = ctx.t("Stock is added when you tap Yes.", "“हाँ” दबाने पर स्टॉक जुड़ जाएगा।")
    buttons = [
        [Button(ctx.t("Yes, received", "हाँ, आ गया"), action=f"updates.order:{qid}:yes")],
        [Button(ctx.t("No", "नहीं"), action=f"updates.order:{qid}:no")],
    ]
    return Reply("\n".join([head, *lines, foot]), buttons)


def _deliver(ctx: Ctx, ids: list[int]) -> list[Reply]:
    orders = _orders()
    still_open = {o.id: o for o in orders.open_orders(ctx.db, ctx.shop.id)}
    done = [still_open[i] for i in ids if i in still_open]
    if not done:
        return [Reply(ctx.t("Already marked received.", "यह पहले ही मिला दर्ज है।"))]
    left = ctx.t("now", "अब")
    lines = []
    for order in done:
        orders.mark_delivered(ctx.db, order)
        product = ctx.db.get(Product, order.product_id)
        lines.append(
            f"{escape(product.name)} +{fmt(order.quantity)} ({left} {fmt(product.stock_qty)})"
        )
    ctx.enqueue("forecast.refresh", payload={"product_ids": sorted({o.product_id for o in done})})
    head = ctx.t("Order received ✓ Stock updated:", "ऑर्डर मिल गया ✓ स्टॉक जोड़ दिया:")
    return [Reply("\n".join([head, *lines]))]
