import httpx
import pytest

from app.config import settings
from app.features.onboarding import geo
from app.features.onboarding.handlers import split_name_city
from app.models import Event, Product, Shop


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


def outs(messages):
    return [m["payload"] for m in messages if m["payload"]["direction"] == "out"]


def tg(inbound, kind, chat_id="777", **kw):
    return inbound(kind, channel="telegram", chat_id=chat_id, **kw)


def actions(payload):
    return [b.get("action") for row in payload["buttons"] for b in row]


def test_web_flow_order(chat, inbound, db, geocoder, events_of):
    new = Shop(onboarding_step="name")  # as POST /api/shops creates it
    db.add(new)
    db.commit()

    def web(kind, **kw):
        return chat(inbound(kind, shop_id=new.id, **kw))

    welcome, language = outs(web("command", text="/start"))
    assert "StockSense" in welcome["text"] and "नमस्ते" in welcome["text"]
    assert actions(language) == ["onb.lang:hi", "onb.lang:en"]
    kinds = reply(web("callback", action="onb.lang:en"))
    assert kinds["text"] == "What kind of shop do you have?"
    assert actions(kinds) == [
        "onb.type:pharmacy",
        "onb.type:kirana",
        "onb.type:electrical",
        "onb.type:shoes",
        "onb.type:clothing",
        "onb.type:hardware",
        "onb.type:other",
    ]
    where = reply(web("callback", action="onb.type:electrical"))
    assert "name and city" in where["text"] and where["buttons"][0][0]["request"] == "location"
    geocoder.mock(return_value=geocoder.found("Nagpur", 21.146, 79.085))
    done = reply(web("text", text="Sharma Electricals, nagpur"))
    assert done["text"].startswith("✅ <b>Sharma Electricals</b> is set up!")
    assert "stock list" in done["text"] and "PDF" in done["text"]
    db.refresh(new)
    assert (new.name, new.shop_type, new.city, new.lat, new.language, new.phone) == (
        "Sharma Electricals",
        "electrical",
        "Nagpur",
        21.146,
        "en",
        None,
    )
    assert new.onboarding_step == "stock" and new.chat_state == {}
    assert new.meta == {"alerts_enabled": False, "forecast_graph": "pending"}
    fields = {f for p in events_of("shop.updated") for f in p["fields"]}
    assert {"language", "shop_type", "name", "city", "onboarding_step"} <= fields


def test_hindi_choice_switches_every_later_prompt(chat, inbound, db, geocoder):
    start = outs(chat(tg(inbound, "command", text="/start")))
    assert start[-1]["channel"] == "telegram" and "<i>Which language" in start[-1]["text"]
    kinds = reply(chat(tg(inbound, "callback", action="onb.lang:hi")))
    assert kinds["text"] == "आपकी दुकान किस चीज़ की है?"
    assert kinds["buttons"][0][0]["text"] == "दवा / मेडिकल"
    where = reply(chat(tg(inbound, "text", text="medical store")))  # typed instead of tapped
    assert "दुकान का नाम और शहर" in where["text"] and "<i>Send" not in where["text"]
    geocoder.mock(return_value=geocoder.found("Nagpur", 21.15, 79.09))
    done = reply(chat(tg(inbound, "text", text="Gupta Medical Nagpur")))  # no separator
    assert "स्टॉक लिस्ट" in done["text"]
    shop = db.query(Shop).filter_by(telegram_chat_id="777").one()
    assert (shop.name, shop.city, shop.shop_type, shop.language, shop.onboarding_step) == (
        "Gupta Medical",
        "Nagpur",
        "pharmacy",
        "hi",
        "stock",
    )


def test_typed_english_and_location_share_skip_geocoding(chat, inbound, db):
    chat(tg(inbound, "command", text="/start"))
    chat(tg(inbound, "text", text="English please"))
    chat(tg(inbound, "callback", action="onb.type:kirana"))
    got = reply(chat(tg(inbound, "location", lat=21.15, lng=79.09)))
    assert got["text"].startswith("Got the location.")
    chat(tg(inbound, "text", text="Verma Kirana, Nagpur"))  # unmocked geocoding would fail
    shop = db.query(Shop).filter_by(telegram_chat_id="777").one()
    assert (shop.name, shop.city, shop.lat, shop.language, shop.onboarding_step) == (
        "Verma Kirana",
        "Nagpur",
        21.15,
        "en",
        "stock",
    )


