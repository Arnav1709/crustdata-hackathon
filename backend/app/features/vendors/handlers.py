"""Chat side: Find vendors, vendor replies, Approve → Confirm order → Pay → Paid."""

import html

from app.agent.registry import action, expect, handler
from app.agent.types import Button, Ctx, Reply
from app.features.vendors import orders, quotes, replies
from app.features.vendors.jobs import search_running, start_search
from app.models import Product, QuoteRequest, Vendor

REPLY_KINDS = {"text", "photo", "voice", "audio"}


@action("vendors.find")
def find_vendors(ctx: Ctx, args: list[str]) -> list[Reply]:
    product = ctx.owned(Product, args[0] if args else 0)
    name = html.escape(product.name)
    if search_running(ctx.db, ctx.shop.id, product.id):
        return [Reply(ctx.t(f"Still searching for {name}…", f"{name} के लिए खोज जारी है…"))]
    qty = _float(args[1]) if len(args) > 1 else None
    start_search(ctx.db, ctx.shop, product, qty, ctx.inbound.channel)
    return [
        Reply(
            ctx.t(
                f"🔎 Searching distributors near you for <b>{name}</b>…",
                f"🔎 <b>{name}</b> के लिए पास के डिस्ट्रीब्यूटर ढूँढ रहा हूँ…",
            )
        )
    ]


def _float(raw: str) -> float | None:
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if 0 < value <= 100_000 else None


@action("quotes.reply")
def ask_reply(ctx: Ctx, args: list[str]) -> list[Reply]:
    product = ctx.owned(Product, args[0] if args else 0)
    name = html.escape(product.name)
    if not quotes.open_quotes(
        ctx.db, ctx.shop.id, product_id=product.id, statuses=("sent", "replied")
    ):
        return [
            Reply(
                ctx.t(
                    f"No open quote requests for {name}.",
                    f"{name} के लिए कोई खुला रेट-अनुरोध नहीं है।",
                ),
                [
                    [
                        Button(
                            ctx.t("🔎 Find vendors", "🔎 विक्रेता खोजें"),
                            action=f"vendors.find:{product.id}",
                        )
                    ]
                ],
            )
        ]
    ctx.expect("quotes.reply", {"product_id": product.id})
    return [
        Reply(
            ctx.t(
                f"Send the vendor's reply for {name}: paste the text, a screenshot or a "
                "voice note. "
                "Mention the vendor's name if you can.",
                f"{name} के लिए विक्रेता का जवाब भेजें: टेक्स्ट, स्क्रीनशॉट या वॉइस नोट। "
                "हो सके तो विक्रेता का नाम भी लिखें।",
            )
        )
    ]


@expect("quotes.reply")
def reply_expected(ctx: Ctx, data: dict) -> list[Reply] | None:
    if ctx.inbound.kind not in REPLY_KINDS:
        return None
    return _reply(ctx, data.get("product_id"), expecting=True)


@handler(name="quotes.forwarded", kinds=REPLY_KINDS, priority=20)
def forwarded_reply(ctx: Ctx) -> list[Reply] | None:
    if not ctx.inbound.forwarded:
        return None
    return _reply(ctx, None, expecting=False)


def _reply(ctx: Ctx, product_id: int | None, *, expecting: bool) -> list[Reply] | None:
    candidates = quotes.open_quotes(
        ctx.db, ctx.shop.id, product_id=product_id, statuses=("sent", "replied")
    )
    if not candidates:
        return None
    inbound = ctx.inbound
    ctx.db.commit()  # vision / STT / LLM below
    text = replies.text_of(inbound.kind, inbound.text, inbound.file)
    if inbound.kind in ("voice", "audio"):
        inbound.text = text
    if not text:
        if not expecting:
            return None
        return [
            Reply(
                ctx.t(
                    "I couldn't read that. Please type the vendor's reply.",
                    "यह पढ़ नहीं पाया। कृपया विक्रेता का जवाब टाइप करें।",
                )
            )
        ]

    vendors = {v.id: v for v in (ctx.db.get(Vendor, q.vendor_id) for q in candidates)}
    picked = _pick(text, candidates, vendors)
    q = picked or candidates[-1]
    product = ctx.db.get(Product, q.product_id)
    parsed = replies.parse(
        text,
        product_name=product.name,
        quantity=q.quantity,
        unit=product.unit,
        unit_cost=product.unit_cost,
    )
    if parsed is None and replies.unavailable(text):
        parsed = {"price_per_unit": None, "total": None, "delivery_days": None, "method": "rules"}
    if parsed is None:
        if not expecting:
            return None
        return [
            Reply(
                ctx.t(
                    "I couldn't find a price in that. "
                    "Type it like: <i>₹14.5 per strip, kal delivery</i>",
                    "इसमें रेट नहीं मिला। ऐसे लिखें: <i>₹14.5 प्रति स्ट्रिप, कल डिलीवरी</i>",
                )
            )
        ]
    if picked is None and len({c.vendor_id for c in candidates}) > 1:
        ctx.expect(
            "quotes.reply",
            {"product_id": product_id, "pending": {"text": text[:2000], "parsed": parsed}},
        )
        seen, rows = set(), []
        for c in reversed(candidates):
            if c.vendor_id not in seen:
                seen.add(c.vendor_id)
                label = vendors[c.vendor_id].name
                if product_id is None:
                    label = f"{label} · {ctx.db.get(Product, c.product_id).name}"
                rows.append([Button(label[:60], action=f"quotes.pick:{c.id}")])
        return [Reply(ctx.t("Which vendor sent this?", "यह किस विक्रेता का जवाब है?"), rows[:8])]
    ctx.clear_expect()
    return _apply(ctx, q, text, parsed)


