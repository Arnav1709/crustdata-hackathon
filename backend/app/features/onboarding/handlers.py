"""Onboarding on both channels: welcome → language → shop type → name + city → step "stock".

Ingest then moves the shop through "sales" to "done"; the forecasting feature sends the first
forecast graph when meta["forecast_graph"] is "pending".
"""

import hmac
import html
import re

from sqlalchemy import func, select

from app.agent import outbox
from app.agent.registry import action, expect, handler
from app.agent.types import Button, Ctx, Reply
from app.config import settings
from app.events import emit
from app.features.onboarding import geo
from app.models import Product, Shop

FRESH = {"phone", "name"}  # where core (new Telegram chat) and POST /api/shops start a shop
STEPS = ["language", "type", "location"]
ALL_KINDS = {"command", "text", "voice", "audio", "document", "photo", "contact", "location"}
SHOP_TYPES = {
    "pharmacy": ("Medicine / pharmacy", "दवा / मेडिकल"),
    "kirana": ("Kirana", "किराना"),
    "electrical": ("Electrical", "इलेक्ट्रिकल"),
    "shoes": ("Shoes", "जूते-चप्पल"),
    "clothing": ("Clothing", "कपड़े"),
    "hardware": ("Hardware", "हार्डवेयर"),
    "other": ("Other", "अन्य"),
}
TYPE_WORDS = {
    "pharmacy": ("pharma", "medical", "chemist", "medicine", "dawa", "मेडिकल", "दवा", "फार्मेसी"),
    "kirana": ("kirana", "grocery", "किराना"),
    "electrical": ("electric", "इलेक्ट्रिक", "बिजली"),
    "shoes": ("shoe", "footwear", "जूत", "चप्पल"),
    "clothing": ("cloth", "garment", "कपड़", "कपडे"),
    "hardware": ("hardware", "हार्डवेयर"),
    "other": ("other", "अन्य", "general", "जनरल"),
}
LANG_WORDS = {
    "hi": ("hi", "hindi", "हिंदी", "हिन्दी"),
    "en": ("en", "english", "अंग्रेज़ी", "अंग्रेजी", "इंग्लिश"),
}
NAME_CITY = re.compile(r"\s*(?:,|\n|\s-\s|\s+in\s+|\s+में\s+)\s*", re.IGNORECASE)

WELCOME = (
    "Namaste! I'm <b>StockSense</b>, your shop's stock assistant.\n"
    "• Send your stock list and sales; I keep count for you.\n"
    "• I forecast the next 2 weeks and warn you before items run out.\n"
    "• I find vendors with prices and get the order ready on WhatsApp.\n"
    "Setup takes about 2 minutes.",
    "नमस्ते! मैं <b>StockSense</b> हूँ, आपकी दुकान का स्टॉक सहायक।\n"
    "• स्टॉक लिस्ट और बिक्री भेजिए, हिसाब मैं रखूँगा।\n"
    "• अगले 2 हफ़्ते का अनुमान लगाकर सामान खत्म होने से पहले बताऊँगा।\n"
    "• दाम के साथ विक्रेता ढूँढकर WhatsApp पर ऑर्डर तैयार करूँगा।\n"
    "सेटअप में करीब 2 मिनट लगेंगे।",
)
BACK = ("Welcome back!", "फिर से स्वागत है!")
STOCK_PROMPT = (
    "✅ <b>{name}</b> is set up!\n\nNow send your current <b>stock list</b> as a PDF "
    "(item name + quantity in stock). An Excel file or photos also work.",
    "✅ <b>{name}</b> सेट हो गई!\n\nअब अपनी मौजूदा <b>स्टॉक लिस्ट</b> PDF में भेजें "
    "(सामान का नाम + कितना स्टॉक है)। Excel फ़ाइल या फ़ोटो भी चलेगी।",
)
SALES_PROMPT = (
    "Now send 2–3 months of <b>sales</b>: an export from your billing app (PDF or Excel), "
    "or up to 15 photos of your sales register.",
    "अब 2–3 महीने की <b>बिक्री</b> भेजें: बिलिंग ऐप का एक्सपोर्ट (PDF या Excel), "
    "या बिक्री रजिस्टर की 15 तक फ़ोटो।",
)
HELP_HINT = ("Send /help to see what I can do.", "मैं क्या कर सकता हूँ, यह देखने के लिए /help भेजें।")
EXPIRED = ("That button has expired.", "यह बटन अब काम नहीं करता।")


