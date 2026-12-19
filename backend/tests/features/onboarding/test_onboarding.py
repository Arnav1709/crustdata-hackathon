import httpx
import pytest

from app.config import settings
from app.features.onboarding import geo, handlers
from app.features.onboarding.handlers import parse_phone
from app.models import Event, Shop


@pytest.fixture
def geocoder(respx_mock):
    def found(name, lat, lng):
        return httpx.Response(
            200, json={"results": [{"name": name, "latitude": lat, "longitude": lng}]}
        )

    route = respx_mock.get(geo.GEOCODE_URL)
    route.found = found
    return route


def reply(messages):
    return messages[-1]["payload"]


def tg(inbound, kind, chat_id="777", **kw):
    return inbound(kind, channel="telegram", chat_id=chat_id, **kw)


def test_web_onboarding_to_stock(chat, inbound, db, geocoder, events_of):
    new = Shop(onboarding_step="name")  # as POST /api/shops creates it
    db.add(new)
    db.commit()

    def web(kind, **kw):
        return chat(inbound(kind, shop_id=new.id, **kw))

    first = reply(web("command", text="/start"))
    assert "मोबाइल नंबर" in first["text"] and first["buttons"][0][0]["request"] == "contact"
    assert "नाम" in reply(web("text", text="98765 43210"))["text"]
    kinds = reply(web("text", text="Sharma Kirana"))["buttons"]
    assert [row[0]["action"] for row in kinds] == [
        "onb.type:pharmacy",
        "onb.type:kirana",
        "onb.type:general",
    ]
    assert (
        reply(web("callback", action="onb.type:kirana"))["buttons"][0][0]["request"] == "location"
    )
    geocoder.mock(return_value=geocoder.found("Nagpur", 21.146, 79.085))
    lang = reply(web("text", text="nagpur"))
    assert [b["action"] for b in lang["buttons"][0]] == ["onb.lang:hi", "onb.lang:en"]
    done = reply(web("callback", action="onb.lang:en"))
    assert done["text"].startswith("All set, <b>Sharma Kirana</b>!")
    db.refresh(new)
    assert (new.phone, new.name, new.shop_type, new.city, new.lat, new.language) == (
        "+919876543210",
        "Sharma Kirana",
        "kirana",
        "Nagpur",
        21.146,
        "en",
    )
    assert new.onboarding_step == "stock" and new.chat_state == {}
    fields = {f for p in events_of("shop.updated") for f in p["fields"]}
    assert {"phone", "name", "shop_type", "city", "language", "onboarding_step"} <= fields


def test_telegram_onboarding_with_location_share(chat, inbound, db):
    start = reply(chat(tg(inbound, "command", text="/start")))
    assert "नमस्ते" in start["text"] and start["channel"] == "telegram"
    assert reply(chat(tg(inbound, "text", text="hello")))["buttons"][0][0]["request"] == "contact"
    chat(tg(inbound, "contact", phone="919812345678"))
    chat(tg(inbound, "text", text="Gupta Medical"))
    where = reply(chat(tg(inbound, "text", text="medical store")))
    assert where["buttons"][0][0]["request"] == "location"
    city_q = reply(chat(tg(inbound, "location", lat=21.15, lng=79.09)))
    assert "शहर" in city_q["text"]
    chat(tg(inbound, "text", text="Nagpur"))  # no geocoding: coordinates came from Telegram
    done = reply(chat(tg(inbound, "text", text="हिंदी")))
    assert "स्टॉक लिस्ट" in done["text"]
    shop = db.query(Shop).filter_by(telegram_chat_id="777").one()
    assert (
        shop.phone,
        shop.shop_type,
        shop.city,
        shop.lat,
        shop.language,
        shop.onboarding_step,
    ) == (
        "+919812345678",
        "pharmacy",
        "Nagpur",
        21.15,
        "hi",
        "stock",
    )


def test_unknown_city_asks_again(chat, inbound, db, geocoder):
    chat(tg(inbound, "command", text="/start"))
    chat(tg(inbound, "contact", phone="+919812345678"))
    chat(tg(inbound, "text", text="Gupta Medical"))
    chat(tg(inbound, "callback", action="onb.type:pharmacy"))
    geocoder.mock(side_effect=[httpx.Response(200, json={}), httpx.ConnectTimeout("slow")])
    assert "नहीं मिला" in reply(chat(tg(inbound, "text", text="Xyzpur")))["text"]
    assert "नहीं मिला" in reply(chat(tg(inbound, "text", text="Nagpur")))["text"]
    shop = db.query(Shop).filter_by(telegram_chat_id="777").one()
    assert shop.onboarding_step == "location" and shop.city is None


def test_second_start_creates_no_duplicate(chat, inbound, db):
    chat(tg(inbound, "command", text="/start"))
    chat(tg(inbound, "contact", phone="919812345678"))
    again = reply(chat(tg(inbound, "command", text="/start")))
    assert "दुकान का नाम" in again["text"]
    assert db.query(Shop).filter_by(telegram_chat_id="777").count() == 1
    assert db.query(Shop).count() == 2  # plus the onboarded `shop` fixture


