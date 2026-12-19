"""Telegram update → Inbound, and outbound chat.message payload → sendMessage params."""

import base64
import binascii
import html
import logging
import mimetypes
import re
from dataclasses import dataclass

from app.agent.types import Inbound

log = logging.getLogger(__name__)

CALLBACK_DATA_MAX = 64
TEXT_MAX = 4096
CAPTION_MAX = 1024
PNG_DATA_URI = "data:image/png;base64,"
_TAG = re.compile(r"<[^>]+>")


@dataclass
class Incoming:
    inbound: Inbound
    filename: str | None = None
    file_size: int | None = None
    callback_id: str | None = None


def to_inbound(update: dict) -> Incoming | None:
    """None for updates the agent ignores (edits, groups, stickers, ...)."""
    if callback := update.get("callback_query"):
        chat = ((callback.get("message") or {}).get("chat")) or {}
        if chat.get("type") != "private":
            return None
        inbound = Inbound(
            channel="telegram",
            kind="callback",
            chat_id=str(chat["id"]),
            action=callback.get("data"),
        )
        return Incoming(inbound, callback_id=callback["id"])

    message = update.get("message") or {}
    chat = message.get("chat") or {}
    if chat.get("type") != "private":
        return None
    inbound = Inbound(
        channel="telegram",
        kind="text",
        chat_id=str(chat["id"]),
        text=message.get("text") or message.get("caption"),
        forwarded=bool(message.get("forward_origin") or message.get("forward_date")),
        media_group_id=message.get("media_group_id"),
    )
    incoming = Incoming(inbound)
    if "text" in message:
        inbound.kind = "command" if message["text"].startswith("/") else "text"
    elif voice := message.get("voice"):
        _attach(incoming, "voice", voice, "voice.ogg")
    elif audio := message.get("audio"):
        _attach(incoming, "audio", audio, audio.get("file_name") or _named("audio", audio))
    elif document := message.get("document"):
        kind = "photo" if (document.get("mime_type") or "").startswith("image/") else "document"
        _attach(incoming, kind, document, document.get("file_name") or _named("document", document))
    elif photos := message.get("photo"):
        largest = max(photos, key=lambda p: p.get("width", 0) * p.get("height", 0))
        _attach(incoming, "photo", largest, "photo.jpg")
    elif contact := message.get("contact"):
        inbound.kind = "contact"
        # Only the sender's own contact (request_contact button) proves the number is theirs.
        if contact.get("user_id") and contact["user_id"] == (message.get("from") or {}).get("id"):
            inbound.phone = contact.get("phone_number")
    elif location := message.get("location"):
        inbound.kind = "location"
        inbound.lat, inbound.lng = location.get("latitude"), location.get("longitude")
    else:
        return None
    return incoming


def _attach(incoming: Incoming, kind: str, file: dict, filename: str) -> None:
    incoming.inbound.kind = kind
    incoming.inbound.telegram_file_id = file["file_id"]
    incoming.filename = filename
    incoming.file_size = file.get("file_size")


def _named(stem: str, file: dict) -> str:
    return stem + (mimetypes.guess_extension(file.get("mime_type") or "") or "")


def message_params(chat_id: str, payload: dict, *, html_mode: bool = True) -> dict:
    text = payload.get("text") or ""
    params = {
        "chat_id": chat_id,
        "text": text[:TEXT_MAX],
        "link_preview_options": {"is_disabled": True},
        "reply_markup": reply_markup(payload.get("buttons") or []),
    }
    if html_mode:
        params["parse_mode"] = "HTML"
    return params


def photo_params(chat_id: str, payload: dict) -> dict:
    params = {"chat_id": chat_id, "reply_markup": reply_markup(payload.get("buttons") or [])}
    if text := payload.get("text"):
        params.update(caption=text, parse_mode="HTML")
    return params


def image_bytes(image: str | None) -> bytes | None:
    """PNG bytes from the outbox's data URI, or None."""
    if not (image or "").startswith(PNG_DATA_URI):
        return None
    try:
        return base64.b64decode(image[len(PNG_DATA_URI) :], validate=True)
    except (binascii.Error, ValueError):
        return None


def reply_markup(rows: list[list[dict]]) -> dict:
    """Request buttons → one-time reply keyboard; others → inline keyboard; none → remove keyboard.

    A reply mixing both kinds gets the reply keyboard (Telegram allows one markup per message)."""
    if any(b.get("request") for row in rows for b in row):
        keyboard = [[_keyboard_button(b) for b in row] for row in rows]
        return {"keyboard": keyboard, "one_time_keyboard": True, "resize_keyboard": True}
    inline = []
    for row in rows:
        out = []
        for b in row:
            if b.get("url"):
                out.append({"text": b["text"], "url": b["url"]})
            elif b.get("action") and len(b["action"].encode()) <= CALLBACK_DATA_MAX:
                out.append({"text": b["text"], "callback_data": b["action"]})
            elif b.get("action"):
                log.warning("dropping button %r: callback data over 64 bytes", b["action"][:20])
        if out:
            inline.append(out)
    return {"inline_keyboard": inline} if inline else {"remove_keyboard": True}


def _keyboard_button(button: dict) -> dict:
    out = {"text": button["text"]}
    if button.get("request") == "contact":
        out["request_contact"] = True
    elif button.get("request") == "location":
        out["request_location"] = True
    return out


def is_url_rejected(description: str) -> bool:
    # Live API (2026-12): upi:// gives "inline keyboard button URL '…' is invalid: Unsupported URL
    # protocol"; older servers say BUTTON_URL_INVALID.
    return "BUTTON_URL_INVALID" in description or (
        "button URL" in description and "invalid" in description
    )


def links_as_text(payload: dict) -> dict:
    """URL buttons removed; their links appended to the text as plain (escaped) lines."""
    links = [b for row in payload.get("buttons") or [] for b in row if b.get("url")]
    rows = [[b for b in row if not b.get("url")] for row in payload.get("buttons") or []]
    lines = [f"{html.escape(b['text'])}: {html.escape(b['url'])}" for b in links]
    text = "\n\n".join([payload.get("text") or "", "\n".join(lines)]).strip()
    return {**payload, "text": text, "buttons": [r for r in rows if r]}


def plain_text(payload: dict) -> dict:
    """Fallback when Telegram cannot parse the HTML: tags stripped, entities unescaped."""
    return {**payload, "text": html.unescape(_TAG.sub("", payload.get("text") or ""))}