def test_unknown_city_asks_for_the_city_again(chat, inbound, db, geocoder):
    chat(tg(inbound, "command", text="/start"))
    chat(tg(inbound, "callback", action="onb.lang:en"))
    chat(tg(inbound, "callback", action="onb.type:shoes"))
    geocoder.mock(
        side_effect=[
            httpx.Response(200, json={}),
            httpx.ConnectTimeout("slow"),
            geocoder.found("Wardha", 20.74, 78.6),
        ]
    )
    assert "couldn't find" in reply(chat(tg(inbound, "text", text="Bata Shoes, Xyzpur")))["text"]
    assert "couldn't find" in reply(chat(tg(inbound, "text", text="Nagpur")))["text"]
    chat(tg(inbound, "text", text="Wardha"))
    shop = db.query(Shop).filter_by(telegram_chat_id="777").one()
    assert (shop.name, shop.city, shop.onboarding_step) == ("Bata Shoes", "Wardha", "stock")


def test_name_without_city_asks_which_city(chat, inbound, db, geocoder):
    chat(tg(inbound, "command", text="/start"))
    chat(tg(inbound, "callback", action="onb.lang:en"))
    chat(tg(inbound, "callback", action="onb.type:other"))
    geocoder.mock(return_value=httpx.Response(200, json={}))
    asked = reply(chat(tg(inbound, "text", text="Raj Stores")))  # "Stores" is not a city
    assert asked["text"] == "Which city is <b>Raj Stores</b> in?"
    geocoder.mock(return_value=geocoder.found("Pune", 18.52, 73.86))
    chat(tg(inbound, "text", text="Pune"))
    shop = db.query(Shop).filter_by(telegram_chat_id="777").one()
    assert (shop.name, shop.city) == ("Raj Stores", "Pune")


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        ("Sharma Medical, Nagpur", ("Sharma Medical", "Nagpur")),
        ("Sharma Medical\nNagpur", ("Sharma Medical", "Nagpur")),
        ("Sharma Medical in Nagpur", ("Sharma Medical", "Nagpur")),
        ("शर्मा मेडिकल, नागपुर", ("शर्मा मेडिकल", "नागपुर")),
        ("Sharma Medical", ("Sharma Medical", None)),
    ],
)
def test_split_name_city(text, parts):
    assert split_name_city(text) == parts


def test_deep_link_start_from_a_new_chat(chat, inbound, db):
    welcome, language = outs(chat(tg(inbound, "command", text="/start onboard", chat_id="901")))
    assert "StockSense" in welcome["text"] and actions(language) == ["onb.lang:hi", "onb.lang:en"]
    assert not any(b.get("request") == "contact" for row in language["buttons"] for b in row)
    shop = db.query(Shop).filter_by(telegram_chat_id="901").one()
    assert shop.onboarding_step == "language" and shop.chat_state["expect"] == "onb.language"


def test_deep_link_from_an_onboarded_chat_offers_a_new_shop(chat, inbound, db, shop, events_of):
    shop.telegram_chat_id = "902"
    db.add(Product(shop_id=shop.id, name="ORS"))
    db.commit()
    greet = reply(chat(tg(inbound, "command", text="/start onboard", chat_id="902")))
    assert "/help" in greet["text"] and actions(greet) == ["onb.new"]
    chat(tg(inbound, "callback", action="onb.new", chat_id="902"))
    db.refresh(shop)
    fresh = db.query(Shop).filter_by(telegram_chat_id="902").one()
    assert shop.telegram_chat_id is None and shop.name == "Priya Test Pharmacy"
    assert fresh.id != shop.id and fresh.onboarding_step == "language"
    sent = [e.payload for e in db.query(Event).filter_by(shop_id=fresh.id, type="chat.message")]
    assert "StockSense" in sent[0]["text"] and actions(sent[-1]) == ["onb.lang:hi", "onb.lang:en"]


def test_second_start_creates_no_duplicate(chat, inbound, db):
    chat(tg(inbound, "command", text="/start"))
    chat(tg(inbound, "callback", action="onb.lang:hi"))
    again = reply(chat(tg(inbound, "command", text="/start")))
    assert "फिर से स्वागत" in again["text"] and "किस चीज़" in again["text"]
    assert db.query(Shop).filter_by(telegram_chat_id="777").count() == 1
    assert db.query(Shop).count() == 2  # plus the onboarded `shop` fixture


def test_done_shop_start_is_a_greeting(chat, inbound, shop):
    text = reply(chat(inbound("command", text="/start")))["text"]
    assert "/help" in text
    assert reply(chat(inbound("text", text="hello")))["text"] != text  # not intercepted


def test_start_demo_links_demo_shop(chat, inbound, db, monkeypatch):
    demo = Shop(name="Priya Medical Store", is_demo=True, onboarding_step="done", language="hi")
    db.add(demo)
    db.commit()
    chat(tg(inbound, "command", text="/start demo", chat_id="555"))
    assert db.query(Shop).filter_by(telegram_chat_id="555").one().onboarding_step == "language"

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
    monkeypatch.setattr(settings, "DEMO_LINK_CODE", "s3cret")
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
