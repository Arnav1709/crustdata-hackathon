import time
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app import storage
from app.matching import save_alias
from app.models import Forecast, Job, Product, ProductAlias, ProductBatch, Sale, Shop

U6_TRANSCRIPT = "आज पीसीएम बारह, ओआरएस आठ, और सेट्रीज़ीन पाँच बिका"


def texts(messages: list[dict]) -> list[str]:
    return [m["payload"]["text"] for m in messages if m["payload"]["direction"] == "out"]


def buttons(message: dict) -> list[tuple[str, str]]:
    return [(b["text"], b.get("action")) for row in message["payload"]["buttons"] for b in row]


@pytest.fixture
def pharmacy(db, shop, make_product, make_sales):
    """Paracetamol 45 (~10/day), ORS 60 (~6/day), Cetirizine 45 (~5/day), with aliases."""
    pcm = make_product(name="Paracetamol 500mg", stock_qty=45)
    ors = make_product(name="ORS sachets", category="ors_hydration", unit="sachet", stock_qty=60)
    cet = make_product(name="Cetirizine 10mg", category="antiallergy", stock_qty=45)
    for product, base in ((pcm, 10), (ors, 6), (cet, 5)):
        make_sales(product, days=14, base=base)
    for alias, product in (("PCM", pcm), ("पीसीएम", pcm), ("ओआरएस", ors), ("cetrizine", cet)):
        save_alias(db, shop.id, alias, product.id)
    db.commit()
    return {"pcm": pcm, "ors": ors, "cet": cet}


def stock_of(db, product) -> float:
    return db.get(Product, product.id).stock_qty


def voice_note(inbound, name="voice.oga"):
    return inbound("voice", file=storage.save_upload(b"OggS fake opus", name))


def item(name, qty, kind="sold"):
    return {"product_text": name, "quantity": qty, "unit": None, "kind": kind}


def test_u6_voice_note_updates_stock(chat, inbound, db, pharmacy, fake_llm):
    fake_llm.transcribe_results.append(U6_TRANSCRIPT)
    fake_llm.chat_results.append(
        {
            "intent": "update",
            "items": [
                item("Paracetamol 500mg", 12),
                item("ORS sachets", 8),
                item("Cetirizine 10mg", 5),
            ],
        }
    )
    messages = chat(voice_note(inbound))
    assert texts(messages) == [
        "सुन लिया ✓\n"
        "Paracetamol 500mg −12 (बचे 33)\n"
        "ORS sachets −8 (बचे 52)\n"
        "Cetirizine 10mg −5 (बचे 40)"
    ]
    assert [stock_of(db, p) for p in pharmacy.values()] == [33, 52, 40]
    today_sales = db.scalars(select(Sale).where(Sale.day == date.today(), Sale.source == "voice"))
    assert sorted(s.qty for s in today_sales) == [5, 8, 12]

    stt, llm_call = fake_llm.calls
    assert stt == ("transcribe", "voice.ogg", "hi", None)  # never product names in the prompt
    system, user = llm_call[1], llm_call[2]
    assert "Paracetamol 500mg | pcm, pisiem | ~10 strip/day" in system and user == U6_TRANSCRIPT
    assert messages[0]["payload"]["transcript"] == U6_TRANSCRIPT
    assert set(messages[1]["payload"]["timings"]) == {"stt", "llm", "db"}


def test_voice_unheard_asks_to_type(chat, inbound, pharmacy, fake_llm):
    reply = texts(chat(voice_note(inbound)))[0]
    assert "लिखकर" in reply
    assert [c[0] for c in fake_llm.calls] == ["transcribe"]


def test_voice_falls_back_to_rules_when_llm_fails(chat, inbound, db, pharmacy, fake_llm):
    fake_llm.transcribe_results.append("PCM 12 bika")
    chat(voice_note(inbound))
    assert stock_of(db, pharmacy["pcm"]) == 33


def test_implausible_quantity_asks_before_writing(chat, inbound, db, pharmacy, fake_llm):
    fake_llm.transcribe_results.append("से 35 और पीसीएम 12 बिका")
    fake_llm.chat_results.append(
        {"intent": "update", "items": [item("Cetirizine 10mg", 35), item("Paracetamol 500mg", 12)]}
    )
    messages = chat(voice_note(inbound))
    done, ask = messages[1], messages[2]
    assert done["payload"]["text"] == "सुन लिया ✓\nParacetamol 500mg −12 (बचे 33)"
    assert "Cetirizine 10mg −35" in ask["payload"]["text"]
    cet = pharmacy["cet"]
    assert buttons(ask) == [("✓ −35", f"updates.pick:{cet.id}"), ("छोड़ें", "updates.pick:skip")]
    assert stock_of(db, cet) == 45

    reply = texts(chat(inbound("text", text="5")))
    assert reply == ["सुन लिया ✓\nCetirizine 10mg −5 (बचे 40)"]
    assert db.get(Shop, cet.shop_id).chat_state == {}


