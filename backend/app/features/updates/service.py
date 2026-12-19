"""Apply parsed stock updates and answer stock questions from the database."""

import secrets
from datetime import date, datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import stock
from app.agent.types import Button, Ctx, Reply
from app.config import settings
from app.features.updates import parse
from app.matching import match_product, save_alias
from app.models import Product, ProductAlias, ProductBatch, Sale, Shop

AVG_DAYS = 14
EXPIRY_DAYS = 30
EXPECT = "updates.which"
QUESTION_MIN_SCORE = 60  # below this a "stock of X?" has no plausible product to offer
HI_MONTHS = "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split()


def local_today(shop: Shop) -> date:
    return datetime.now(ZoneInfo(shop.timezone or settings.TIMEZONE)).date()


def fmt(qty: float | None) -> str:
    return f"{qty or 0:.2f}".rstrip("0").rstrip(".")


def daily_avgs(db: Session, shop_id: int, today: date) -> dict[int, float]:
    """Mean units sold per day over the last AVG_DAYS full days, by product id."""
    rows = db.execute(
        select(Sale.product_id, func.sum(Sale.qty))
        .where(
            Sale.shop_id == shop_id,
            Sale.day >= today - timedelta(days=AVG_DAYS),
            Sale.day < today,
        )
        .group_by(Sale.product_id)
    )
    return {pid: (total or 0) / AVG_DAYS for pid, total in rows}


def catalog(db: Session, shop: Shop) -> list[str]:
    """One prompt line per product: 'name | aliases | ~N/day'."""
    products = db.execute(
        select(Product.id, Product.name, Product.unit).where(Product.shop_id == shop.id)
    ).all()
    aliases = _aliases(db, shop.id)
    avgs = daily_avgs(db, shop.id, local_today(shop))
    return [
        f"{name} | {', '.join(aliases.get(pid, [])) or '-'} | ~{fmt(avgs.get(pid, 0))} {unit}/day"
        for pid, name, unit in products
    ]


def implausible(item: dict, avg: float) -> bool:
    """Guards misheard numbers ("से 35" for "cetirizine 5") before anything is written."""
    if item["kind"] == "received":
        return item["quantity"] > max(500, 60 * avg)
    return item["quantity"] > max(25, 4 * avg)


def _sign(kind: str) -> str:
    return "+" if kind == "received" else "−"


def apply_item(ctx: Ctx, product: Product, item: dict, source: str) -> str:
    qty = item["quantity"]
    if item["kind"] == "received":
        stock.change_stock(ctx.db, product, qty, reason="received", source=source)
    else:
        stock.record_sale(ctx.db, product, qty, day=local_today(ctx.shop), source=source)
    left = ctx.t("left", "बचे")
    return (
        f"{escape(product.name)} {_sign(item['kind'])}{fmt(qty)} ({left} {fmt(product.stock_qty)})"
    )


def _which_entry(item: dict, match, min_score: float = 0) -> dict:
    return {
        **item,
        "check": "which",
        "options": [[p.id, p.name] for p, score in match.candidates[:3] if score >= min_score],
    }


def _aliases(db: Session, shop_id: int) -> dict[int, list[str]]:
    by_product: dict[int, list[str]] = {}
    for alias, pid in db.execute(
        select(ProductAlias.alias, ProductAlias.product_id).where(ProductAlias.shop_id == shop_id)
    ):
        by_product.setdefault(pid, []).append(alias)
    return by_product


def _grounded(heard: str, product: Product, aliases: list[str], qty: float) -> bool:
    """LLM items only: the product and its quantity must be audible in what was said."""
    names = [product.name, *aliases]
    return parse.evidenced(heard, names) and parse.quantity_heard(heard, qty)


def handle_update(
    ctx: Ctx, items: list[dict], source: str, heard: str | None = None
) -> list[Reply]:
    """Matched, plausible items apply in this transaction; the rest are asked one at a time.

    heard: the text an LLM parsed; its items are confirmed unless grounded in it."""
    avgs = daily_avgs(ctx.db, ctx.shop.id, local_today(ctx.shop))
    aliases = _aliases(ctx.db, ctx.shop.id) if heard else {}
    lines, pending, applied, seen = [], [], [], set()
    for item in items:
        match = match_product(ctx.db, ctx.shop.id, item["product_text"])
        product = match.product
        if product is None:
            pending.append(_which_entry(item, match))
            continue
        if product.id in seen:  # named twice in one message: usually a misheard second name
            pending.append({**item, "check": "again", "options": [[product.id, product.name]]})
            continue
        seen.add(product.id)
        if heard and not _grounded(heard, product, aliases.get(product.id, []), item["quantity"]):
            pending.append({**item, "check": "heard", "options": [[product.id, product.name]]})
            continue
        if implausible(item, avgs.get(product.id, 0)):
            pending.append(
                {
                    **item,
                    "check": "qty",
                    "options": [[product.id, product.name]],
                    "avg": round(avgs.get(product.id, 0), 1),
                }
            )
        else:
            lines.append(apply_item(ctx, product, item, source))
            applied.append(product.id)
    return finish(ctx, lines, applied, pending, source)


