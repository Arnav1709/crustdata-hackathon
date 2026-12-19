"""Long-poll receiver and bus-driven sender for the Telegram bot (one process per token)."""

import asyncio
import logging
from collections import defaultdict

import httpx
from sqlalchemy import select

from app import db as database
from app import storage
from app.agent import core, outbox
from app.agent.types import Reply
from app.config import settings
from app.events import bus
from app.features import on_startup
from app.features.telegram import mapping
from app.features.telegram.client import Bot
from app.models import KV, Shop

log = logging.getLogger(__name__)

POLL_TIMEOUT_S = 50
OFFSET_KEY = "telegram.offset"
BOT_API_FILE_LIMIT = 20 * 1024 * 1024  # getFile refuses bigger files
FILE_KINDS = {"voice", "audio", "document", "photo"}

APOLOGY = f"{core.APOLOGY[1]}\n{core.APOLOGY[0]}"

status: dict = {"bot_username": None}


def load_offset() -> int | None:
    with database.session() as db:
        row = db.get(KV, OFFSET_KEY)
        return row.value if row else None


def save_offset(offset: int) -> None:
    with database.write_session() as db:
        db.merge(KV(key=OFFSET_KEY, value=offset))
        db.commit()


def chat_id_for(shop_id: int) -> str | None:
    with database.session() as db:
        return db.scalar(select(Shop.telegram_chat_id).where(Shop.id == shop_id))


def file_failed(chat_id: str) -> None:
    with database.write_session() as db:
        shop = db.scalar(select(Shop).where(Shop.telegram_chat_id == chat_id))
        if shop is None:
            log.warning("telegram file download failed for an unknown chat")
            return
        en = "I couldn't download that file (20 MB max). Please send it again."
        hi = "वह फ़ाइल डाउनलोड नहीं हो पाई (20 MB तक)। कृपया फिर से भेजें।"
        outbox.deliver(db, shop, [Reply(hi if shop.language == "hi" else en)], channel="telegram")
        db.commit()


