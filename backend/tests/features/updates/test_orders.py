import sys
import time
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from sqlalchemy import select

import app.features.vendors as vendors_pkg
from app import stock
from app.models import Job, Product, QuoteRequest, Shop, Vendor
from tests.features.updates.test_updates import (
    action_of,
    buttons,
    item,
    stock_of,
    tap,
    texts,
    voice_note,
)

OPEN = ("ordered", "paid")
MESSAGES = {
    "hi": "नमस्ते, आपका ऑर्डर आज आना था। कृपया बताएं कब तक पहुंचेगा?",
    "en": "Hello, your order was due today. Please share the expected delivery time.",
}


@pytest.fixture
def fake_orders(monkeypatch):
    """Stand-in for W2's app.features.vendors.orders with the agreed interface."""
    calls = []

    def open_orders(db, shop_id):
        return list(
            db.scalars(
                select(QuoteRequest)
                .where(QuoteRequest.shop_id == shop_id, QuoteRequest.status.in_(OPEN))
                .order_by(QuoteRequest.id)
            )
        )

    def followup_message(order, lang):
        calls.append(("followup_message", order.id, lang))
        return MESSAGES[lang]

    def mark_delivered(db, order):
        calls.append(("mark_delivered", order.id))
        product = db.get(Product, order.product_id)
        stock.change_stock(db, product, order.quantity, reason="received", source="text")
        order.status = "delivered"

    fake = SimpleNamespace(
        open_orders=open_orders,
        find_order_by_vendor_name=None,
        followup_message=followup_message,
        mark_delivered=mark_delivered,
        calls=calls,
    )
    monkeypatch.setitem(sys.modules, "app.features.vendors.orders", fake)
    monkeypatch.setattr(vendors_pkg, "orders", fake, raising=False)
    return fake


@pytest.fixture
def shelf(db, make_product):
    return {
        "pcm": make_product(name="Paracetamol 500mg", stock_qty=45),
        "ors": make_product(name="ORS sachets", unit="sachet", stock_qty=60),
    }


@pytest.fixture
def make_order(db, shop):
    def make(vendor_name, contact, product, qty, phone="+91 98123 45678", status="ordered"):
        vendor = db.scalar(select(Vendor).where(Vendor.name == vendor_name))
        if vendor is None:
            vendor = Vendor(
                shop_id=shop.id, name=vendor_name, contact_name=contact, phone=phone, source="demo"
            )
            db.add(vendor)
            db.flush()
        order = QuoteRequest(
            shop_id=shop.id, product_id=product.id, vendor_id=vendor.id, quantity=qty, status=status
        )
        db.add(order)
        db.commit()
        return order

    return make


@pytest.fixture
def mahesh(make_order, shelf, fake_orders):
    return make_order("Mahesh Traders", "Mahesh Gupta", shelf["pcm"], 100)


def wa(lang: str) -> str:
    return f"https://wa.me/919812345678?text={quote(MESSAGES[lang], safe='')}"


def url_buttons(message: dict) -> list[tuple[str, str]]:
    return [(b["text"], b.get("url")) for row in message["payload"]["buttons"] for b in row]


@pytest.mark.parametrize(
    "text",
    [
        "महेश का ऑर्डर आज आने वाला था लेकिन नहीं आया, उसे मैसेज कर दो",
        "Mahesh ko yaad dilao",
        "Remind Mahesh about the order",
        "Gupta ji se pucho order kab aayega",
        "order abhi tak nahi aaya",
    ],
)
def test_followup_drafts_whatsapp_link(chat, inbound, db, mahesh, fake_orders, fake_llm, text):
    reply = chat(inbound("text", text=text))[1]
    assert reply["payload"]["text"].startswith("<b>Mahesh Gupta</b> के लिए मैसेज तैयार है।")
    assert MESSAGES["hi"] in reply["payload"]["text"]
    assert url_buttons(reply) == [("WhatsApp पर भेजें", wa("hi"))]
    assert fake_orders.calls == [("followup_message", mahesh.id, "hi")]
    assert fake_llm.calls == []
    assert db.get(QuoteRequest, mahesh.id).status == "ordered"


def test_followup_in_english(chat, inbound, db, shop, mahesh, fake_orders, fake_llm):
    shop.language = "en"
    db.commit()
    reply = chat(inbound("text", text="Mahesh's order has not come yet, message him"))[1]
    assert reply["payload"]["text"].startswith("Message for <b>Mahesh Gupta</b> is ready.")
    assert url_buttons(reply) == [("Send on WhatsApp", wa("en"))]


def test_followup_without_phone_shows_message(chat, inbound, make_order, shelf, fake_orders):
    make_order("Suresh Medical Agency", None, shelf["ors"], 50, phone=None)
    reply = chat(inbound("text", text="suresh ko yaad dilao"))[1]
    assert "<b>Suresh Medical Agency</b>" in reply["payload"]["text"]
    assert "फ़ोन नंबर सेव नहीं है" in reply["payload"]["text"]
    assert reply["payload"]["buttons"] == []


