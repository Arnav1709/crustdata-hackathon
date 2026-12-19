"""Onboarding on both channels: phone → name → type → location → language → step "stock"."""

import hmac
import html
import re

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import func, select

from app.agent import outbox
from app.agent.registry import action, expect, handler
from app.agent.types import Button, Ctx, Reply
from app.config import REPO_ROOT, settings
from app.events import emit
from app.features.onboarding import geo
from app.models import Product, Shop


class DemoSettings(BaseSettings):
    """Read like app.config.settings; kept here because config.py is a platform file."""

    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")
    DEMO_LINK_CODE: str = ""


demo_settings = DemoSettings()
STEPS = ["phone", "name", "type", "location", "language"]
ALL_KINDS = {"command", "text", "voice", "audio", "document", "photo", "contact", "location"}
SHOP_TYPES = {
    "pharmacy": ("Medical / pharmacy", "मेडिकल स्टोर"),
    "kirana": ("Kirana", "किराना"),
    "general": ("General store", "जनरल स्टोर"),
}
TYPE_WORDS = {
    "pharmacy": ("pharma", "medical", "chemist", "medicine", "dawa", "मेडिकल", "दवा", "फार्मेसी"),
    "kirana": ("kirana", "grocery", "किराना"),
    "general": ("general", "जनरल"),
}
LANG_WORDS = {
    "hi": ("hi", "hindi", "हिंदी", "हिन्दी"),
    "en": ("en", "english", "अंग्रेज़ी", "अंग्रेजी", "इंग्लिश"),
}

WELCOME = (
    "Namaste! I'm StockSense, your stock assistant. Let's set up your shop in a minute.",
    "नमस्ते! मैं StockSense हूँ, आपका स्टॉक सहायक। एक मिनट में आपकी दुकान सेट करते हैं।",
)
STOCK_PROMPT = (
    "All set, <b>{name}</b>! Now send your current stock list: a PDF, an Excel/CSV file or "
    "photos of your stock register.",
    "हो गया, <b>{name}</b>! अब अपनी मौजूदा स्टॉक लिस्ट भेजें: PDF, Excel/CSV फ़ाइल या स्टॉक "
    "रजिस्टर की फ़ोटो।",
)
HELP_HINT = ("Send /help to see what I can do.", "मैं क्या कर सकता हूँ, यह देखने के लिए /help भेजें।")
EXPIRED = ("That button has expired.", "यह बटन अब काम नहीं करता।")


def both(en: str, hi: str) -> str:
    """Before the language step the shop's language is unknown, so prompts carry both."""
    return f"{hi}\n<i>{en}</i>"


def _say(ctx: Ctx, en: str, hi: str) -> str:
    return both(en, hi) if ctx.shop.onboarding_step in STEPS else ctx.t(en, hi)


def _name(ctx: Ctx) -> str:
    return html.escape(ctx.shop.name or "")


def _updated(ctx: Ctx, *fields: str) -> None:
    emit(ctx.db, ctx.shop.id, "shop.updated", {"fields": sorted(fields)})


def parse_phone(text: str | None) -> str | None:
    """E.164 for Indian mobile numbers typed any common way, or any number with a leading +."""
    text = (text or "").strip()
    if re.search(r"[^\d\s+\-().]", text):
        return None
    digits = re.sub(r"\D", "", text)
    if len(digits) == 10 and digits[0] in "6789":
        return "+91" + digits
    if len(digits) == 11 and digits.startswith("0") and digits[1] in "6789":
        return "+91" + digits[1:]
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return "+" + digits
    if text.startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits
    return None


def _missing(shop: Shop, step: str) -> bool:
    return {
        "phone": not shop.phone,
        "name": not shop.name,
        "type": not shop.shop_type,
        "location": shop.lat is None and not shop.city,
        "language": True,  # always asked: the default "hi" may not be the owner's choice
    }[step]


