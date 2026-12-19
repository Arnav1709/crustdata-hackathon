from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.agent import core
from app.agent.types import Inbound
from app.api.deps import current_shop, get_db
from app.config import settings
from app.models import Event, Shop

router = APIRouter(prefix="/api/chat", tags=["chat"])


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ActionIn(BaseModel):
    action: str = Field(min_length=1, max_length=64)


class MessagesOut(BaseModel):
    messages: list[dict]


def _kind_for(stored: storage.StoredFile, as_voice: bool) -> str:
    if as_voice:
        return "voice"
    if stored.mime.startswith("image/"):
        return "photo"
    if stored.mime.startswith("audio/"):
        return "audio"
    return "document"


def handle_upload(
    shop: Shop,
    data: bytes,
    filename: str,
    *,
    caption: str | None = None,
    as_voice: bool = False,
) -> list[dict]:
    """Stores the file and runs it through the agent as a web message (reused by the demo)."""
    stored = storage.save_upload(data, filename)
    inbound = Inbound(
        channel="web", kind=_kind_for(stored, as_voice), shop_id=shop.id, text=caption, file=stored
    )
    return core.handle(inbound)


@router.get("/messages")
def list_messages(
    limit: int = Query(100, ge=1, le=500),
    shop: Shop = Depends(current_shop),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Oldest first (the last `limit` messages)."""
    rows = db.scalars(
        select(Event)
        .where(Event.shop_id == shop.id, Event.type == "chat.message")
        .order_by(Event.id.desc())
        .limit(limit)
    )
    return [e.to_dict() for e in reversed(list(rows))]


@router.post("/messages", response_model=MessagesOut)
def post_message(body: MessageIn, shop: Shop = Depends(current_shop)):
    text = body.text.strip()
    kind = "command" if text.startswith("/") else "text"
    return {"messages": core.handle(Inbound(channel="web", kind=kind, shop_id=shop.id, text=text))}


@router.post("/upload", response_model=MessagesOut)
def upload(
    file: UploadFile = File(...),
    caption: str | None = Form(None),
    as_voice: bool = Form(False),
    shop: Shop = Depends(current_shop),
):
    limit = settings.MAX_UPLOAD_MB * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"file larger than {settings.MAX_UPLOAD_MB} MB")
    if not data:
        raise HTTPException(400, "empty file")
    return {
        "messages": handle_upload(
            shop, data, file.filename or "upload", caption=caption, as_voice=as_voice
        )
    }


@router.post("/action", response_model=MessagesOut)
def post_action(body: ActionIn, shop: Shop = Depends(current_shop)):
    inbound = Inbound(channel="web", kind="callback", shop_id=shop.id, action=body.action)
    return {"messages": core.handle(inbound)}