def test_vendor_match_is_fuzzy(chat, inbound, make_order, shelf, fake_orders):
    make_order("Mahesh Traders", "Mahesh Gupta", shelf["pcm"], 100)
    make_order("Ramesh Pharma", "Ramesh Shah", shelf["ors"], 50, phone="+919800001111")
    # महिश: how Groq Whisper heard महेश in a live voice note
    for text in ("महिश को रिमाइंड करो", "Maheshji ko message karo", "गुप्ता जी को याद दिलाओ"):
        assert url_buttons(chat(inbound("text", text=text))[1])[0][1] == wa("hi")
    ramesh = chat(inbound("text", text="रमेश को मैसेज करो"))[1]
    assert url_buttons(ramesh)[0][1].startswith("https://wa.me/919800001111?text=")


def test_several_vendors_ask_which(chat, inbound, db, make_order, shelf, fake_orders, fake_llm):
    mahesh = make_order("Mahesh Traders", "Mahesh Gupta", shelf["pcm"], 100)
    ramesh = make_order("Ramesh Pharma", "Ramesh Shah", shelf["ors"], 50, phone="+919800001111")
    ask = chat(inbound("text", text="order abhi tak nahi aaya"))[1]
    assert ask["payload"]["text"] == "किस विक्रेता का ऑर्डर?"
    qid = ask["payload"]["buttons"][0][0]["action"].split(":")[1]
    assert buttons(ask) == [
        ("Mahesh Gupta · Paracetamol 500mg × 100", f"updates.order:{qid}:{mahesh.vendor_id}"),
        ("Ramesh Shah · ORS sachets × 50", f"updates.order:{qid}:{ramesh.vendor_id}"),
    ]
    reply = tap(chat, inbound, ask, "Ramesh Shah · ORS sachets × 50")[1]
    assert url_buttons(reply)[0][1].startswith("https://wa.me/919800001111?text=")
    assert texts(tap(chat, inbound, ask, "Mahesh Gupta · Paracetamol 500mg × 100")) == [
        "यह सवाल अब पुराना हो गया है।"
    ]
    assert db.get(Shop, mahesh.shop_id).chat_state == {}


def test_no_matching_order(chat, inbound, make_order, shelf, fake_orders):
    assert texts(chat(inbound("text", text="Mahesh ko yaad dilao"))) == [
        "“mahesh” का कोई खुला ऑर्डर नहीं है।"
    ]
    assert texts(chat(inbound("text", text="order abhi tak nahi aaya"))) == [
        "अभी कोई खुला ऑर्डर नहीं है।"
    ]
    make_order("Mahesh Traders", "Mahesh Gupta", shelf["pcm"], 100, status="delivered")
    make_order("Ramesh Pharma", "Ramesh Shah", shelf["ors"], 50)
    assert texts(chat(inbound("text", text="सुरेश का माल आ गया"))) == [
        "“suresh” का कोई खुला ऑर्डर नहीं है।"
    ]
    assert fake_orders.calls == []


@pytest.mark.parametrize(
    "text", ["महेश का माल आ गया", "Mahesh ka order aa gaya", "Got the delivery from Mahesh"]
)
def test_order_received_confirms_before_writing(
    chat, inbound, db, mahesh, shelf, fake_orders, fake_llm, text
):
    ask = chat(inbound("text", text=text))[1]
    assert ask["payload"]["text"] == (
        "<b>Mahesh Gupta</b> का यह ऑर्डर आ गया?\n"
        "• Paracetamol 500mg × 100\n"
        "“हाँ” दबाने पर स्टॉक जुड़ जाएगा।"
    )
    assert [label for label, _ in buttons(ask)] == ["हाँ, आ गया", "नहीं"]
    assert stock_of(db, shelf["pcm"]) == 45 and fake_orders.calls == []

    reply = texts(tap(chat, inbound, ask, "हाँ, आ गया"))
    assert reply == ["ऑर्डर मिल गया ✓ स्टॉक जोड़ दिया:\nParacetamol 500mg +100 (अब 145)"]
    assert stock_of(db, shelf["pcm"]) == 145
    assert db.get(QuoteRequest, mahesh.id).status == "delivered"
    assert fake_orders.calls == [("mark_delivered", mahesh.id)]
    assert fake_llm.calls == []
    job = db.scalar(select(Job))
    assert (job.job_type, job.payload["product_ids"]) == ("forecast.refresh", [shelf["pcm"].id])

    assert texts(tap(chat, inbound, ask, "हाँ, आ गया")) == ["यह सवाल अब पुराना हो गया है।"]
    assert stock_of(db, shelf["pcm"]) == 145


