import time

import pytest

from app import stock
from app.agent import outbox
from app.agent.registry import action, expect, handler
from app.agent.types import Button, Ctx, Reply
from app.models import Job, Product, Shop


def texts(messages: list[dict]) -> list[str]:
    return [m["payload"]["text"] for m in messages if m["payload"]["direction"] == "out"]


@pytest.fixture
def english_shop(db, shop):
    shop.language = "en"
    db.commit()
    return shop


def test_returns_inbound_then_replies(chat, inbound, english_shop):
    messages = chat(inbound("text", text="hello"))
    assert [m["payload"]["direction"] for m in messages] == ["in", "out"]
    assert messages[0]["payload"]["text"] == "hello"
    assert "StockSense" in messages[1]["payload"]["text"]
    assert messages[1]["payload"]["latency_ms"] >= 0


def test_action_beats_expect_and_handlers(chat, inbound, db, english_shop):
    @action("t.go")
    def go(ctx: Ctx, args):
        return [Reply(f"go {args}")]

    @expect("t.wait")
    def wait(ctx: Ctx, data):
        return [Reply("expect")]

    english_shop.chat_state = {"expect": "t.wait", "data": {}}
    db.commit()
    assert texts(chat(inbound("callback", action="t.go:4:x"))) == ["go ['4', 'x']"]
    assert texts(chat(inbound("text", text="anything"))) == ["expect"]


def test_unknown_action_replies_expired(chat, inbound, english_shop):
    assert texts(chat(inbound("callback", action="nope.never:1"))) == ["That button has expired."]


def test_command_skips_expect(chat, inbound, db, english_shop):
    @expect("t.wait2")
    def wait(ctx: Ctx, data):
        return [Reply("expect")]

    english_shop.chat_state = {"expect": "t.wait2"}
    db.commit()
    assert "StockSense" in texts(chat(inbound("command", text="/help")))[0]
    db.refresh(english_shop)
    assert english_shop.chat_state == {"expect": "t.wait2"}


def test_cancel_clears_expect(chat, inbound, db, english_shop):
    english_shop.chat_state = {"expect": "t.whatever"}
    db.commit()
    assert texts(chat(inbound("command", text="/cancel"))) == ["Cancelled."]
    db.refresh(english_shop)
    assert english_shop.chat_state == {}


def test_expect_none_clears_and_falls_through_to_priority(chat, inbound, db, english_shop):
    seen = []

    @expect("t.maybe")
    def maybe(ctx: Ctx, data):
        seen.append(data)
        return None

    @handler(name="t.late", kinds={"text"}, priority=60)
    def late(ctx: Ctx):
        return [Reply("late")]

    @handler(name="t.early", kinds={"text"}, priority=5)
    def early(ctx: Ctx):
        return None

    english_shop.chat_state = {"expect": "t.maybe", "data": {"x": 1}}
    db.commit()
    assert texts(chat(inbound("text", text="hi"))) == ["late"]
    assert seen == [{"x": 1}]
    db.refresh(english_shop)
    assert english_shop.chat_state == {}


def test_handler_kinds_filter(chat, inbound, english_shop):
    @handler(name="t.voice_only", kinds={"voice"}, priority=1)
    def voice_only(ctx: Ctx):
        return [Reply("voice")]

    assert texts(chat(inbound("text", text="hi"))) != ["voice"]


def test_exception_rolls_back_and_apologises(chat, inbound, db, english_shop, make_product):
    product = make_product(stock_qty=10)

    @handler(name="t.boom", kinds={"text"}, priority=1)
    def boom(ctx: Ctx):
        stock.change_stock(
            ctx.db, ctx.db.get(Product, product.id), -5, reason="sale", source="text"
        )
        raise RuntimeError("bad")

    messages = chat(inbound("text", text="sold 5"))
    assert texts(messages) == ["Sorry, something went wrong. Please try again."]
    assert db.get(Product, product.id).stock_qty == 10


def test_owned_foreign_row_is_not_found(chat, inbound, db, english_shop):
    other = Shop(name="Other")
    db.add(other)
    db.flush()
    foreign = stock.create_product(db, other.id, "Secret")
    db.commit()

    @action("t.peek")
    def peek(ctx: Ctx, args):
        return [Reply(ctx.owned(Product, args[0]).name)]

    assert texts(chat(inbound("callback", action=f"t.peek:{foreign.id}"))) == [
        "That item isn't available."
    ]
    assert texts(chat(inbound("callback", action="t.peek:abc"))) == ["That item isn't available."]


def test_duplicate_registration_raises():
    @handler(name="t.dup", kinds={"text"}, priority=1)
    def one(ctx):
        return None

    with pytest.raises(ValueError):
        handler(name="t.dup", kinds={"text"}, priority=2)(one)
    action("t.dupa")(one)
    with pytest.raises(ValueError):
        action("t.dupa")(one)
    expect("t.dupe")(one)
    with pytest.raises(ValueError):
        expect("t.dupe")(one)


def test_hindi_shop_gets_hindi(chat, inbound, shop):
    assert "संभालता" in texts(chat(inbound("text", text="hello")))[0]


def test_telegram_chat_creates_shop_once(chat, inbound, db):
    chat(inbound("text", channel="telegram", chat_id="555", text="hi"))
    chat(inbound("text", channel="telegram", chat_id="555", text="again"))
    shops = db.query(Shop).filter_by(telegram_chat_id="555").all()
    assert len(shops) == 1  # onboarding (priority 0) moves the step on from "phone"


def test_voice_inbound_logged_with_transcript(chat, inbound, english_shop):
    @handler(name="t.stt", kinds={"voice"}, priority=1)
    def stt(ctx: Ctx):
        ctx.inbound.text = "PCM 12 bika"
        ctx.timings["stt"] = 312.4
        return [Reply("ok")]

    messages = chat(inbound("voice"))
    assert messages[0]["payload"]["transcript"] == "PCM 12 bika"
    assert messages[1]["payload"]["timings"] == {"stt": 312}


def test_ctx_enqueue_adds_channel(chat, inbound, db, english_shop):
    @handler(name="t.enq", kinds={"text"}, priority=1)
    def enq(ctx: Ctx):
        ctx.enqueue("t.work", key="k1", payload={"product_ids": [1]})
        return [Reply("queued")]

    chat(inbound("text", text="go"))
    job = db.query(Job).one()
    assert (job.job_type, job.key, job.payload) == (
        "t.work",
        "k1",
        {"product_ids": [1], "channel": "web"},
    )


def test_outbox_channel_choice(db, shop, events_of):
    outbox.deliver(db, shop, [Reply("a", [[Button("Go", action="x.y:1"), Button("Pay", url="u")]])])
    shop.telegram_chat_id = "99"
    outbox.deliver(db, shop, [Reply("b")])
    outbox.deliver(db, shop, [Reply("c")], channel="web")
    db.commit()
    sent = events_of("chat.message")
    assert [(m["text"], m["channel"]) for m in sent] == [
        ("a", "web"),
        ("b", "telegram"),
        ("c", "web"),
    ]
    assert sent[0]["buttons"] == [[{"text": "Go", "action": "x.y:1"}, {"text": "Pay", "url": "u"}]]


def test_help_path_overhead_with_40_products(chat, inbound, make_product, english_shop):
    for i in range(40):
        make_product(name=f"Product {i}")
    chat(inbound("text", text="warm up"))
    started = time.perf_counter()
    for _ in range(10):
        chat(inbound("text", text="hello"))
    assert (time.perf_counter() - started) / 10 * 1000 < 50