def test_implausible_confirmed_with_button(chat, inbound, db, pharmacy, fake_llm):
    chat(inbound("text", text="Cetirizine 35 bika"))
    cet = pharmacy["cet"]
    assert stock_of(db, cet) == 45
    chat(inbound("callback", action=f"updates.pick:{cet.id}"))
    assert stock_of(db, cet) == 10
    assert not db.scalars(select(ProductAlias).where(ProductAlias.alias == "cetirizine")).all()


def test_text_received_needs_no_llm(chat, inbound, db, pharmacy, fake_llm):
    reply = texts(chat(inbound("text", text="20 strips ORS aaye")))
    assert reply == ["नोट कर लिया ✓\nORS sachets +20 (बचे 80)"]
    assert stock_of(db, pharmacy["ors"]) == 80
    assert fake_llm.calls == []


@pytest.mark.parametrize("text", ["PCM 12, ORS 8 bika", "पीसीएम 12 और ओआरएस 8 बिका"])
def test_hinglish_and_devanagari_text(chat, inbound, db, pharmacy, fake_llm, text):
    chat(inbound("text", text=text))
    assert (stock_of(db, pharmacy["pcm"]), stock_of(db, pharmacy["ors"])) == (33, 52)
    assert fake_llm.calls == []


def test_text_rules_fail_then_llm(chat, inbound, db, pharmacy, fake_llm):
    fake_llm.chat_results.append({"intent": "update", "items": [item("ORS sachets", 2)]})
    chat(inbound("text", text="aaj do ORS bike"))
    assert stock_of(db, pharmacy["ors"]) == 58
    assert [c[0] for c in fake_llm.calls] == ["chat_json"]


def test_text_other_falls_through_to_help(chat, inbound, pharmacy, fake_llm):
    fake_llm.chat_results.append({"intent": "other", "items": []})
    assert "StockSense" in texts(chat(inbound("text", text="namaste")))[0]


def test_unmatched_pick_saves_alias(chat, inbound, db, pharmacy, fake_llm):
    messages = chat(inbound("text", text="Crocin 3 bika"))
    ask = messages[1]
    assert "“crocin” (−3)" in ask["payload"]["text"]
    pcm = pharmacy["pcm"]
    options = buttons(ask)
    assert len(options) == 4 and options[-1] == ("छोड़ें", "updates.pick:skip")
    assert ("Paracetamol 500mg", f"updates.pick:{pcm.id}") in options

    reply = texts(chat(inbound("callback", action=f"updates.pick:{pcm.id}")))
    assert reply == ["नोट कर लिया ✓\nParacetamol 500mg −3 (बचे 42)"]
    assert (
        db.scalar(select(ProductAlias.product_id).where(ProductAlias.alias == "crocin")) == pcm.id
    )

    chat(inbound("text", text="Crocin 2 bika"))
    assert stock_of(db, pcm) == 40
    assert texts(chat(inbound("callback", action=f"updates.pick:{pcm.id}"))) == [
        "यह सवाल अब पुराना हो गया है।"
    ]


def test_unmatched_typed_name_and_skip(chat, inbound, db, pharmacy, fake_llm):
    chat(inbound("text", text="Crocin 3 bika, Zyx 4 bika"))
    chat(inbound("text", text="paracetamol"))
    assert stock_of(db, pharmacy["pcm"]) == 42
    assert texts(chat(inbound("text", text="skip"))) == ["छोड़ दिया।"]
    assert db.get(Shop, pharmacy["pcm"].shop_id).chat_state == {}


def test_new_message_while_asking_falls_through(chat, inbound, db, pharmacy, fake_llm):
    chat(inbound("text", text="Crocin 3 bika"))
    chat(inbound("text", text="ORS 5 bika"))
    assert stock_of(db, pharmacy["ors"]) == 55
    assert db.get(Shop, pharmacy["ors"].shop_id).chat_state == {}


def test_stock_question_from_db(chat, inbound, db, pharmacy, fake_llm):
    reply = texts(chat(inbound("text", text="ORS ka kitna stock hai?")))[0]
    assert reply == "ORS sachets: <b>60</b> sachet बचे हैं · लगभग 10 दिन"
    pcm = db.get(Product, pharmacy["pcm"].id)
    pcm.days_to_stockout = 3.2
    db.commit()
    assert "लगभग 3 दिन" in texts(chat(inbound("text", text="PCM kitna bacha")))[0]
    assert fake_llm.calls == []


