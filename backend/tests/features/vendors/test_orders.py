from datetime import UTC, datetime, timedelta
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from app import jobs
from app.config import settings
from app.features.vendors import catalog, orders, quotes, shortage
from app.models import Job, Product, QuoteRequest, Shop, Vendor


def out(messages: list[dict]) -> list[dict]:
    return [m["payload"] for m in messages if m["payload"]["direction"] == "out"]


def targets(payload: dict) -> list[str]:
    return [b.get("action") or b.get("url") for row in payload["buttons"] for b in row]


@pytest.fixture
def demo(db, shop, monkeypatch) -> dict[str, Vendor]:
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    vendors = catalog.seed(db, shop)
    db.commit()
    return {v.meta["catalog"]: v for v in vendors}


@pytest.fixture
def dolo(make_product, make_sales):
    """~2 days of stock left: 20 strips at 10 a day."""
    p = make_product(name="Dolo 650", stock_qty=20, unit_cost=26.0, lead_time_days=3)
    make_sales(p, days=30, base=10)
    return p


def test_catalog_vendors_prices_and_phone_override(db, shop, make_product, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_VENDOR_PHONE", "98765 43210")
    first = catalog.seed(db, shop)
    again = catalog.seed(db, shop)
    db.commit()
    assert [v.id for v in first] == [v.id for v in again]
    phones = {v.meta["catalog"]: v.phone for v in again}
    assert phones == {
        "mahesh": "+919876543210",
        "balaji": "+919000000102",
        "omsai": "+919000000103",
    }
    mahesh = next(v for v in again if v.contact_name == "Mahesh Gupta")
    assert (mahesh.name, mahesh.source, mahesh.lead_time_days) == ("Mahesh Traders", "demo", 1)

    p = make_product(name="ORS sachets", unit_cost=18.0)
    prices = [catalog.price(v, p) for v in again]
    assert prices == [catalog.price(v, p) for v in again]  # deterministic
    for v, price in zip(again, prices, strict=True):
        expected = 18.0 * v.meta["price_factor"]
        assert abs(price - expected) <= expected * 0.03 + 0.25 and (price * 2).is_integer()
    assert catalog.price(mahesh, make_product(name="Free", unit_cost=None, sell_price=None)) is None


def test_price_list_api(client, db, shop, demo, dolo, make_product):
    make_product(name="ORS sachets", unit_cost=18.0, stock_qty=500)
    body = client.get("/api/vendors/prices", headers={"X-Shop-Id": str(shop.id)}).json()
    assert [v["name"] for v in body["vendors"]] == [
        "Mahesh Traders",
        "Balaji Wholesale Agencies",
        "Om Sai Distributors",
    ]
    first = body["items"][0]
    assert first["name"] == "Dolo 650" and round(first["days_left"]) == 2
    assert first["prices"] == {str(v.id): catalog.price(v, dolo) for v in demo.values()}


def test_shortage_summary_replaces_stockout_alerts(
    db, shop, demo, dolo, make_product, run_jobs, events_of
):
    make_product(name="ORS sachets", stock_qty=500)  # plenty: not listed
    shop.meta = {"alerts_enabled": True, "shortage_due": 7}
    jobs.enqueue(db, shop.id, "alerts.check", payload={"product_ids": None})
    db.commit()
    run_jobs()

    db.refresh(shop)
    assert "shortage_due" not in shop.meta
    stockout_jobs = db.scalar(
        select(func.count()).select_from(Job).where(Job.job_type == "alerts.stockout")
    )
    assert stockout_jobs == 0
    [alert] = events_of("alert.raised")
    assert alert["product_ids"] == [dolo.id]
    text = alert["text"]
    assert "<b>Dolo 650</b>: ~2 दिन बचा" in text and "ORS" not in text
    qty = quotes.default_quantity(db, dolo)
    mahesh = demo["mahesh"]
    price = catalog.price(mahesh, dolo)
    assert (
        f"Mahesh Traders: {quotes.money(price)}/strip = <b>{quotes.money(price * qty)}</b>" in text
    )
    assert text.count("   • ") == 3

    msg = [m for m in events_of("chat.message") if m["direction"] == "out"][-1]
    links = [t for t in targets(msg) if t.startswith("https://wa.me/919000000101?text=")]
    assert len(links) == 1
    assert "Dolo 650" in unquote(links[0]) and quotes.money(price * qty) in unquote(links[0])
    assert f"orders.buy:{dolo.id}:{mahesh.id}:{qty:g}" in targets(msg)
    assert all(len(t.encode()) <= 64 for t in targets(msg) if not t.startswith("http"))
    rows = msg["buttons"]
    assert len(rows) == 3 and all(len(row) == 2 for row in rows)  # one row per vendor
    assert f"💬 Mahesh ₹{price * qty:,.0f}" in [row[0]["text"] for row in rows]
    assert {row[1]["text"] for row in rows} == {"🛒 ऑर्डर"}
    assert all(len(b["text"]) <= 20 for row in rows for b in row)


def test_vendor_button_labels_fit_a_phone(make_product):
    long = Vendor(name="Shree Venkateshwara Pharmaceutical Distributors")
    for prefix, total in (("", 2475.0), ("3·", 1234567.0)):
        label = shortage.vendor_label(prefix, long, total)
        assert len(label) <= 20 and label.startswith(f"💬 {prefix}Shr")
        assert label.endswith(f" ₹{total:,.0f}")
    assert shortage.num(1, 1) == "" and shortage.num(2, 5) == "2·"


def test_shortage_without_catalog_offers_vendor_search(db, shop, dolo, run_jobs, events_of):
    shop.meta = {"shortage_due": 1}
    jobs.enqueue(db, shop.id, "alerts.check", payload={"product_ids": None})
    db.commit()
    run_jobs()
    msg = [m for m in events_of("chat.message") if m["direction"] == "out"][-1]
    assert targets(msg) == [f"vendors.find:{dolo.id}"]
    assert db.scalar(select(func.count()).select_from(Vendor)) == 0  # not DEMO_MODE


def test_pay_token_flow(chat, inbound, client, db, shop, demo, dolo, events_of):
    mahesh, balaji = demo["mahesh"], demo["balaji"]
    reply = out(chat(inbound("callback", action=f"orders.buy:{dolo.id}:{mahesh.id}:100")))[0]
    chat(inbound("callback", action=f"orders.buy:{dolo.id}:{mahesh.id}:100"))  # double tap
    other_reply = chat(inbound("callback", action=f"orders.buy:{dolo.id}:{balaji.id}:100"))
    [order, other] = db.scalars(select(QuoteRequest).order_by(QuoteRequest.id)).all()
    price = catalog.price(mahesh, dolo)
    token = order.meta["pay_token"]
    assert (order.status, order.quantity, order.total) == ("approved", 100, round(price * 100, 2))
    assert len(token) >= 24 and token != other.meta["pay_token"]
    assert targets(reply) == [orders.public_url(f"/pay/{token}")]
    assert f"{quotes.money(order.total)} भुगतान करें" in reply["buttons"][0][0]["text"]
    assert out(other_reply)[0]["buttons"][0][0]["url"].endswith(other.meta["pay_token"])

    page = client.get(f"/api/pay/{token}").json()
    assert page["amount"] == order.total and page["status"] == "approved"
    assert page["upi_link"] == (
        f"upi://pay?pa=9798464041@upi&pn=StockSense%20Demo&am={order.total:.2f}"
        f"&cu=INR&tn=SS-{order.id}"
    )
    assert page["items"] == [
        {
            "name": "Dolo 650",
            "unit": "strip",
            "quantity": 100,
            "price_per_unit": price,
            "total": order.total,
        }
    ]
    for bad in (token[:-1] + ("A" if token[-1] != "A" else "B"), "short", "x" * 70):
        assert client.get(f"/api/pay/{bad}").status_code == 404
        assert client.post(f"/api/pay/{bad}/confirm").status_code == 404

    before = len(events_of("chat.message"))
    paid = client.post(f"/api/pay/{token}/confirm", json={"amount": 1}).json()
    assert paid["status"] == "paid" and paid["amount"] == order.total  # amount never from client
    again = client.post(f"/api/pay/{token}/confirm").json()
    assert again == paid
    messages = events_of("chat.message")[before:]
    assert len(messages) == 1  # idempotent: one "order placed" message
    placed = messages[0]
    assert "भुगतान हो गया" in placed["text"] and "Mahesh Traders" in placed["text"]
    assert targets(placed)[0].startswith("https://wa.me/919000000101?text=")
    assert targets(placed)[1] == f"orders.received:{order.id}"

    db.expire_all()
    order, other = db.get(QuoteRequest, order.id), db.get(QuoteRequest, other.id)
    assert (order.status, other.status) == ("paid", "cancelled")
    eta = orders.eta(order)
    expected = datetime.now(UTC) + timedelta(hours=6)
    assert abs((eta - expected).total_seconds()) < 60
    assert catalog.eta_text(shop, eta) in placed["text"]
    sent = unquote(targets(placed)[0])
    assert f"कृपया {catalog.eta_text(shop, eta)} तक डिलीवरी कर दें।" in sent  # same ETA both sides
    assert client.post(f"/api/pay/{other.meta['pay_token']}/confirm").status_code == 409
    statuses = [e["status"] for e in events_of("quote.updated") if e["quote_id"] == order.id]
    assert statuses == ["approved", "ordered", "paid"]


def test_eta_text_in_shop_language(shop):
    tz = ZoneInfo("Asia/Kolkata")
    today = datetime.now(tz).replace(hour=18, minute=0, second=0, microsecond=0)
    tomorrow = (today + timedelta(days=1)).replace(hour=9, minute=30)
    assert catalog.eta_text(shop, today) == "आज शाम 6:00 बजे"
    assert catalog.eta_text(shop, tomorrow.astimezone(UTC)) == "कल सुबह 9:30 बजे"
    shop.language = "en"
    assert catalog.eta_text(shop, today) == "today, 6:00 PM"
    assert catalog.eta_text(shop, tomorrow) == "tomorrow, 9:30 AM"
    later = today + timedelta(days=3)
    assert catalog.eta_text(shop, later) == later.strftime("%a %d %b") + ", 6:00 PM"


def test_order_message_carries_the_eta_the_shop_was_told(shop, dolo):
    tz = ZoneInfo("Asia/Kolkata")
    tomorrow = (datetime.now(tz) + timedelta(days=1)).replace(hour=9, minute=30, second=0)
    order = QuoteRequest(quantity=100, price_per_unit=26.0, total=2600.0, delivery_days=3,
                         meta={"eta": tomorrow.astimezone(UTC).isoformat()})  # fmt: skip
    assert "कृपया कल सुबह 9:30 बजे तक डिलीवरी कर दें।" in quotes.order_message(shop, order, dolo)
    shop.language = "en"
    assert "Please deliver by tomorrow, 9:30 AM." in quotes.order_message(shop, order, dolo)


def test_received_action_adds_stock(chat, inbound, client, db, shop, demo, dolo, run_jobs):
    chat(inbound("callback", action=f"orders.buy:{dolo.id}:{demo['mahesh'].id}:50"))
    order = db.scalar(select(QuoteRequest))
    early = out(chat(inbound("callback", action=f"orders.received:{order.id}")))[0]
    assert "approved" in early["text"]  # never placed: nothing added
    client.post(f"/api/pay/{order.meta['pay_token']}/confirm")
    done = out(chat(inbound("callback", action=f"orders.received:{order.id}")))[0]
    twice = out(chat(inbound("callback", action=f"orders.received:{order.id}")))[0]
    db.expire_all()
    assert db.get(Product, dolo.id).stock_qty == 70
    assert "+50 strip" in done["text"] and "✓" in twice["text"]
    assert db.get(QuoteRequest, order.id).status == "delivered"


def test_demo_preload_seeds_mahesh_order_due_today(db, shop, run_jobs, events_of):
    db.add(Job(shop_id=shop.id, job_type="demo.preload", key="k", payload={"reset": True}))
    db.commit()
    run_jobs()
    demo_shop = db.scalar(select(Shop).where(Shop.is_demo.is_(True)))
    assert demo_shop.meta["alerts_enabled"] is True
    [order] = orders.open_orders(db, demo_shop.id)
    vendor, product = db.get(Vendor, order.vendor_id), db.get(Product, order.product_id)
    assert (vendor.contact_name, product.name, order.status) == (
        "Mahesh Gupta",
        "ORS sachets",
        "paid",
    )
    tz = ZoneInfo(demo_shop.timezone)
    due = orders.eta(order).astimezone(tz)
    assert (due.date(), due.hour) == (datetime.now(tz).date(), 10)
    assert order.total == round(catalog.price(vendor, product) * 200, 2)
    assert orders.open_orders(db, shop.id) == []  # other shops untouched

    for said in ("महेश का ऑर्डर आज आने वाला था लेकिन नहीं आया", "mahesh", "Mahesh Traders"):
        assert orders.find_order_by_vendor_name(db, demo_shop.id, said) == order
    for said in ("Suresh", "ओम साई", "", "म"):
        assert orders.find_order_by_vendor_name(db, demo_shop.id, said) is None

    hi = orders.followup_message(order, "hi")
    en = orders.followup_message(order, "en")
    assert (
        hi.startswith("नमस्ते Mahesh जी, Priya Medical Store से") and "ORS sachets, 200 sachet" in hi
    )
    assert " आज आना था" in hi and "was due today" in en
    link = orders.followup_link(order, "hi")
    assert link.startswith("https://wa.me/919000000101?text=") and unquote(link).endswith(hi)

    stock_before = product.stock_qty
    assert orders.mark_delivered(db, order) is True
    assert orders.mark_delivered(db, order) is False
    db.commit()
    db.refresh(product)
    assert product.stock_qty == stock_before + 200 and order.status == "delivered"
    assert orders.open_orders(db, demo_shop.id) == []
    moved = [e for e in events_of("stock.changed") if e["product_id"] == product.id][-1]
    assert (moved["delta"], moved["reason"], moved["source"]) == (200, "received", "voice")
    refresh = db.scalars(select(Job).where(Job.job_type == "forecast.refresh")).all()
    assert any(j.payload.get("product_ids") == [product.id] for j in refresh)
