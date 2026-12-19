"""One message after an end-of-day sales upload: what may run out, who sells it, at what price."""

import html

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.types import Button, Reply
from app.config import settings
from app.features.vendors import catalog, orders, quotes
from app.features.vendors.quotes import money, qty_text, tr
from app.features.vendors.whatsapp import wa_link
from app.models import Product, Shop

EXTRA_DAYS = 2  # a little earlier than the stockout alert, like the morning summary
MAX_ITEMS = 3
MAX_VENDORS = 3


def shortlist(db: Session, shop: Shop) -> list[tuple[Product, float]]:
    """Runs out within lead time + 1 + EXTRA_DAYS, soonest first; products on order skipped."""
    on_order = {o.product_id for o in orders.open_orders(db, shop.id)}
    out = []
    for p in db.scalars(select(Product).where(Product.shop_id == shop.id)):
        left = quotes.days_left(db, p)
        if p.id not in on_order and left is not None and left <= p.lead_time_days + 1 + EXTRA_DAYS:
            out.append((p, left))
    return sorted(out, key=lambda x: (x[1], x[0].name))


def reply(db: Session, shop: Shop) -> tuple[Reply, list[int]] | None:
    """The message and the product ids it covers; None when nothing runs low."""
    items = shortlist(db, shop)
    if not items:
        return None
    if not catalog.vendors(db, shop) and settings.DEMO_MODE:
        catalog.seed(db, shop)
    lines = [tr(shop, "📉 <b>Likely to run out soon</b>", "📉 <b>ये जल्द ख़त्म हो सकते हैं</b>")]
    buttons: list[list[Button]] = []
    for i, (product, left) in enumerate(items[:MAX_ITEMS], 1):
        qty = quotes.default_quantity(db, product)
        name, amount, days = html.escape(product.name), qty_text(qty, product.unit), round(left)
        lines.append(
            tr(
                shop,
                f"\n{i}. <b>{name}</b>: ~{days} days left · order {amount}",
                f"\n{i}. <b>{name}</b>: ~{days} दिन बचा · ऑर्डर {amount}",
            )
        )
        offers = catalog.offers(db, shop, product, qty, left)[:MAX_VENDORS]
        for o in offers:
            late = tr(shop, " ⚠️ late", " ⚠️ देर से") if o.late else ""
            lines.append(
                f"   • {html.escape(o.vendor.name)}: {money(o.price)}/{html.escape(product.unit)}"
                f" = <b>{money(o.total)}</b> · {catalog.lead_text(shop, o.lead_hours)}{late}"
            )
            message = orders.order_text(shop, o.vendor, product, qty, o.price)
            short = f"{product.name[:18]} · {catalog.short_name(o.vendor)} ₹{o.total:,.0f}"
            row = []
            if link := wa_link(o.vendor.phone, message):
                row.append(Button(f"💬 {short}"[:60], url=link))
            row.append(
                Button(
                    tr(shop, "🛒 Order", "🛒 ऑर्डर"),
                    action=f"orders.buy:{product.id}:{o.vendor.id}:{qty:g}",
                )
            )
            buttons.append(row)
        if not offers:
            lines.append(tr(shop, "   No prices yet.", "   अभी कोई रेट नहीं।"))
            buttons.append(
                [
                    Button(
                        tr(
                            shop,
                            f"🔎 Find vendors: {product.name}",
                            f"🔎 विक्रेता खोजें: {product.name}",
                        )[:60],
                        action=f"vendors.find:{product.id}",
                    )
                ]
            )
    if len(items) > MAX_ITEMS:
        more = len(items) - MAX_ITEMS
        lines.append(tr(shop, f"\n+{more} more on the dashboard.", f"\n+{more} और डैशबोर्ड पर।"))
    lines.append(
        tr(
            shop,
            "\n💬 sends the order on WhatsApp (message ready, just press send). "
            "🛒 orders and pays here.",
            "\n💬 से WhatsApp पर ऑर्डर जाएगा (मैसेज तैयार, बस भेजें)। 🛒 से यहीं ऑर्डर और भुगतान।",
        )
    )
    return Reply("\n".join(lines), buttons), [p.id for p, _ in items[:MAX_ITEMS]]