def _pick(text: str, candidates: list[QuoteRequest], vendors: dict) -> QuoteRequest | None:
    by_vendor: dict[int, QuoteRequest] = {}
    for q in candidates:
        by_vendor[q.vendor_id] = q  # latest request per vendor
    if len(by_vendor) == 1:
        return next(iter(by_vendor.values()))
    options = [
        (vid, replies.name_variants(vendors[vid].name, vendors[vid].contact_name))
        for vid in by_vendor
    ]
    vid = replies.match_vendor(text, options)
    return by_vendor.get(vid) if vid is not None else None


@action("quotes.pick")
def pick_vendor(ctx: Ctx, args: list[str]) -> list[Reply]:
    q = ctx.owned(QuoteRequest, args[0] if args else 0)
    pending = ((ctx.shop.chat_state or {}).get("data") or {}).get("pending")
    if not pending:
        return [Reply(ctx.t("Please send the vendor's reply again.", "विक्रेता का जवाब फिर से भेजें।"))]
    ctx.clear_expect()
    return _apply(ctx, q, pending["text"], pending["parsed"])


def _apply(ctx: Ctx, q: QuoteRequest, text: str, parsed: dict) -> list[Reply]:
    product = ctx.db.get(Product, q.product_id)
    vendor = ctx.db.get(Vendor, q.vendor_id)
    try:
        quotes.record_reply(ctx.db, q, text, parsed, product)
    except quotes.IllegalTransition as exc:
        return [_illegal(ctx, exc)]
    got = ctx.t(
        f"Got it: <b>{html.escape(vendor.name)}</b> quoted {quotes.money(q.price_per_unit)}/"
        f"{html.escape(product.unit or '')}",
        f"नोट किया: <b>{html.escape(vendor.name)}</b> का रेट {quotes.money(q.price_per_unit)}/"
        f"{html.escape(product.unit or '')}",
    )
    if q.price_per_unit is None:
        got = ctx.t(
            f"Noted: {html.escape(vendor.name)} has no price / no stock.",
            f"नोट किया: {html.escape(vendor.name)} के पास रेट/स्टॉक नहीं।",
        )
    return [Reply(got), quotes.comparison_reply(ctx.db, ctx.shop, product)]


def _illegal(ctx: Ctx, exc: quotes.IllegalTransition) -> Reply:
    return Reply(
        ctx.t(
            f"That quote is {exc.current} now, so I can't do that.",
            f"यह रेट-अनुरोध अब '{exc.current}' है, इसलिए यह नहीं हो सकता।",
        )
    )