def test_done_shop_start_is_a_greeting(chat, inbound, shop):
    text = reply(chat(inbound("command", text="/start")))["text"]
    assert "/help" in text
    assert reply(chat(inbound("text", text="hello")))["text"] != text  # not intercepted


def test_own_contact_with_existing_phone_links_that_shop(chat, inbound, db, shop, events_of):
    chat(tg(inbound, "command", text="/start", chat_id="888"))
    temp_id = db.query(Shop).filter_by(telegram_chat_id="888").one().id
    chat(tg(inbound, "contact", chat_id="888", phone="919800000001"))
    db.refresh(shop)
    assert shop.telegram_chat_id == "888"
    assert db.get(Shop, temp_id) is None and db.query(Shop).count() == 1
    welcome = [
        e.payload for e in db.query(Event).filter_by(shop_id=shop.id, type="chat.message").all()
    ][-1]
    assert welcome["channel"] == "telegram" and "Priya Test Pharmacy" in welcome["text"]


def test_telegram_typed_phone_is_not_stored(chat, inbound, db):
    chat(tg(inbound, "command", text="/start", chat_id="111"))
    typed = reply(chat(tg(inbound, "text", text="9811111111", chat_id="111")))
    assert "बटन दबाकर" in typed["text"] and typed["buttons"][0][0]["request"] == "contact"
    squatter = db.query(Shop).filter_by(telegram_chat_id="111").one()
    assert squatter.phone is None and squatter.onboarding_step == "phone"
    # The real owner's own contact now creates their shop instead of joining a squatted one.
    chat(tg(inbound, "command", text="/start", chat_id="222"))
    chat(tg(inbound, "contact", chat_id="222", phone="919811111111"))
    owner = db.query(Shop).filter_by(telegram_chat_id="222").one()
    assert owner.phone == "+919811111111" and owner.id != squatter.id


def test_typed_or_foreign_phone_does_not_link(chat, inbound, db, shop):
    chat(tg(inbound, "command", text="/start"))
    typed = reply(chat(tg(inbound, "text", text="+91 98000 00001")))
    assert "बटन दबाकर" in typed["text"]
    foreign = reply(chat(tg(inbound, "contact", phone=None)))
    assert "अपना ही नंबर" in foreign["text"]
    db.refresh(shop)
    assert shop.telegram_chat_id is None and db.query(Shop).count() == 2


def test_web_phone_of_another_shop_is_refused(chat, inbound, db, shop):
    new = Shop(onboarding_step="phone")
    db.add(new)
    db.commit()
    chat(inbound("command", text="/start", shop_id=new.id))
    text = reply(chat(inbound("text", text="9800000001", shop_id=new.id)))["text"]
    assert "किसी और दुकान" in text
    db.refresh(new)
    assert new.phone is None


def test_start_demo_links_demo_shop(chat, inbound, db, monkeypatch):
    demo = Shop(name="Priya Medical Store", is_demo=True, onboarding_step="done", language="hi")
    db.add(demo)
    db.commit()
    chat(tg(inbound, "command", text="/start demo", chat_id="555"))
    assert db.query(Shop).filter_by(telegram_chat_id="555").one().onboarding_step == "phone"

    monkeypatch.setattr(settings, "DEMO_MODE", True)
    chat(tg(inbound, "command", text="/start demo", chat_id="555"))
    db.refresh(demo)
    assert demo.telegram_chat_id == "555" and db.query(Shop).count() == 2
    again = reply(chat(tg(inbound, "command", text="/start demo", chat_id="555")))
    assert "Priya Medical Store" in again["text"] and db.query(Shop).count() == 2


def test_demo_takeover_needs_link_code(chat, inbound, db, monkeypatch):
    demo = Shop(
        name="Priya Medical Store", is_demo=True, onboarding_step="done", telegram_chat_id="1"
    )
    db.add(demo)
    db.commit()
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    for text in ("/start demo", "/start demo-guess"):
        chat(tg(inbound, "command", text=text, chat_id="666"))
        db.refresh(demo)
        assert demo.telegram_chat_id == "1"
    monkeypatch.setattr(handlers.demo_settings, "DEMO_LINK_CODE", "s3cret")
    chat(tg(inbound, "command", text="/start demo-wrong", chat_id="666"))
    db.refresh(demo)
    assert demo.telegram_chat_id == "1"
    chat(tg(inbound, "command", text="/start demo-s3cret", chat_id="666"))
    db.refresh(demo)
    assert demo.telegram_chat_id == "666"


def test_stale_buttons(chat, inbound, shop, db):
    assert (
        reply(chat(inbound("callback", action="onb.type:bakery")))["text"]
        == "यह बटन अब काम नहीं करता।"
    )
    assert reply(chat(inbound("callback", action="onb.lang:en")))["text"] == "Saved."
    db.refresh(shop)
    assert shop.language == "en" and shop.onboarding_step == "done"


@pytest.mark.parametrize(
    ("text", "phone"),
    [
        ("9876543210", "+919876543210"),
        ("098765 43210", "+919876543210"),
        ("+91-98765-43210", "+919876543210"),
        ("919876543210", "+919876543210"),
        ("+14155550100", "+14155550100"),
        ("12345", None),
        ("call me at 9876543210", None),
        ("5876543210", None),
    ],
)
def test_parse_phone(text, phone):
    assert parse_phone(text) == phone