def _prompt(ctx: Ctx, step: str, data: dict) -> Reply:
    if step == "phone":
        if ctx.inbound.channel == "web":
            text = both("Please type your mobile number.", "अपना मोबाइल नंबर लिखकर भेजें।")
        else:
            text = both(
                "Tap the button below to share your phone number.",
                "नीचे बटन दबाकर अपना फ़ोन नंबर भेजें।",
            )
        return Reply(text, [[Button("📱 नंबर भेजें / Share number", request="contact")]])
    if step == "name":
        return Reply(both("What is your shop's name?", "आपकी दुकान का नाम क्या है?"))
    if step == "type":
        rows = [
            [Button(f"{hi} / {en}", action=f"onb.type:{k}")] for k, (en, hi) in SHOP_TYPES.items()
        ]
        return Reply(both("What kind of shop is it?", "आपकी दुकान किस तरह की है?"), rows)
    if step == "location":
        if data.get("coords"):
            return Reply(
                both("Got the location. Which city is this?", "लोकेशन मिल गई। यह कौन सा शहर है?")
            )
        return Reply(
            both(
                "Where is your shop? Share your location or type your city.",
                "आपकी दुकान कहाँ है? लोकेशन भेजें या शहर का नाम लिखें।",
            ),
            [[Button("📍 लोकेशन भेजें / Share location", request="location")]],
        )
    buttons = [[Button("हिंदी", action="onb.lang:hi"), Button("English", action="onb.lang:en")]]
    return Reply(both("Which language should I reply in?", "मैं किस भाषा में जवाब दूँ?"), buttons)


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


def _advance(ctx: Ctx, after: str | None, note: str | None = None) -> list[Reply]:
    """Asks the first unanswered step after `after`; past the last one, moves to "stock"."""
    start = STEPS.index(after) + 1 if after else 0
    for step in STEPS[start:]:
        if _missing(ctx.shop, step):
            return _ask(ctx, step, note=note)
    ctx.shop.onboarding_step = "stock"
    ctx.clear_expect()
    _updated(ctx, "onboarding_step")
    text = ctx.t(*STOCK_PROMPT).format(name=_name(ctx))
    return [Reply(f"{note}\n\n{text}" if note else text)]


def _resume(ctx: Ctx, en: str, hi: str) -> list[Reply]:
    """Greets with (en, hi) and continues wherever this shop's onboarding is."""
    note = _say(ctx, en, hi)
    step = ctx.shop.onboarding_step
    if step in STEPS:
        return _advance(ctx, None, note)
    if step == "stock":
        return [Reply(f"{note}\n\n{ctx.t(*STOCK_PROMPT).format(name=_name(ctx))}")]
    return [Reply(f"{note}\n\n{ctx.t(*HELP_HINT)}")]


def _disposable(ctx: Ctx, shop: Shop) -> bool:
    """A shop core created for a new chat that never got past the first question."""
    if shop.is_demo or shop.phone or shop.name or shop.onboarding_step != "phone":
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
    code = demo_settings.DEMO_LINK_CODE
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
        return _resume(ctx, *WELCOME)
    if inbound.kind == "command" or ctx.shop.onboarding_step not in STEPS:
        return None
    return _advance(ctx, None, both(*WELCOME))


def _answer_phone(ctx: Ctx, data: dict) -> list[Reply]:
    inbound, shop = ctx.inbound, ctx.shop
    if inbound.channel == "telegram" and not (inbound.kind == "contact" and inbound.phone):
        # Only a shared own contact proves ownership; a typed number could squat someone's shop.
        note = both(
            "Please tap the button to share your own number.", "कृपया बटन दबाकर अपना ही नंबर भेजें।"
        )
        return _ask(ctx, "phone", note=note)
    if inbound.kind == "contact":
        phone = parse_phone(inbound.phone if inbound.phone.startswith("+") else "+" + inbound.phone)
    else:
        phone = parse_phone(inbound.text) if inbound.kind == "text" else None
    if phone is None:
        note = both("That doesn't look like a mobile number.", "यह मोबाइल नंबर नहीं लगता।")
        return _ask(ctx, "phone", note=note)
    other = ctx.db.scalar(select(Shop).where(Shop.phone == phone, Shop.id != shop.id))
    if other is not None:
        if inbound.channel == "telegram":
            name = html.escape(other.name or "")
            return _move_chat(
                ctx,
                other,
                f"Welcome back! Linked to <b>{name}</b>.",
                f"फिर से स्वागत है! <b>{name}</b> से जुड़ गए।",
            )
        note = both("This number belongs to another shop.", "यह नंबर किसी और दुकान का है।")
        return _ask(ctx, "phone", note=note)
    shop.phone = phone
    _updated(ctx, "phone")
    return _advance(ctx, "phone")


