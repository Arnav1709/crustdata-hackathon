from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    TELEGRAM_BOT_TOKEN: str = ""
    GROQ_API_KEY: str = ""
    GEMINI_API_KEY: str = ""
    SARVAM_API_KEY: str = ""
    CRUSTDATA_API_KEY: str = ""
    WHATSAPP_TOKEN: str = ""
    WHATSAPP_PHONE_ID: str = ""
    WHATSAPP_VERIFY_TOKEN: str = ""
    WHATSAPP_APP_SECRET: str = ""

    DATA_DIR: Path = REPO_ROOT / "data"
    DATABASE_URL: str = ""  # empty = sqlite:///<DATA_DIR>/app.db

    DEMO_MODE: bool = False
    DEMO_NEWS: str = ""  # "fixture": signals use the demo news file instead of Crustdata
    DEMO_LINK_CODE: str = ""  # `/start demo-<code>` moves the demo shop to another Telegram chat
    DEMO_UPI_VPA: str = "9798464041@upi"  # payee of every demo pay page
    DEMO_VENDOR_PHONE: str = ""  # real WhatsApp number for demo vendor Mahesh Traders; empty = fake
    TIMEZONE: str = "Asia/Kolkata"
    SIGNALS_HOUR: int = 6
    MORNING_SUMMARY_HOUR: int = 8
    NIGHTLY_FORECAST_HOUR: int = 2
    JOB_WORKERS: int = 4
    ENABLE_BACKGROUND: bool = True

    GROQ_STT_MODEL: str = "whisper-large-v3-turbo"
    GROQ_LLM_MODEL: str = "qwen/qwen3.8-27b"
    # Older models 404 for new keys; 3.5 models work only via the Interactions API.
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    CRUSTDATA_BASE_URL: str = "https://api.crustdata.com"
    CRUSTDATA_API_VERSION: str = "2025-11-01"

    CORS_ORIGINS: list[str] = ["http://localhost:5173", "http://localhost:8080"]
    PUBLIC_DASHBOARD_URL: str = "http://localhost:5173"
    PUBLIC_BASE_URL: str = "http://localhost:5173"  # every website/pay link the bot sends
    MAX_UPLOAD_MB: int = 20

    @property
    def database_url(self) -> str:
        return self.DATABASE_URL or f"sqlite:///{self.DATA_DIR / 'app.db'}"


settings = Settings()