def finish(
    ctx: Ctx, lines: list[str], applied: list[int], pending: list[dict], source: str
) -> list[Reply]:
    replies = []
    if lines:
        header = (
            ctx.t("Got it ✓", "सुन लिया ✓")
            if source == "voice"
            else ctx.t("Noted ✓", "नोट कर लिया ✓")
        )
        replies.append(Reply("\n".join([header, *lines])))
    if applied:
        ctx.enqueue("forecast.refresh", payload={"product_ids": sorted(set(applied))})
    if pending:
        for entry in pending:
            entry.setdefault("id", secrets.token_hex(3))  # ties buttons to this one question
        ctx.expect(EXPECT, {"pending": pending, "source": source})
        replies.append(ask(ctx, pending[0]))
    else:
        ctx.clear_expect()
    return replies


def ask(ctx: Ctx, entry: dict) -> Reply:
    text = escape(entry["product_text"])
    pick = f"updates.pick:{entry['id']}"
    skip = [Button(ctx.t("Skip", "छोड़ें"), action=f"{pick}:skip")]
    if entry["check"] == "heard":
        pid, name = entry["options"][0]
        change = f"{_sign(entry['kind'])}{fmt(entry['quantity'])}"
        body = ctx.t(
            f"Did you say <b>{escape(name)} {change}</b>? I'm not sure I heard it right. "
            "Tap ✓, type the right number, or Skip and say it again.",
            f"क्या आपने <b>{escape(name)} {change}</b> कहा? ठीक से सुनाई नहीं दिया। "
            "सही है तो ✓ दबाएं, सही संख्या लिखें, या छोड़ें और दोबारा बोलें।",
        )
        return Reply(body, [[Button(f"✓ {change}", action=f"{pick}:{pid}")], skip])
    if entry["check"] == "again":
        pid, name = entry["options"][0]
        change = f"{_sign(entry['kind'])}{fmt(entry['quantity'])}"
        body = ctx.t(
            f"<b>{escape(name)}</b> came up twice. Add {change} more?",
            f"<b>{escape(name)}</b> दो बार आया। {change} और जोड़ें?",
        )
        return Reply(body, [[Button(f"✓ {change}", action=f"{pick}:{pid}")], skip])
    if entry["check"] == "qty":
        pid, name = entry["options"][0]
        change = f"{_sign(entry['kind'])}{fmt(entry['quantity'])}"
        body = ctx.t(
            f"<b>{escape(name)} {change}</b>? That is far above the usual "
            f"~{fmt(entry['avg'])}/day. Tap ✓ to confirm, or type the right number.",
            f"<b>{escape(name)} {change}</b>? यह रोज़ की ~{fmt(entry['avg'])} से बहुत ज़्यादा है। "
            "सही है तो ✓ दबाएं, नहीं तो सही संख्या लिखें।",
        )
        return Reply(body, [[Button(f"✓ {change}", action=f"{pick}:{pid}")], skip])
    if not entry["options"]:
        return Reply(ctx.t(f"I couldn't find “{text}”.", f"“{text}” नहीं मिला।"), [skip])
    if entry.get("kind") == "question":
        body = ctx.t(f"Which product is “{text}”?", f"“{text}” कौन सा प्रोडक्ट है?")
    else:
        change = f"{_sign(entry['kind'])}{fmt(entry['quantity'])}"
        body = ctx.t(
            f"Which product is “{text}” ({change})? Tap one or type its name.",
            f"“{text}” ({change}) कौन सा प्रोडक्ट है? चुनें या नाम लिखें।",
        )
    rows = [[Button(name, action=f"{pick}:{pid}")] for pid, name in entry["options"]]
    return Reply(body, [*rows, skip])


def resolve(ctx: Ctx, data: dict, product: Product | None, qty: float | None = None) -> list[Reply]:
    """Settles the first pending entry: product None skips it; returns the replies."""
    pending = list(data.get("pending") or [])
    entry = pending.pop(0)
    source = data.get("source") or "text"
    lines, applied, extra = [], [], []
    if product is not None:
        if entry["check"] == "which":
            save_alias(ctx.db, ctx.shop.id, entry["product_text"], product.id)
        if entry.get("kind") == "question":
            extra = [stock_of(ctx, product)]
        else:
            item = {**entry, "quantity": qty or entry["quantity"]}
            lines.append(apply_item(ctx, product, item, source))
            applied.append(product.id)
    replies = extra + finish(ctx, lines, applied, pending, source)
    return replies or [Reply(ctx.t("Skipped.", "छोड़ दिया।"))]


