import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from html import escape
from pathlib import Path

from app import db as database
from app import llm
from app.agent.registry import action, expect, handler
from app.agent.types import Ctx, Reply
from app.config import settings
from app.features.updates import orders, parse, service
from app.matching import match_product
from app.models import Product, Shop

log = logging.getLogger(__name__)

DEADLINE_S = 4.5  # reply budget from message receipt
LLM_RESERVE_S = 0.8  # kept back from STT so the parse still fits
STT_RETRY_MODEL = "whisper-large-v3"  # its own Groq quota when turbo is rate-limited
# Abandoned calls (e.g. chat_json's slow Gemini fallback) finish here after the deadline.
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="updates-net")
# Groq rejects other extensions; Telegram names voice notes *.oga.
STT_SUFFIXES = {".flac", ".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".ogg", ".opus", ".wav", ".webm"}
SKIP_WORDS = {"skip", "chhodo", "chodo", "nahi", "no", "cancel", "छोड़ो", "छोड़ें", "नहीं"}
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def _left(ctx: Ctx) -> float:
    return DEADLINE_S - (time.perf_counter() - ctx.inbound.started)


def _within(ctx: Ctx, reserve: float, fn, *args, **kwargs):
    """fn(*args) in the pool; None when it would end past the deadline minus `reserve`."""
    budget = _left(ctx) - reserve
    if budget < 0.2:
        return None
    try:
        return _POOL.submit(fn, *args, **kwargs).result(timeout=budget)
    except TimeoutError:
        log.warning("%s missed the reply deadline", getattr(fn, "__name__", "call"))
        return None


def _stt_name(filename: str | None) -> str:
    path = Path(filename or "voice.ogg")
    return path.name if path.suffix.lower() in STT_SUFFIXES else f"{path.stem or 'voice'}.ogg"


def _transcribe(ctx: Ctx, audio: bytes, filename: str) -> str | None:
    timeout = max(0.5, min(3.0, _left(ctx) - LLM_RESERVE_S))
    text = _within(
        ctx, LLM_RESERVE_S, llm.transcribe, audio, filename, language="hi", timeout=timeout
    )
    if not text and settings.GROQ_API_KEY:
        timeout = max(0.5, _left(ctx) - LLM_RESERVE_S)
        kw = {"language": "hi", "timeout": timeout, "model": STT_RETRY_MODEL}
        text = _within(ctx, LLM_RESERVE_S, llm.transcribe, audio, filename, **kw)
    return text


def _llm_parse(ctx: Ctx, text: str, catalog: list[str]) -> dict | None:
    timeout = max(0.3, min(parse.LLM_TIMEOUT, _left(ctx) - 0.2))
    parsed = _within(ctx, 0.1, parse.llm_parse, text, catalog, ctx.shop.shop_type, timeout)
    if parsed:
        parsed["heard"] = text  # LLM items must be grounded in this before they are written
    return parsed


def _catalog(shop: Shop) -> list[str]:
    with database.session() as db:  # plain read session: no write lock while STT/LLM run
        return service.catalog(db, shop)


def _apply(ctx: Ctx, parsed: dict, source: str) -> list[Reply]:
    started = time.perf_counter()
    if parsed["intent"] in parse.ORDER_INTENTS:
        replies = orders.handle(ctx, parsed["intent"], parsed.get("vendor_name"))
    elif parsed["intent"] == "question":
        replies = service.answer(ctx, parsed["question"], source)
    else:
        replies = service.handle_update(ctx, parsed["items"], source, parsed.get("heard"))
    ctx.timings["db"] = _ms(started)
    return replies


@handler(name="updates.voice", kinds={"voice", "audio"}, priority=40)
def voice(ctx: Ctx) -> list[Reply] | None:
    stored = ctx.inbound.file
    if stored is None:
        return None
    ctx.db.commit()
    catalog = _catalog(ctx.shop)
    started = time.perf_counter()
    transcript = _transcribe(ctx, stored.path.read_bytes(), _stt_name(stored.filename))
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
    if parse.is_help(transcript):
        return None
    parsed = parse.order_intent(transcript)  # rule-detected order commands skip the LLM
    if parsed is None:
        started = time.perf_counter()
        parsed = _llm_parse(ctx, transcript, catalog) or parse.rule_parse(transcript)
        ctx.timings["llm"] = _ms(started)
    ctx.db.expire_all()  # rows loaded before the network calls may be stale now
    replies = _apply(ctx, parsed, "voice") if parsed and parsed["intent"] != "other" else None
    if replies is None:
        heard = escape(transcript)
        return [
            Reply(
                ctx.t(
                    f"I heard “{heard}” but couldn't tell what to update. "
                    "Please type it, e.g. “PCM 12 bika” or “ORS ka kitna stock hai?”.",
                    f"मैंने सुना “{heard}”, पर समझ नहीं आया क्या बदलना है। "
                    "कृपया लिखकर भेजें, जैसे “PCM 12 बिका” या “ORS का कितना स्टॉक है?”",
                )
            )
        ]
    return replies


@handler(name="updates.text", kinds={"text"}, priority=50)
def text(ctx: Ctx) -> list[Reply] | None:
    parsed = parse.rule_parse(ctx.inbound.text)
    if parsed is None:
        ctx.db.commit()
        catalog = _catalog(ctx.shop)
        if not catalog:
            return None
        started = time.perf_counter()
        parsed = _llm_parse(ctx, ctx.inbound.text or "", catalog)
        ctx.timings["llm"] = _ms(started)
        ctx.db.expire_all()
    if parsed is None or parsed["intent"] == "other":
        return None  # help fallback answers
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
    if (
        entry["check"] in ("qty", "again", "heard")
        and _NUMBER.fullmatch(answer)
        and parse.quantity(answer)
    ):
        product = ctx.owned(Product, entry["options"][0][0])
        return service.resolve(ctx, data, product, parse.quantity(answer))
    if entry["check"] == "which" and parse.rule_parse(answer) is None:
        match = match_product(ctx.db, ctx.shop.id, answer)
        if match.product is not None:
            return service.resolve(ctx, data, match.product)
    return None


@action("updates.pick")
def pick(ctx: Ctx, args: list[str]) -> list[Reply]:
    """updates.pick:<question id>:<product id|skip>; a button of an older question is expired."""
    state = ctx.shop.chat_state or {}
    data = (state.get("data") or {}) if state.get("expect") == service.EXPECT else {}
    pending = data.get("pending") or []
    qid, choice = (args + ["", ""])[:2]
    allowed = {str(pid) for pid, _ in pending[0]["options"]} | {"skip"} if pending else set()
    if not pending or qid != pending[0].get("id") or choice not in allowed:
        return [Reply(ctx.t("That question has expired.", "यह सवाल अब पुराना हो गया है।"))]
    product = None if choice == "skip" else ctx.owned(Product, choice)
    return service.resolve(ctx, data, product)


@action("updates.order")
def order(ctx: Ctx, args: list[str]) -> list[Reply]:
    """updates.order:<question id>:<vendor id|yes|no>; a button of an older question is expired."""
    state = ctx.shop.chat_state or {}
    data = (state.get("data") or {}) if state.get("expect") == orders.EXPECT else {}
    qid, choice = (args + ["", ""])[:2]
    if not data or qid != data.get("id"):
        return [Reply(ctx.t("That question has expired.", "यह सवाल अब पुराना हो गया है।"))]
    return orders.answer(ctx, data, choice)
