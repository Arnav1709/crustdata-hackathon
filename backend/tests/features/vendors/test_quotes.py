from datetime import timedelta
from urllib.parse import unquote

import pytest
from sqlalchemy import select

from app import storage
from app.db import utcnow
from app.features.vendors import orders, quotes, replies
from app.models import Product, QuoteRequest, Shop, Vendor


@pytest.fixture
def offered(chat, inbound, run_jobs, db, shop, paracetamol, crust):
    """Five sent quote requests for Paracetamol × 200 strips."""
    chat(inbound("callback", action=f"vendors.find:{paracetamol.id}"))
    run_jobs()
    return db.scalars(select(QuoteRequest).order_by(QuoteRequest.id)).all()


def out(reply: list[dict]) -> list[dict]:
    return [m["payload"] for m in reply if m["payload"]["direction"] == "out"]


def actions(payload: dict) -> list[str]:
    return [b.get("action") or b.get("url") for row in payload["buttons"] for b in row]


def vendor_of(db, q) -> Vendor:
    return db.get(Vendor, q.vendor_id)


@pytest.mark.parametrize(
    ("text", "price", "total", "days"),
    [
        ("PCM 500 ₹14.5/strip, kal tak delivery", 14.5, None, 1),
        ("Rate Rs. 13 per strip. 3 din me pahuncha denge", 13, None, 3),
        ("parso milega, 15 rupaye", 15, None, 2),
        ("Total ₹2,600 for all, delivery today", 13, 2600, 0),
        ("₹१४ प्रति स्ट्रिप, परसों डिलीवरी", 14, None, 2),
        ("2600/- ho jayega, kal", 13, 2600, 1),
    ],
)
def test_rule_parser(text, price, total, days):
    parsed = replies.parse_rules(text, quantity=200, unit_cost=11.0)
    assert (parsed["price_per_unit"], parsed["total"], parsed["delivery_days"]) == (
        price,
        total,
        days,
    )


def test_rules_fail_then_llm(fake_llm):
    assert replies.parse_rules("haan mil jayega, chaudah rupaye", quantity=10) is None
    fake_llm.chat_results.append({"price_per_unit": 14, "total": None, "delivery_days": 1})
    parsed = replies.parse(
        "haan mil jayega, chaudah rupaye",
        product_name="PCM",
        quantity=10,
        unit="strip",
        unit_cost=None,
    )
    assert parsed == {"price_per_unit": 14.0, "total": None, "delivery_days": 1, "method": "llm"}
    fake_llm.chat_results.append({"price_per_unit": -3, "total": 1e12, "delivery_days": 400})
    assert replies.parse("??", product_name="PCM", quantity=10, unit=None, unit_cost=None) is None


def test_text_reply_via_button_then_comparison(chat, inbound, db, offered, fake_llm, events_of):
    q = offered[1]
    name = vendor_of(db, q).name
    ask = chat(inbound("callback", action=f"quotes.reply:{q.product_id}"))
    assert "जवाब" in out(ask)[0]["text"]
    reply = chat(inbound("text", text=f"{name}: ₹14.5/strip, kal tak delivery"))
    db.refresh(q)
    assert (q.status, q.price_per_unit, q.total, q.delivery_days) == ("replied", 14.5, 2900, 1)
    comparison = out(reply)[-1]
    assert f"quotes.approve:{q.id}" in actions(comparison)
    assert fake_llm.calls == []  # rules were enough
    assert events_of("quote.updated")[-1] == {
        "quote_id": q.id,
        "product_id": q.product_id,
        "vendor_id": q.vendor_id,
        "status": "replied",
        "total": 2900,
    }