def both(en: str, hi: str) -> str:
    """Before the language is picked the shop's language is unknown, so text carries both."""
    return f"{hi}\n\n<i>{en}</i>"


def _say(ctx: Ctx, en: str, hi: str) -> str:
    return both(en, hi) if ctx.shop.onboarding_step in FRESH | {"language"} else ctx.t(en, hi)


def _name(ctx: Ctx) -> str:
    return html.escape(ctx.shop.name or "")


def _updated(ctx: Ctx, *fields: str) -> None:
    emit(ctx.db, ctx.shop.id, "shop.updated", {"fields": sorted(fields)})


def _missing(shop: Shop, step: str) -> bool:
    return {
        "language": True,  # always asked: the default "hi" may not be the owner's choice
        "type": not shop.shop_type,
        "location": not (shop.name and shop.city),
    }[step]


def _prompt(ctx: Ctx, step: str, data: dict) -> Reply:
    if step == "language":
        buttons = [[Button("हिंदी", action="onb.lang:hi"), Button("English", action="onb.lang:en")]]
        return Reply(both("Which language should I use?", "आप किस भाषा में बात करेंगे?"), buttons)
    if step == "type":
        kinds = [Button(ctx.t(*label), action=f"onb.type:{k}") for k, label in SHOP_TYPES.items()]
        rows = [kinds[i : i + 2] for i in range(0, len(kinds), 2)]
        return Reply(ctx.t("What kind of shop do you have?", "आपकी दुकान किस चीज़ की है?"), rows)
    if data.get("name"):
        name = html.escape(data["name"])
        return Reply(ctx.t(f"Which city is <b>{name}</b> in?", f"<b>{name}</b> किस शहर में है?"))
    location = [[Button(ctx.t("📍 Share location", "📍 लोकेशन भेजें"), request="location")]]
    if data.get("coords"):
        return Reply(
            ctx.t(
                "Got the location. Now send the shop's name and city, like: "
                "<i>Sharma Medical, Nagpur</i>",
                "लोकेशन मिल गई। अब दुकान का नाम और शहर भेजें, जैसे: <i>शर्मा मेडिकल, नागपुर</i>",
            )
        )
    return Reply(
        ctx.t(
            "Send your shop's name and city in one message, like: <i>Sharma Medical, Nagpur</i>\n"
            "You can also share your location first.",
            "दुकान का नाम और शहर एक मैसेज में भेजें, जैसे: <i>शर्मा मेडिकल, नागपुर</i>\n"
            "चाहें तो पहले लोकेशन भी भेज सकते हैं।",
        ),
        location,
    )


def _ask(ctx: Ctx, step: str, data: dict | None = None, note: str | None = None) -> list[Reply]:
    data = {**(data or {}), "step": step}
    if ctx.shop.onboarding_step != step:
        ctx.shop.onboarding_step = step
        _updated(ctx, "onboarding_step")
    ctx.expect(f"onb.{step}", data)
    reply = _prompt(ctx, step, data)
    if note:
        reply.text = f"{note}\n\n{reply.text}"
    return [reply]


def _finish(ctx: Ctx) -> list[Reply]:
    """Hands over to ingest (stock list, then sales); alerts stay off until daily sales start."""
    shop = ctx.shop
    shop.onboarding_step = "stock"
    shop.meta = {**(shop.meta or {}), "alerts_enabled": False, "forecast_graph": "pending"}
    ctx.clear_expect()
    _updated(ctx, "onboarding_step")
    return [Reply(ctx.t(*STOCK_PROMPT).format(name=_name(ctx)))]


def _advance(ctx: Ctx, after: str) -> list[Reply]:
    """Asks the first unanswered step after `after`; past the last one, moves to "stock"."""
    for step in STEPS[STEPS.index(after) + 1 :]:
        if _missing(ctx.shop, step):
            return _ask(ctx, step)
    return _finish(ctx)


def _start(ctx: Ctx) -> list[Reply]:
    return [Reply(both(*WELCOME)), *_ask(ctx, "language")]


def _resume(ctx: Ctx, en: str = BACK[0], hi: str = BACK[1]) -> list[Reply]:
    """Continues wherever this shop's onboarding is; a fresh shop gets the welcome."""
    step = ctx.shop.onboarding_step
    if step in FRESH:
        return _start(ctx)
    note = _say(ctx, en, hi)
    if step in STEPS:
        return _ask(ctx, step, note=note)
    if step == "stock":
        return [Reply(f"{note}\n\n{ctx.t(*STOCK_PROMPT).format(name=_name(ctx))}")]
    if step == "sales":
        return [Reply(f"{note}\n\n{ctx.t(*SALES_PROMPT)}")]
    return [Reply(f"{note}\n\n{ctx.t(*HELP_HINT)}")]