def test_order_received_no_and_typed_reply_write_nothing(
    chat, inbound, db, mahesh, shelf, fake_orders, fake_llm
):
    ask = chat(inbound("text", text="Mahesh ka maal aa gaya"))[1]
    assert texts(tap(chat, inbound, ask, "नहीं")) == ["ठीक है, कुछ नहीं बदला।"]
    ask = chat(inbound("text", text="Mahesh ka maal aa gaya"))[1]
    chat(inbound("text", text="haan"))
    assert texts(tap(chat, inbound, ask, "हाँ, आ गया")) == ["यह सवाल अब पुराना हो गया है।"]
    assert stock_of(db, shelf["pcm"]) == 45
    assert db.get(QuoteRequest, mahesh.id).status == "ordered"
    assert fake_orders.calls == []


def test_received_for_one_vendor_covers_all_its_items(
    chat, inbound, db, make_order, shelf, fake_orders
):
    make_order("Mahesh Traders", "Mahesh Gupta", shelf["pcm"], 100)
    make_order("Mahesh Traders", "Mahesh Gupta", shelf["ors"], 40)
    ask = chat(inbound("text", text="महेश का माल आ गया"))[1]
    assert "• Paracetamol 500mg × 100\n• ORS sachets × 40" in ask["payload"]["text"]
    reply = texts(tap(chat, inbound, ask, "हाँ, आ गया"))[0]
    assert reply.splitlines()[1:] == ["Paracetamol 500mg +100 (अब 145)", "ORS sachets +40 (अब 100)"]


def test_received_after_pick(chat, inbound, db, make_order, shelf, fake_orders):
    make_order("Mahesh Traders", "Mahesh Gupta", shelf["pcm"], 100)
    make_order("Ramesh Pharma", "Ramesh Shah", shelf["ors"], 50, phone="+919800001111")
    ask = chat(inbound("text", text="maal aa gaya"))[1]
    confirm = tap(chat, inbound, ask, "Ramesh Shah · ORS sachets × 50")[1]
    assert "<b>Ramesh Shah</b> का यह ऑर्डर आ गया?" in confirm["payload"]["text"]
    tap(chat, inbound, confirm, "हाँ, आ गया")
    assert (stock_of(db, shelf["pcm"]), stock_of(db, shelf["ors"])) == (45, 110)


def test_voice_followup_needs_no_llm(chat, inbound, db, mahesh, fake_orders, fake_llm):
    fake_llm.transcribe_results.append("महेश का ऑर्डर आज आने वाला था लेकिन नहीं आया, उसे मैसेज कर दो")
    messages = chat(voice_note(inbound))
    assert url_buttons(messages[1]) == [("WhatsApp पर भेजें", wa("hi"))]
    assert [c[0] for c in fake_llm.calls] == ["transcribe"]


def test_voice_order_intent_from_the_llm(chat, inbound, db, mahesh, fake_orders, fake_llm):
    fake_llm.transcribe_results.append("महेश भाई से बोलो जल्दी भेजें")
    fake_llm.chat_results.append({"intent": "vendor_followup", "vendor_name": "महेश"})
    reply = chat(voice_note(inbound))[1]
    assert url_buttons(reply) == [("WhatsApp पर भेजें", wa("hi"))]
    assert [c[0] for c in fake_llm.calls] == ["transcribe", "chat_json"]
    assert '"vendor_name"' in fake_llm.calls[1][1]


def test_stock_updates_unchanged_with_open_orders(
    chat, inbound, db, mahesh, shelf, fake_orders, fake_llm
):
    assert texts(chat(inbound("text", text="Paracetamol 12 bika, ORS 20 aaya"))) == [
        "नोट कर लिया ✓\nParacetamol 500mg −12 (बचे 33)\nORS sachets +20 (बचे 80)"
    ]
    fake_llm.transcribe_results.append("पैरासिटामोल 5 बिका")
    fake_llm.chat_results.append({"intent": "update", "items": [item("Paracetamol 500mg", 5)]})
    chat(voice_note(inbound))
    assert stock_of(db, shelf["pcm"]) == 28
    assert fake_orders.calls == [] and db.get(QuoteRequest, mahesh.id).status == "ordered"


def test_rule_order_commands_are_fast(chat, inbound, make_product, mahesh, fake_orders):
    for i in range(40):
        make_product(name=f"Product {i}")
    chat(inbound("text", text="Mahesh ko yaad dilao"))
    started = time.perf_counter()
    for _ in range(5):
        chat(inbound("text", text="Mahesh ko yaad dilao"))
        ask = chat(inbound("text", text="Mahesh ka maal aa gaya"))[1]
    assert (time.perf_counter() - started) / 10 * 1000 < 300
    assert action_of(ask, "नहीं").startswith("updates.order:")