def test_screenshot_reply(chat, inbound, db, offered, fake_llm):
    q = offered[0]
    fake_llm.vision_results.append({"text": f"{vendor_of(db, q).name} - PCM ₹13.75/strip, parso"})
    chat(inbound("callback", action=f"quotes.reply:{q.product_id}"))
    stored = storage.save_upload(b"\x89PNG fake", "reply.png")
    chat(inbound("photo", file=stored))
    db.refresh(q)
    assert (q.status, q.price_per_unit, q.delivery_days) == ("replied", 13.75, 2)
    assert fake_llm.calls[0][0] == "vision_json"


def test_voice_reply(chat, inbound, db, offered, fake_llm):
    q = offered[2]
    first = vendor_of(db, q).contact_name.split()[0]
    fake_llm.transcribe_results.append(f"{first} bol raha hoon, ₹12 per strip, 2 din")
    chat(inbound("callback", action=f"quotes.reply:{q.product_id}"))
    reply = chat(inbound("voice", file=storage.save_upload(b"OggS", "note.ogg")))
    db.refresh(q)
    assert (q.price_per_unit, q.delivery_days) == (12, 2)
    assert reply[0]["payload"]["transcript"].startswith(first)


def test_forwarded_reply_matches_vendor_by_name(chat, inbound, db, offered):
    q = offered[3]
    chat(inbound("text", forwarded=True, text=f"{vendor_of(db, q).name}\nRate ₹15/strip, kal"))
    db.refresh(q)
    assert q.status == "replied"


def test_forwarded_non_quote_falls_through(chat, inbound, offered, fake_llm):
    reply = chat(inbound("text", forwarded=True, text="Happy Diwali!"))
    assert "StockSense" in out(reply)[0]["text"]  # help fallback, not a quote prompt


def test_ambiguous_reply_asks_which_vendor(chat, inbound, db, offered):
    reply = chat(inbound("text", forwarded=True, text="₹14/strip, kal"))
    picks = [a for a in actions(out(reply)[0]) if a.startswith("quotes.pick:")]
    assert len(picks) == 5
    q = offered[4]
    chat(inbound("callback", action=f"quotes.pick:{q.id}"))
    db.refresh(q)
    assert (q.status, q.price_per_unit) == ("replied", 14)
    db.refresh(db.get(Shop, q.shop_id))
    assert db.get(Shop, q.shop_id).chat_state == {}


def test_comparison_sorted_by_total_with_late_warning(db, shop, offered, paracetamol):
    paracetamol.days_to_stockout = 1.5
    shop.language = "en"
    for q, (price, days) in zip(offered[:3], [(14, 1), (12, 3), (13, 2)], strict=True):
        quotes.record_reply(
            db, q, "x", {"price_per_unit": price, "delivery_days": days}, paracetamol
        )
    db.commit()
    rows, waiting, left = quotes.comparison(db, paracetamol)
    assert [r.quote.price_per_unit for r in rows] == [12, 13, 14]
    assert [r.late for r in rows] == [True, True, False]
    assert len(waiting) == 2 and left == 1.5
    text = quotes.comparison_reply(db, shop, paracetamol).text
    assert text.count("⚠️") == 2 and "Waiting for" in text