def answer(ctx: Ctx, question: dict, source: str) -> list[Reply]:
    qtype, text = question["type"], question.get("product_text")
    if qtype == "runs_out":
        return [runs_out(ctx)]
    if qtype == "expiring":
        return [expiring(ctx)]
    if qtype == "today_sales":
        return [today_sales(ctx)]
    if not text:
        return [
            Reply(ctx.t("Which product? e.g. “ORS stock?”", "कौन सा प्रोडक्ट? जैसे “ORS का स्टॉक?”"))
        ]
    match = match_product(ctx.db, ctx.shop.id, text)
    if match.product is not None:
        return [stock_of(ctx, match.product)]
    question = {"product_text": text, "quantity": 0, "kind": "question"}
    entry = _which_entry(question, match, QUESTION_MIN_SCORE)
    if not entry["options"]:
        return [Reply(ctx.t(f"I couldn't find “{escape(text)}”.", f"“{escape(text)}” नहीं मिला।"))]
    return finish(ctx, [], [], [entry], source)


def _days_left(product: Product, avg: float) -> float | None:
    if product.days_to_stockout is not None:
        return product.days_to_stockout
    return product.stock_qty / avg if avg > 0 else None


def stock_of(ctx: Ctx, product: Product) -> Reply:
    avg = daily_avgs(ctx.db, ctx.shop.id, local_today(ctx.shop)).get(product.id, 0)
    days = _days_left(product, avg)
    name, qty, unit = escape(product.name), fmt(product.stock_qty), escape(product.unit)
    text = ctx.t(f"{name}: <b>{qty}</b> {unit} left", f"{name}: <b>{qty}</b> {unit} बचे हैं")
    if days is not None:
        text += ctx.t(f" · ≈ {fmt(round(days))} days", f" · लगभग {fmt(round(days))} दिन")
    return Reply(text)


def runs_out(ctx: Ctx) -> Reply:
    avgs = daily_avgs(ctx.db, ctx.shop.id, local_today(ctx.shop))
    products = ctx.db.scalars(select(Product).where(Product.shop_id == ctx.shop.id))
    ranked = sorted(
        ((d, p) for p in products if (d := _days_left(p, avgs.get(p.id, 0))) is not None),
        key=lambda dp: dp[0],
    )[:5]
    if not ranked:
        return Reply(ctx.t("Not enough sales yet to tell.", "अभी इतनी बिक्री दर्ज नहीं कि बता सकूं।"))
    lines = [
        f"{i}. {escape(p.name)} · ≈ {fmt(round(d))} {ctx.t('days', 'दिन')} "
        f"({fmt(p.stock_qty)} {ctx.t('left', 'बचे')})"
        for i, (d, p) in enumerate(ranked, 1)
    ]
    return Reply("\n".join([ctx.t("<b>Running out first</b>", "<b>सबसे पहले खत्म होंगे</b>"), *lines]))


def expiring(ctx: Ctx) -> Reply:
    today = local_today(ctx.shop)
    rows = ctx.db.execute(
        select(Product.name, ProductBatch.qty, ProductBatch.expiry)
        .join(Product, Product.id == ProductBatch.product_id)
        .where(
            ProductBatch.shop_id == ctx.shop.id,
            ProductBatch.qty > 0,
            ProductBatch.expiry.is_not(None),
            ProductBatch.expiry <= today + timedelta(days=EXPIRY_DAYS),
        )
        .order_by(ProductBatch.expiry)
        .limit(10)
    ).all()
    if not rows:
        return Reply(
            ctx.t("Nothing expires in the next 30 days.", "अगले 30 दिन में कुछ एक्सपायर नहीं हो रहा।")
        )
    lines = [f"• {escape(name)} · {fmt(qty)} · {_day(ctx, day)}" for name, qty, day in rows]
    return Reply(
        "\n".join([ctx.t("<b>Expiring in 30 days</b>", "<b>30 दिन में एक्सपायर</b>"), *lines])
    )


def _day(ctx: Ctx, day: date) -> str:
    return ctx.t(day.strftime("%d %b"), f"{day.day} {HI_MONTHS[day.month - 1]}")


def today_sales(ctx: Ctx) -> Reply:
    rows = ctx.db.execute(
        select(Product.name, Product.sell_price, func.sum(Sale.qty), func.sum(Sale.amount))
        .join(Product, Product.id == Sale.product_id)
        .where(Sale.shop_id == ctx.shop.id, Sale.day == local_today(ctx.shop))
        .group_by(Product.id)
        .order_by(func.sum(Sale.qty).desc())
    ).all()
    if not rows:
        return Reply(ctx.t("No sales recorded today yet.", "आज अभी तक कोई बिक्री दर्ज नहीं हुई।"))
    units = sum(qty for _, _, qty, _ in rows)
    value = sum(
        amount if amount is not None else qty * (price or 0) for _, price, qty, amount in rows
    )
    head = ctx.t(
        f"<b>Today's sales</b>: {fmt(units)} items", f"<b>आज की बिक्री</b>: {fmt(units)} आइटम"
    )
    if value:
        head += f" · ₹{value:,.0f}"
    lines = [f"• {escape(name)} {fmt(qty)}" for name, _, qty, _ in rows[:10]]
    return Reply("\n".join([head, *lines]))
