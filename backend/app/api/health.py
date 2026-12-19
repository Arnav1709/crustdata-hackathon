from fastapi import APIRouter

from app.config import settings

router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("")
def health() -> dict:
    return {
        "ok": True,
        "demo_mode": settings.DEMO_MODE,
        "integrations": {
            "telegram": bool(settings.TELEGRAM_BOT_TOKEN),
            "groq": bool(settings.GROQ_API_KEY),
            "gemini": bool(settings.GEMINI_API_KEY),
            "sarvam": bool(settings.SARVAM_API_KEY),
            "crustdata": bool(settings.CRUSTDATA_API_KEY),
            "whatsapp": bool(settings.WHATSAPP_TOKEN and settings.WHATSAPP_PHONE_ID),
        },
    }