def test_approve_confirm_pay_flow(chat, inbound, db, shop, offered, paracetamol, events_of):
    q, other = offered[0], offered[1]
    for each in (q, other):
        quotes.record_reply(
            db, each, "x", {"price_per_unit": 14.5, "delivery_days": 2}, paracetamol
        )
    db.commit()

    approve = out(chat(inbound("callback", action=f"quotes.approve:{q.id}")))[0]
    db.refresh(q)
    assert q.status == "approved" and q.ordered_at is None  # nothing ordered before confirm
    assert actions(approve) == [f"quotes.confirm:{q.id}", f"quotes.cancel:{q.id}"]

    confirm = out(chat(inbound("callback", action=f"quotes.confirm:{q.id}")))[0]
    again = out(chat(inbound("callback", action=f"quotes.confirm:{q.id}")))[0]
    db.expire_all()
    q, other, vendor, product = (
        db.get(QuoteRequest, q.id),
        db.get(QuoteRequest, other.id),
        vendor_of(db, q),
        db.get(Product, paracetamol.id),
    )
    assert q.status == "ordered" and other.status == "cancelled"
    ordered = [
        e for e in events_of("quote.updated") if e["quote_id"] == q.id and e["status"] == "ordered"
    ]
    assert len(ordered) == 1  # double tap acts once
    assert vendor.is_supplier and vendor.lead_time_days == 2 and product.lead_time_days == 2
    order_link = actions(confirm)[0]
    assert order_link.startswith("https://wa.me/") and "2900.00" in unquote(order_link).replace(
        ",", ""
    )
    assert actions(again) == actions(confirm)

    ask_vpa = out(chat(inbound("callback", action=f"quotes.pay:{q.id}")))[0]
    assert "UPI" in ask_vpa["text"]
    bad = out(chat(inbound("text", text="not a vpa")))[0]
    assert "UPI" in bad["text"]
    pay = out(chat(inbound("text", text="shreeganesh@okhdfcbank")))[0]
    page = actions(pay)[0]  # Telegram rejects upi:// buttons; the pay page opens UPI
    db.refresh(q)
    assert page == orders.public_url(f"/pay/{q.meta['pay_token']}")
    assert orders.pay_view(db, q)["upi_link"] == (
        "upi://pay?pa=shreeganesh@okhdfcbank&pn="
        + quotes.urlquote(vendor.name, safe="@.-_")
        + f"&am=2900.00&cu=INR&tn=SS-{q.id}"
    )
    assert actions(pay)[1] == f"quotes.paid:{q.id}"
    chat(inbound("callback", action=f"quotes.paid:{q.id}"))
    twice = out(chat(inbound("callback", action=f"quotes.paid:{q.id}")))[0]
    db.refresh(q)
    assert q.status == "paid" and q.paid_at is not None and "✓" in twice["text"]


def test_illegal_transitions_rejected(chat, inbound, db, offered):
    q = offered[0]
    reply = out(chat(inbound("callback", action=f"quotes.confirm:{q.id}")))[0]
    assert "sent" in reply["text"]
    db.refresh(q)
    assert q.status == "sent"
    with pytest.raises(quotes.IllegalTransition):
        quotes.transition(db, q, "paid")


def test_expired_requests(chat, inbound, db, offered, paracetamol):
    q = offered[0]
    q.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert quotes.effective_status(q) == "expired"
    assert q not in quotes.open_quotes(db, q.shop_id, product_id=paracetamol.id)
    with pytest.raises(quotes.IllegalTransition):
        quotes.record_reply(db, q, "₹10", {"price_per_unit": 10}, paracetamol)
    assert q.status == "expired"


def test_vpa_and_link_formats():
    assert quotes.valid_vpa(" shop.name-1@okicici ") == "shop.name-1@okicici"
    for bad in ("noat", "a@b", "x@bank1", "@okicici", "two@@bank", "a b@bank"):
        assert quotes.valid_vpa(bad) is None
    assert quotes.upi_link("a.b@ybl", "Sai & Sons", 1234.5, "Order 7") == (
        "upi://pay?pa=a.b@ybl&pn=Sai%20%26%20Sons&am=1234.50&cu=INR&tn=Order%207"
    )
    assert quotes.wa_link("+91 90000-00101", "नमस्ते & hi") == (
        "https://wa.me/919000000101?text=%E0%A4%A8%E0%A4%AE%E0%A4%B8%E0%A5%8D%E0%A4%A4%E0%A5%87%20%26%20hi"
    )
    assert quotes.wa_link("12345", "x") is None


def test_foreign_quote_is_not_found(chat, inbound, db, offered, client):
    other = Shop(name="Other", phone="+919800000002")
    db.add(other)
    db.commit()
    q = offered[0]
    reply = chat(inbound("callback", action=f"quotes.approve:{q.id}", shop_id=other.id))
    assert out(reply)[0]["text"] == "यह आइटम उपलब्ध नहीं है।"
    headers = {"X-Shop-Id": str(other.id)}
    assert (
        client.post(
            f"/api/quotes/{q.id}/action", json={"action": "approve"}, headers=headers
        ).status_code
        == 404
    )
    assert client.get(f"/api/quotes/{q.id}/upi.png", headers=headers).status_code == 404