@action("quotes.approve")
def approve(ctx: Ctx, args: list[str]) -> list[Reply]:
    q = ctx.owned(QuoteRequest, args[0] if args else 0)
    if q.status in ("ordered", "paid"):
        return [_ordered_reply(ctx, q)]
    try:
        quotes.approve(ctx.db, q)
    except quotes.IllegalTransition as exc:
        return [_illegal(ctx, exc)]
    product = ctx.db.get(Product, q.product_id)
    vendor = ctx.db.get(Vendor, q.vendor_id)
    days = (
        ""
        if q.delivery_days is None
        else ctx.t(f", delivery in {q.delivery_days} d", f", डिलीवरी {q.delivery_days} दिन में")
    )
    amount = quotes.qty_text(q.quantity, product.unit)
    text = ctx.t(
        f"Order <b>{html.escape(product.name)}</b>, {amount} "
        f"from <b>{html.escape(vendor.name)}</b> "
        f"at {quotes.money(q.price_per_unit)} each = <b>{quotes.money(q.total)}</b>{days}?",
        f"<b>{html.escape(vendor.name)}</b> से <b>{html.escape(product.name)}</b>, {amount}, "
        f"{quotes.money(q.price_per_unit)} के रेट से = <b>{quotes.money(q.total)}</b>{days}। ऑर्डर करें?",
    )
    stated = quotes.stated_total(q)
    if stated is not None:
        text += ctx.t(
            f"\n⚠️ The vendor wrote a total of {quotes.money(stated)}. "
            f"You'll pay {quotes.money(q.total)} (price × quantity), so check with them first.",
            f"\n⚠️ विक्रेता ने कुल {quotes.money(stated)} लिखा है। भुगतान "
            f"{quotes.money(q.total)} (रेट × मात्रा) का होगा, पहले उनसे पक्का कर लें।",
        )
    buttons = [
        [
            Button(ctx.t("✅ Confirm order", "✅ ऑर्डर पक्का करें"), action=f"quotes.confirm:{q.id}"),
            Button(ctx.t("✖ Cancel", "✖ रद्द करें"), action=f"quotes.cancel:{q.id}"),
        ]
    ]
    return [Reply(text, buttons)]


@action("quotes.confirm")
def confirm(ctx: Ctx, args: list[str]) -> list[Reply]:
    q = ctx.owned(QuoteRequest, args[0] if args else 0)
    vendor = ctx.db.get(Vendor, q.vendor_id)
    product = ctx.db.get(Product, q.product_id)
    try:
        quotes.confirm(ctx.db, ctx.shop, q, vendor, product)
    except quotes.IllegalTransition as exc:
        return [_illegal(ctx, exc)]
    return [_ordered_reply(ctx, q)]


def _ordered_reply(ctx: Ctx, q: QuoteRequest) -> Reply:
    vendor = ctx.db.get(Vendor, q.vendor_id)
    product = ctx.db.get(Product, q.product_id)
    if q.status == "paid":
        return Reply(ctx.t("Already paid ✓", "भुगतान हो चुका है ✓"))
    text = ctx.t(
        f"✅ Ordered from <b>{html.escape(vendor.name)}</b>. Send the order on WhatsApp, "
        "then pay when you're ready.",
        f"✅ <b>{html.escape(vendor.name)}</b> को ऑर्डर पक्का। WhatsApp पर ऑर्डर भेजें, फिर भुगतान करें।",
    )
    buttons = []
    link = quotes.quote_wa_link(ctx.shop, q, vendor, product)
    if link:
        buttons.append(
            [Button(ctx.t("💬 Send order on WhatsApp", "💬 WhatsApp पर ऑर्डर भेजें"), url=link)]
        )
    if q.total:
        label = ctx.t(f"💳 Pay {quotes.money(q.total)}", f"💳 {quotes.money(q.total)} भुगतान करें")
        buttons.append([Button(label, action=f"quotes.pay:{q.id}")])
    return Reply(text, buttons)


@action("quotes.cancel")
def cancel(ctx: Ctx, args: list[str]) -> list[Reply]:
    q = ctx.owned(QuoteRequest, args[0] if args else 0)
    try:
        changed = quotes.cancel(ctx.db, q)
    except quotes.IllegalTransition as exc:
        return [_illegal(ctx, exc)]
    if not changed:
        return [Reply(ctx.t("Already cancelled.", "पहले ही रद्द है।"))]
    product = ctx.db.get(Product, q.product_id)
    return [
        Reply(ctx.t("Cancelled. Nothing was ordered.", "रद्द किया। कोई ऑर्डर नहीं हुआ।")),
        quotes.comparison_reply(ctx.db, ctx.shop, product),
    ]


@action("quotes.pay")
def pay(ctx: Ctx, args: list[str]) -> list[Reply]:
    q = ctx.owned(QuoteRequest, args[0] if args else 0)
    if q.status == "paid":
        return [Reply(ctx.t("Already paid ✓", "भुगतान हो चुका है ✓"))]
    if q.status != "ordered" or not q.total:
        return [Reply(ctx.t("Confirm the order first.", "पहले ऑर्डर पक्का करें।"))]
    vendor = ctx.db.get(Vendor, q.vendor_id)
    if not vendor.upi_vpa:
        ctx.expect("quotes.vpa", {"quote_id": q.id})
        return [
            Reply(
                ctx.t(
                    f"Send {html.escape(vendor.name)}'s UPI ID (like <i>name@okhdfcbank</i>).",
                    f"{html.escape(vendor.name)} की UPI ID भेजें (जैसे <i>name@okhdfcbank</i>)।",
                )
            )
        ]
    return [_pay_reply(ctx, q, vendor)]