def _disposable(ctx: Ctx, shop: Shop) -> bool:
    """A shop core created for a new chat that never got as far as a name."""
    if shop.is_demo or shop.phone or shop.name:
        return False
    products = select(func.count()).select_from(Product).where(Product.shop_id == shop.id)
    return not ctx.db.scalar(products)


def _move_chat(ctx: Ctx, target: Shop, en: str, hi: str) -> list[Reply]:
    """Links this Telegram chat to `target`; replies are delivered to it, so core gets none."""
    db, current = ctx.db, ctx.shop
    current.telegram_chat_id = None
    if _disposable(ctx, current):
        db.delete(current)
    else:
        current.chat_state = {}
        _updated(ctx, "telegram_chat_id")
    db.flush()
    target.telegram_chat_id = ctx.inbound.chat_id
    ctx.shop = target
    ctx.clear_expect()
    _updated(ctx, "telegram_chat_id")
    outbox.deliver(db, target, _resume(ctx, en, hi), channel="telegram")
    return []


def _link_demo(ctx: Ctx, arg: str) -> list[Reply] | None:
    """`/start demo` links the demo shop while no chat holds it; taking it over from another
    chat needs `/start demo-<DEMO_LINK_CODE>` (off when the code is unset)."""
    if not settings.DEMO_MODE or ctx.inbound.channel != "telegram":
        return None
    demo = ctx.db.scalar(select(Shop).where(Shop.is_demo.is_(True)).order_by(Shop.id).limit(1))
    if demo is None:
        return None
    name = html.escape(demo.name or "")
    en, hi = f"Linked to the demo shop <b>{name}</b>.", f"डेमो दुकान <b>{name}</b> से जुड़ गए।"
    if demo.id == ctx.shop.id:
        return _resume(ctx, en, hi)
    code = settings.DEMO_LINK_CODE
    takeover = bool(code) and hmac.compare_digest(arg.encode(), f"demo-{code}".encode())
    if demo.telegram_chat_id and not takeover:
        return None
    return _move_chat(ctx, demo, en, hi)


@handler(name="onboarding.start", kinds=ALL_KINDS, priority=0)
def onboarding(ctx: Ctx) -> list[Reply] | None:
    inbound = ctx.inbound
    if inbound.command == "/start":
        arg = ((inbound.text or "").split()[1:2] or [""])[0]
        if arg.startswith("demo") and (linked := _link_demo(ctx, arg)) is not None:
            return linked
        replies = _resume(ctx)
        if (
            arg == "onboard"
            and inbound.channel == "telegram"
            and ctx.shop.onboarding_step
            in (
                "stock",
                "sales",
                "done",
            )
        ):
            # The landing page link from a chat that already has a shop: offer a fresh one.
            button = Button(ctx.t("➕ Set up a new shop", "➕ नई दुकान सेट करें"), action="onb.new")
            replies[-1].buttons = [[button]]
        return replies
    if inbound.kind == "command" or ctx.shop.onboarding_step not in FRESH | set(STEPS):
        return None
    return _resume(ctx)


def _answer_language(ctx: Ctx, data: dict) -> list[Reply]:
    lang = _match(ctx.inbound.text, LANG_WORDS) if ctx.inbound.kind == "text" else None
    if lang is None:
        return _ask(ctx, "language")
    return _set_language(ctx, lang)


def _set_language(ctx: Ctx, lang: str) -> list[Reply]:
    ctx.shop.language = lang
    _updated(ctx, "language")
    return _advance(ctx, "language")


def _match(text: str | None, words: dict[str, tuple]) -> str | None:
    text = (text or "").strip().lower()
    for key, options in words.items():
        if any(text == w or (len(w) > 2 and w in text) for w in options):
            return key
    return None


def _answer_type(ctx: Ctx, data: dict) -> list[Reply]:
    key = _match(ctx.inbound.text, TYPE_WORDS) if ctx.inbound.kind == "text" else None
    if key is None:
        return _ask(ctx, "type")
    return _set_type(ctx, key)


def _set_type(ctx: Ctx, key: str) -> list[Reply]:
    ctx.shop.shop_type = key
    _updated(ctx, "shop_type")
    return _advance(ctx, "type")