def _answer_name(ctx: Ctx, data: dict) -> list[Reply]:
    name = (ctx.inbound.text or "").strip() if ctx.inbound.kind == "text" else ""
    if not 2 <= len(name) <= 60:
        note = both("Please type the shop's name.", "कृपया दुकान का नाम लिखें।")
        return _ask(ctx, "name", note=note)
    ctx.shop.name = name
    _updated(ctx, "name")
    return _advance(ctx, "name")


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
    ctx.shop.shop_type = key
    _updated(ctx, "shop_type")
    return _advance(ctx, "type")


def _answer_location(ctx: Ctx, data: dict) -> list[Reply]:
    inbound, shop = ctx.inbound, ctx.shop
    if inbound.kind == "location" and inbound.lat is not None and inbound.lng is not None:
        if not (-90 <= inbound.lat <= 90 and -180 <= inbound.lng <= 180):
            return _ask(ctx, "location")
        shop.lat, shop.lng = inbound.lat, inbound.lng
        _updated(ctx, "lat", "lng")
        return (
            _ask(ctx, "location", {"coords": True}) if not shop.city else _advance(ctx, "location")
        )
    city = (inbound.text or "").strip() if inbound.kind == "text" else ""
    if not 2 <= len(city) <= 60:
        return _ask(ctx, "location", data)
    if data.get("coords"):
        shop.city = city
        _updated(ctx, "city")
        return _advance(ctx, "location")
    ctx.db.commit()  # release the write lock before the HTTP call
    found = geo.geocode(city)
    if found is None:
        name = html.escape(city)
        note = both(
            f"I couldn't find “{name}”. Try the district name or share your location.",
            f"“{name}” नहीं मिला। ज़िले का नाम लिखें या लोकेशन भेजें।",
        )
        return _ask(ctx, "location", note=note)
    shop.city, shop.lat, shop.lng = found["city"], found["lat"], found["lng"]
    _updated(ctx, "city", "lat", "lng")
    return _advance(ctx, "location")


def _answer_language(ctx: Ctx, data: dict) -> list[Reply]:
    lang = _match(ctx.inbound.text, LANG_WORDS) if ctx.inbound.kind == "text" else None
    if lang is None:
        return _ask(ctx, "language")
    ctx.shop.language = lang
    _updated(ctx, "language")
    return _advance(ctx, "language")


ANSWERS = {
    "phone": _answer_phone,
    "name": _answer_name,
    "type": _answer_type,
    "location": _answer_location,
    "language": _answer_language,
}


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
    ctx.shop.shop_type = key
    _updated(ctx, "shop_type")
    if ctx.shop.onboarding_step == "type":
        return _advance(ctx, "type")
    return [Reply(ctx.t("Saved.", "सेव हो गया।"))]


@action("onb.lang")
def pick_language(ctx: Ctx, args: list[str]) -> list[Reply]:
    lang = args[0] if args else ""
    if lang not in LANG_WORDS:
        return [Reply(ctx.t(*EXPIRED))]
    ctx.shop.language = lang
    _updated(ctx, "language")
    if ctx.shop.onboarding_step == "language":
        return _advance(ctx, "language")
    return [Reply(ctx.t("Saved.", "सेव हो गया।"))]