def _pay_reply(ctx: Ctx, q: QuoteRequest, vendor: Vendor) -> Reply:
    # Telegram rejects upi:// buttons, so the button opens the pay page, which opens UPI.
    link = orders.pay_url(q)
    text = ctx.t(
        f"Pay <b>{quotes.money(q.total)}</b> to {html.escape(vendor.name)} "
        f"(<code>{html.escape(vendor.upi_vpa)}</code>) in your UPI app, or scan the QR on the "
        "dashboard. Tap Paid when done.",
        f"{html.escape(vendor.name)} (<code>{html.escape(vendor.upi_vpa)}</code>) को "
        f"<b>{quotes.money(q.total)}</b> UPI से भेजें, या डैशबोर्ड पर QR स्कैन करें। "
        "भेजने के बाद Paid दबाएँ।",
    )
    return Reply(
        text,
        [
            [
                Button(
                    ctx.t(f"💳 Pay {quotes.money(q.total)}", f"💳 {quotes.money(q.total)} भेजें"),
                    url=link,
                )
            ],
            [Button(ctx.t("✅ Paid", "✅ भुगतान हो गया"), action=f"quotes.paid:{q.id}")],
        ],
    )


@expect("quotes.vpa")
def vpa_expected(ctx: Ctx, data: dict) -> list[Reply] | None:
    if ctx.inbound.kind != "text":
        return None
    q = ctx.owned(QuoteRequest, data.get("quote_id") or 0)
    vpa = quotes.valid_vpa(ctx.inbound.text)
    if vpa is None:
        return [
            Reply(
                ctx.t(
                    "That doesn't look like a UPI ID. It looks like <i>name@bank</i>. "
                    "/cancel to stop.",
                    "यह UPI ID नहीं लगती। सही रूप: <i>name@bank</i>। रोकने के लिए /cancel",
                )
            )
        ]
    vendor = ctx.db.get(Vendor, q.vendor_id)
    vendor.upi_vpa = vpa
    ctx.clear_expect()
    if q.status != "ordered":
        return [Reply(ctx.t("UPI ID saved.", "UPI ID सेव हो गई।"))]
    return [_pay_reply(ctx, q, vendor)]


@action("quotes.paid")
def paid(ctx: Ctx, args: list[str]) -> list[Reply]:
    q = ctx.owned(QuoteRequest, args[0] if args else 0)
    try:
        changed = quotes.mark_paid(ctx.db, q)
    except quotes.IllegalTransition as exc:
        return [_illegal(ctx, exc)]
    if not changed:
        return [Reply(ctx.t("Already marked paid ✓", "पहले ही भुगतान दर्ज है ✓"))]
    return [
        Reply(
            ctx.t(
                f"Marked paid: {quotes.money(q.total)} ✓", f"भुगतान दर्ज: {quotes.money(q.total)} ✓"
            )
        )
    ]


@action("orders.buy")
def buy(ctx: Ctx, args: list[str]) -> list[Reply]:
    product = ctx.owned(Product, args[0] if args else 0)
    vendor = ctx.owned(Vendor, args[1] if len(args) > 1 else 0)
    qty = (_float(args[2]) if len(args) > 2 else None) or quotes.default_quantity(ctx.db, product)
    order = orders.create_order(ctx.db, ctx.shop, product, vendor, qty)
    if order is None:
        return [
            Reply(
                ctx.t(
                    f"{html.escape(vendor.name)} has no price for {html.escape(product.name)}.",
                    f"{html.escape(vendor.name)} के पास {html.escape(product.name)} का रेट नहीं है।",
                )
            )
        ]
    return [orders.pay_reply(ctx.db, ctx.shop, order)]


@action("orders.received")
def received(ctx: Ctx, args: list[str]) -> list[Reply]:
    order = ctx.owned(QuoteRequest, args[0] if args else 0)
    product = ctx.db.get(Product, order.product_id)
    try:
        changed = orders.mark_delivered(ctx.db, order, source="text")
    except quotes.IllegalTransition as exc:
        return [_illegal(ctx, exc)]
    if not changed:
        return [Reply(ctx.t("Already marked received ✓", "पहले ही दर्ज है ✓"))]
    amount = quotes.qty_text(order.quantity, product.unit)
    return [
        Reply(
            ctx.t(
                f"📦 Received: {html.escape(product.name)} +{amount} "
                f"(now {quotes.qty_text(product.stock_qty, product.unit)}).",
                f"📦 माल आ गया: {html.escape(product.name)} +{amount} "
                f"(अब {quotes.qty_text(product.stock_qty, product.unit)})।",
            )
        )
    ]