def split_name_city(text: str) -> tuple[str, str | None]:
    """'Sharma Medical, Nagpur' → ('Sharma Medical', 'Nagpur'); no separator → (text, None)."""
    parts = [p for p in NAME_CITY.split(text.strip()) if p]
    if len(parts) < 2:
        return text.strip(), None
    return ", ".join(parts[:-1]), parts[-1]


def _answer_location(ctx: Ctx, data: dict) -> list[Reply]:
    inbound, shop = ctx.inbound, ctx.shop
    if inbound.kind == "location" and inbound.lat is not None and inbound.lng is not None:
        if not (-90 <= inbound.lat <= 90 and -180 <= inbound.lng <= 180):
            return _ask(ctx, "location", data)
        shop.lat, shop.lng = inbound.lat, inbound.lng
        _updated(ctx, "lat", "lng")
        return _ask(ctx, "location", {**data, "coords": True})
    text = (inbound.text or "").strip() if inbound.kind == "text" else ""
    if data.get("name"):
        name, city, guessed = data["name"], text, False
    else:
        name, city = split_name_city(text)
        guessed = city is None and len(text.split()) > 1
        if guessed:  # "Sharma Medical Nagpur": try the last word as the city
            name, city = text.rsplit(maxsplit=1)
    if not 2 <= len(name) <= 60:
        note = ctx.t("Please send the shop's name and city.", "कृपया दुकान का नाम और शहर भेजें।")
        return _ask(ctx, "location", data, note)
    if city is None or not 2 <= len(city) <= 60:
        return _ask(ctx, "location", {**data, "name": name})
    found = None
    if not (data.get("coords") and not guessed):
        ctx.db.commit()  # release the write lock before the HTTP call
        found = geo.geocode(city)
    if found is None and guessed:
        return _ask(ctx, "location", {**data, "name": text})
    if found is None and not data.get("coords"):
        bad = html.escape(city)
        note = ctx.t(
            f"I couldn't find “{bad}”. Try the district name or share your location.",
            f"“{bad}” नहीं मिला। ज़िले का नाम लिखें या लोकेशन भेजें।",
        )
        return _ask(ctx, "location", {**data, "name": name}, note)
    shop.name = name
    if found is not None and not data.get("coords"):
        shop.city, shop.lat, shop.lng = found["city"], found["lat"], found["lng"]
    else:
        shop.city = found["city"] if found else city
    _updated(ctx, "name", "city", "lat", "lng")
    return _finish(ctx)


ANSWERS = {"language": _answer_language, "type": _answer_type, "location": _answer_location}


def answer(ctx: Ctx, data: dict) -> list[Reply] | None:
    """Expect onb.<step>; a stale expect (step already passed) falls through."""
    step = data.get("step")
    if step not in ANSWERS or step != ctx.shop.onboarding_step:
        return None
    return ANSWERS[step](ctx, data)


for _step in STEPS:
    expect(f"onb.{_step}")(answer)


@action("onb.type")
def pick_type(ctx: Ctx, args: list[str]) -> list[Reply]:
    key = args[0] if args else ""
    if key not in SHOP_TYPES:
        return [Reply(ctx.t(*EXPIRED))]
    if ctx.shop.onboarding_step == "type":
        return _set_type(ctx, key)
    ctx.shop.shop_type = key
    _updated(ctx, "shop_type")
    return [Reply(ctx.t("Saved.", "सेव हो गया।"))]


@action("onb.lang")
def pick_language(ctx: Ctx, args: list[str]) -> list[Reply]:
    lang = args[0] if args else ""
    if lang not in LANG_WORDS:
        return [Reply(ctx.t(*EXPIRED))]
    if ctx.shop.onboarding_step in FRESH | {"language"}:
        return _set_language(ctx, lang)
    ctx.shop.language = lang
    _updated(ctx, "language")
    return [Reply(ctx.t("Saved.", "सेव हो गया।"))]


@action("onb.new")
def new_shop(ctx: Ctx, args: list[str]) -> list[Reply]:
    """Moves this Telegram chat to a fresh shop; the old shop keeps all its data."""
    if ctx.inbound.channel != "telegram" or ctx.shop.onboarding_step in FRESH | set(STEPS):
        return _resume(ctx)
    fresh = Shop(telegram_chat_id=None, onboarding_step="phone", language=ctx.shop.language)
    ctx.db.add(fresh)
    ctx.db.flush()
    emit(ctx.db, fresh.id, "shop.updated", {"fields": ["created"]})
    return _move_chat(ctx, fresh, *BACK)