def test_quotes_api(client, db, shop, offered, paracetamol, crust):
    h = {"X-Shop-Id": str(shop.id)}
    rows = client.get("/api/quotes", params={"status": "sent"}, headers=h).json()
    assert len(rows) == 5
    row = rows[0]
    assert set(row) >= {
        "id",
        "product",
        "vendor",
        "quantity",
        "status",
        "price_per_unit",
        "delivery_days",
        "total",
        "wa_link",
        "upi_link",
        "created_at",
    }
    assert row["wa_link"].startswith("https://wa.me/") and row["upi_link"] is None

    qid = offered[0].id
    assert (
        client.post(f"/api/quotes/{qid}/reply", json={"text": "hello"}, headers=h).status_code
        == 422
    )
    replied = client.post(
        f"/api/quotes/{qid}/reply", json={"text": "₹13/strip, kal"}, headers=h
    ).json()
    assert (replied["status"], replied["total"], replied["delivery_days"]) == ("replied", 2600, 1)
    assert (
        client.post(f"/api/quotes/{qid}/action", json={"action": "confirm"}, headers=h).status_code
        == 409
    )
    assert (
        client.post(f"/api/quotes/{qid}/action", json={"action": "approve"}, headers=h).json()[
            "status"
        ]
        == "approved"
    )
    assert (
        client.post(f"/api/quotes/{qid}/action", json={"action": "confirm"}, headers=h).json()[
            "status"
        ]
        == "ordered"
    )
    assert client.get(f"/api/quotes/{qid}/upi.png", headers=h).status_code == 404  # no VPA yet

    vid = offered[0].vendor_id
    assert (
        client.patch(f"/api/vendors/{vid}", json={"upi_vpa": "bad"}, headers=h).status_code == 422
    )
    assert (
        client.patch(f"/api/vendors/{vid}", json={"upi_vpa": "sg@okaxis"}, headers=h).json()[
            "upi_vpa"
        ]
        == "sg@okaxis"
    )
    paid_row = client.get("/api/quotes", params={"status": "ordered"}, headers=h).json()[0]
    assert (
        paid_row["upi_link"].startswith("upi://pay?pa=sg@okaxis&")
        and "&am=2600.00&cu=INR&" in paid_row["upi_link"]
    )
    png = client.get(f"/api/quotes/{qid}/upi.png", headers=h)
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG")
    assert (
        client.post(f"/api/quotes/{qid}/action", json={"action": "paid"}, headers=h).json()[
            "status"
        ]
        == "paid"
    )

    vendors = client.get("/api/vendors", headers=h).json()
    assert vendors[0]["is_supplier"] and vendors[0]["within_km"] == 30
    queued = client.post(
        "/api/vendors/search", json={"product_id": paracetamol.id}, headers=h
    ).json()
    assert queued["status"] == "queued"
    assert (
        client.post("/api/vendors/search", json={"product_id": 999}, headers=h).status_code == 404
    )


def test_stated_total_mismatch_pays_price_times_qty(chat, inbound, db, offered, paracetamol):
    q = offered[0]
    quotes.record_reply(db, q, "x", {"price_per_unit": 14, "total": 3000}, paracetamol)
    db.commit()
    assert (q.total, quotes.stated_total(q)) == (2800, 3000)
    approve = out(chat(inbound("callback", action=f"quotes.approve:{q.id}")))[0]
    assert "⚠️" in approve["text"] and "₹3,000.00" in approve["text"]
    other = offered[1]
    quotes.record_reply(db, other, "x", {"price_per_unit": 14, "total": 2800}, paracetamol)
    assert quotes.stated_total(other) is None