def test_unknown_product_question_asks_which(chat, inbound, db, pharmacy, fake_llm):
    messages = chat(inbound("text", text="Crocin ka stock kitna hai"))
    assert "“crocin”" in messages[1]["payload"]["text"]
    reply = texts(chat(inbound("callback", action=f"updates.pick:{pharmacy['ors'].id}")))
    assert reply == ["ORS sachets: <b>60</b> sachet बचे हैं · लगभग 10 दिन"]
    assert db.scalar(select(ProductAlias.alias).where(ProductAlias.alias == "crocin"))


def test_runs_out_ranks_by_days(chat, inbound, db, shop, pharmacy, fake_llm):
    shop.language = "en"
    ors = db.get(Product, pharmacy["ors"].id)
    ors.days_to_stockout = 2
    db.commit()
    reply = texts(chat(inbound("text", text="kya khatam hone wala hai?")))[0]
    assert reply.splitlines() == [
        "<b>Running out first</b>",
        "1. ORS sachets · ≈ 2 days (60 left)",
        "2. Paracetamol 500mg · ≈ 4 days (45 left)",  # 45 / 10 per day
        "3. Cetirizine 10mg · ≈ 9 days (45 left)",
    ]


def test_expiring_batches(chat, inbound, db, shop, pharmacy, fake_llm):
    soon = date.today() + timedelta(days=12)
    db.add_all(
        [
            ProductBatch(shop_id=shop.id, product_id=pharmacy["cet"].id, qty=20, expiry=soon),
            ProductBatch(
                shop_id=shop.id,
                product_id=pharmacy["pcm"].id,
                qty=30,
                expiry=date.today() + timedelta(days=200),
            ),
        ]
    )
    db.commit()
    reply = texts(chat(inbound("text", text="kya expire hone wala hai")))[0]
    assert reply == f"<b>30 दिन में एक्सपायर</b>\n• Cetirizine 10mg · 20 · {soon.strftime('%d %b')}"


def test_today_sales(chat, inbound, pharmacy, fake_llm):
    assert texts(chat(inbound("text", text="aaj ki sale")))[0] == "आज अभी तक कोई बिक्री दर्ज नहीं हुई।"
    chat(inbound("text", text="PCM 12, ORS 8 bika"))
    reply = texts(chat(inbound("text", text="aaj ki sale")))[0]
    assert reply.splitlines() == [
        "<b>आज की बिक्री</b>: 20 आइटम · ₹300",
        "• Paracetamol 500mg 12",
        "• ORS sachets 8",
    ]


def test_only_a_forecast_job_after_reply(chat, inbound, db, pharmacy, fake_llm):
    chat(inbound("text", text="PCM 12, ORS 8 bika"))
    jobs = db.scalars(select(Job)).all()
    assert [(j.job_type, j.status) for j in jobs] == [("forecast.refresh", "pending")]
    assert jobs[0].payload == {
        "product_ids": sorted([pharmacy["pcm"].id, pharmacy["ors"].id]),
        "channel": "web",
    }
    assert db.scalars(select(Forecast)).all() == []


def test_handle_overhead_with_40_products(chat, inbound, make_product, pharmacy, fake_llm):
    for i in range(37):
        make_product(name=f"Product {i}")
    chat(inbound("text", text="ORS 1 bika"))
    started = time.perf_counter()
    for _ in range(5):
        chat(inbound("text", text="PCM 1, ORS 1 bika"))
        fake_llm.transcribe_results.append("x")
        fake_llm.chat_results.append({"intent": "update", "items": [item("ORS sachets", 1)]})
        chat(voice_note(inbound))
    assert (time.perf_counter() - started) / 10 * 1000 < 300


def test_product_named_twice_is_asked(chat, inbound, db, pharmacy, fake_llm):
    fake_llm.transcribe_results.append("वितामिन C 15 और 20 ए 6 बिके")
    fake_llm.chat_results.append(
        {"intent": "update", "items": [item("Paracetamol 500mg", 5), item("Paracetamol 500mg", 6)]}
    )
    messages = chat(voice_note(inbound))
    assert stock_of(db, pharmacy["pcm"]) == 40
    assert "−6" in messages[2]["payload"]["text"]
    chat(inbound("callback", action=f"updates.pick:{pharmacy['pcm'].id}"))
    assert stock_of(db, pharmacy["pcm"]) == 34
    assert (
        db.scalars(select(ProductAlias).where(ProductAlias.alias == "paracetamol 500")).all() == []
    )
