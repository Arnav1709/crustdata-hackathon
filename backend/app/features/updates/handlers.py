import re
import time
from concurrent.futures import ThreadPoolExecutor
from html import escape
from pathlib import Path

from app import db as database
from app import llm
from app.agent.registry import action, expect, handler
from app.agent.types import Ctx, Reply
from app.features.updates import parse, service
from app.matching import match_product
from app.models import Product, Shop

_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="updates-stt")
# Groq rejects other extensions; Telegram names voice notes *.oga.
STT_SUFFIXES = {".flac", ".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".ogg", ".opus", ".wav", ".webm"}
SKIP_WORDS = {"skip", "chhodo", "chodo", "nahi", "no", "cancel", "छोड़ो", "छोड़ें", "नहीं"}
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def _stt_name(filename: str | None) -> str:
    path = Path(filename or "voice.ogg")
    return path.name if path.suffix.lower() in STT_SUFFIXES else f"{path.stem or 'voice'}.ogg"


def _catalog(shop: Shop) -> list[str]:
    with database.session() as db:  # plain read session: no write lock while STT/LLM run
        return service.catalog(db, shop)


def _apply(ctx: Ctx, parsed: dict, source: str) -> list[Reply]:
    started = time.perf_counter()
    if parsed["intent"] == "question":
        replies = service.answer(ctx, parsed["question"], source)
    else:
        replies = service.handle_update(ctx, parsed["items"], source)
    ctx.timings["db"] = _ms(started)
    return replies


@handler(name="updates.voice", kinds={"voice", "audio"}, priority=40)
def voice(ctx: Ctx) -> list[Reply] | None:
    stored = ctx.inbound.file
    if stored is None:
        return None
    ctx.db.commit()
    started = time.perf_counter()
    audio = stored.path.read_bytes()
    stt = _POOL.submit(llm.transcribe, audio, _stt_name(stored.filename), language="hi")
    catalog = _catalog(ctx.shop)
    transcript = stt.result()
    ctx.timings["stt"] = _ms(started)
    if not transcript:
        return [
            Reply(
                ctx.t(
                    "I couldn't hear that clearly. Please type it, e.g. “PCM 12 bika”.",
                    "आवाज़ साफ़ नहीं सुनाई दी। कृपया लिखकर भेजें, जैसे “PCM 12 बिका”।",
                )
            )
        ]
    ctx.inbound.text = transcript
    started = time.perf_counter()
    parsed = parse.llm_parse(transcript, catalog, ctx.shop.shop_type)
    ctx.timings["llm"] = _ms(started)
    parsed = parsed or parse.rule_parse(transcript)
    if parsed is None or parsed["intent"] == "other":
        heard = escape(transcript)
        return [
            Reply(
                ctx.t(
                    f"I heard “{heard}” but couldn't tell what to update. "
                    "Try “PCM 12 bika” or “ORS ka kitna stock hai?”.",
                    f"मैंने सुना “{heard}”, पर समझ नहीं आया क्या बदलना है। "
                    "ऐसे बोलें: “PCM 12 बिका” या “ORS का कितना स्टॉक है?”",
                )
            )
        ]
    ctx.db.expire_all()  # rows loaded before the network calls may be stale now
    return _apply(ctx, parsed, "voice")


@handler(name="updates.text", kinds={"text"}, priority=50)
def text(ctx: Ctx) -> list[Reply] | None:
    parsed = parse.rule_parse(ctx.inbound.text)
    if parsed is None:
        ctx.db.commit()
        catalog = _catalog(ctx.shop)
        if not catalog:
            return None
        started = time.perf_counter()
        parsed = parse.llm_parse(ctx.inbound.text or "", catalog, ctx.shop.shop_type)
        ctx.timings["llm"] = _ms(started)
        ctx.db.expire_all()
    if parsed is None or parsed["intent"] == "other":
        return None
    return _apply(ctx, parsed, "text")


@expect(service.EXPECT)
def which(ctx: Ctx, data: dict) -> list[Reply] | None:
    """A typed answer to the pending question; anything else falls through as a new message."""
    if ctx.inbound.kind != "text" or not data.get("pending"):
        return None
    entry = data["pending"][0]
    answer = (ctx.inbound.text or "").strip()
    if answer.lower() in SKIP_WORDS:
        return service.resolve(ctx, data, None)
    if entry["check"] in ("qty", "again") and _NUMBER.fullmatch(answer) and parse.quantity(answer):
        product = ctx.owned(Product, entry["options"][0][0])
        return service.resolve(ctx, data, product, parse.quantity(answer))
    if entry["check"] == "which" and parse.rule_parse(answer) is None:
        match = match_product(ctx.db, ctx.shop.id, answer)
        if match.product is not None:
            return service.resolve(ctx, data, match.product)
    return None


@action("updates.pick")
def pick(ctx: Ctx, args: list[str]) -> list[Reply]:
    state = ctx.shop.chat_state or {}
    data = (state.get("data") or {}) if state.get("expect") == service.EXPECT else {}
    pending = data.get("pending") or []
    choice = args[0] if args else ""
    allowed = {str(pid) for pid, _ in pending[0]["options"]} if pending else set()
    if not pending or (choice != "skip" and choice not in allowed):
        return [Reply(ctx.t("That question has expired.", "यह सवाल अब पुराना हो गया है।"))]
    product = None if choice == "skip" else ctx.owned(Product, choice)
    return service.resolve(ctx, data, product)
