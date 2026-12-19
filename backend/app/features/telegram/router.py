import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import current_shop
from app.config import settings
from app.features.telegram.client import Bot
from app.features.telegram.runner import bot_username, status
from app.models import Shop

router = APIRouter(prefix="/api/telegram", tags=["telegram"])


class StatusOut(BaseModel):
    enabled: bool
    bot_username: str | None
    linked: bool


@router.get("/status", response_model=StatusOut)
async def telegram_status(shop: Shop = Depends(current_shop)):
    username = status["bot_username"] if settings.TELEGRAM_BOT_TOKEN else None
    if settings.TELEGRAM_BOT_TOKEN and username is None:
        async with httpx.AsyncClient() as http:
            username = await bot_username(Bot(settings.TELEGRAM_BOT_TOKEN, http))
    return StatusOut(
        enabled=bool(settings.TELEGRAM_BOT_TOKEN),
        bot_username=username,
        linked=bool(shop.telegram_chat_id),
    )