class Runner:
    def __init__(self, bot: Bot):
        self.bot = bot
        self._chat_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._send_locks: defaultdict[object, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._tasks: set[asyncio.Task] = set()

    def spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def poll_forever(self) -> None:
        offset = await asyncio.to_thread(load_offset)
        backoff = 1.0
        while True:
            params = {"timeout": POLL_TIMEOUT_S, "allowed_updates": ["message", "callback_query"]}
            if offset is not None:
                params["offset"] = offset
            res = await self.bot.call("getUpdates", params, timeout=POLL_TIMEOUT_S + 10)
            if not res.get("ok"):
                if res.get("error_code") == 401:
                    log.error("telegram token rejected; polling stopped")
                    return
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)
                continue
            backoff = 1.0
            updates = res.get("result") or []
            if not updates:
                continue
            offset = max(u["update_id"] for u in updates) + 1
            try:
                await asyncio.to_thread(save_offset, offset)
            except Exception:
                log.exception("could not persist telegram offset")
            self.dispatch(updates)

    def dispatch(self, updates: list[dict]) -> None:
        """One task per update; tasks take the chat lock first, so each chat stays in order."""
        for update in updates:
            try:
                incoming = mapping.to_inbound(update)
            except (KeyError, TypeError, AttributeError):
                log.warning("unreadable telegram update %s", update.get("update_id"))
                continue
            if incoming is not None:
                self.spawn(self.process(incoming))

    async def process(self, incoming: mapping.Incoming) -> None:
        inbound = incoming.inbound
        if incoming.callback_id:
            self.spawn(
                self.bot.call("answerCallbackQuery", {"callback_query_id": incoming.callback_id})
            )
        else:
            self.spawn(
                self.bot.call("sendChatAction", {"chat_id": inbound.chat_id, "action": "typing"})
            )
        download = self.spawn(self.download(incoming)) if inbound.kind in FILE_KINDS else None
        async with self._chat_locks[inbound.chat_id]:
            try:
                if download is not None:
                    inbound.file = await download
                    if inbound.file is None:
                        await asyncio.to_thread(file_failed, inbound.chat_id)
                        return
                await asyncio.to_thread(core.handle, inbound)
            except Exception:
                log.exception("telegram update failed (%s)", inbound.kind)
                self.spawn(self.send_message(inbound.chat_id, {"text": APOLOGY, "buttons": []}))

    async def download(self, incoming: mapping.Incoming) -> storage.StoredFile | None:
        limit = min(settings.MAX_UPLOAD_MB * 1024 * 1024, BOT_API_FILE_LIMIT)
        if (incoming.file_size or 0) > limit:
            return None
        data = await self.bot.download(incoming.inbound.telegram_file_id, max_bytes=limit)
        if not data:
            return None
        return await asyncio.to_thread(storage.save_upload, data, incoming.filename or "file")

    async def send_forever(self) -> None:
        queue = bus.subscribe(None)
        try:
            while True:
                event = await queue.get()
                payload = event.get("payload") or {}
                if (
                    event.get("type") == "chat.message"
                    and payload.get("direction") == "out"
                    and payload.get("channel") == "telegram"
                ):
                    self.spawn(self.send(event))
        finally:
            bus.unsubscribe(queue)

    async def send(self, event: dict) -> None:
        payload = event["payload"]
        key = event.get("shop_id") or payload.get("chat_id")
        async with self._send_locks[key]:
            chat_id = payload.get("chat_id")
            if not chat_id and event.get("shop_id"):
                chat_id = await asyncio.to_thread(chat_id_for, event["shop_id"])
            if chat_id and payload.get("image"):
                await self.send_photo(chat_id, payload)
            elif chat_id:
                await self.send_message(chat_id, payload)

    async def send_photo(self, chat_id: str, payload: dict) -> dict:
        """Text over the caption limit, or any photo failure, goes out as a normal message."""
        photo = mapping.image_bytes(payload.get("image"))
        fits = len(payload.get("text") or "") <= mapping.CAPTION_MAX
        if photo is None:
            return await self.send_message(chat_id, payload)
        files = {"photo": ("chart.png", photo, "image/png")}
        first = payload if fits else {"text": "", "buttons": []}
        res = await self.bot.call("sendPhoto", mapping.photo_params(chat_id, first), files=files)
        if not res.get("ok") and mapping.is_url_rejected(str(res.get("description") or "")):
            first = mapping.links_as_text(first)
            params = mapping.photo_params(chat_id, first)
            res = await self.bot.call("sendPhoto", params, files=files)
        if fits and res.get("ok"):
            return res
        return await self.send_message(chat_id, payload)

    async def send_message(self, chat_id: str, payload: dict) -> dict:
        res = await self.bot.call("sendMessage", mapping.message_params(chat_id, payload))
        description = str(res.get("description") or "")
        if not res.get("ok") and mapping.is_url_rejected(description):
            payload = mapping.links_as_text(payload)
            res = await self.bot.call("sendMessage", mapping.message_params(chat_id, payload))
            description = str(res.get("description") or "")
        if not res.get("ok") and "can't parse entities" in description:
            params = mapping.message_params(chat_id, mapping.plain_text(payload), html_mode=False)
            res = await self.bot.call("sendMessage", params)
        return res

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


async def bot_username(bot: Bot) -> str | None:
    """Cached after the first success; one 3 s attempt otherwise (no 429 wait)."""
    if status["bot_username"] is None:
        res = await bot.call("getMe", timeout=3.0, attempts=1)
        status["bot_username"] = (res.get("result") or {}).get("username")
    return status["bot_username"]


@on_startup
async def run_bot() -> None:
    if not settings.TELEGRAM_BOT_TOKEN:
        return
    async with httpx.AsyncClient(limits=httpx.Limits(max_keepalive_connections=20)) as http:
        runner = Runner(Bot(settings.TELEGRAM_BOT_TOKEN, http))
        await bot_username(runner.bot)
        try:
            await asyncio.gather(runner.send_forever(), runner.poll_forever())
        finally:
            await runner.close()
