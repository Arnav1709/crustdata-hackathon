import time
from dataclasses import dataclass, field
from typing import Literal, TypeVar

from sqlalchemy.orm import Session

from app import jobs
from app.models import Job, Shop
from app.storage import StoredFile

T = TypeVar("T")

Channel = Literal["telegram", "web"]
Kind = Literal[
    "command", "text", "voice", "audio", "document", "photo", "callback", "contact", "location"
]


class NotFound(Exception):
    """Row missing or owned by another shop; core replies "That item isn't available."."""


@dataclass
class Button:
    text: str
    action: str | None = None
    url: str | None = None
    request: Literal["contact", "location"] | None = None


@dataclass
class Reply:
    text: str
    buttons: list[list[Button]] = field(default_factory=list)  # rows of buttons
    image: bytes | None = None  # PNG; sent as a photo with `text` as its caption


@dataclass
class Inbound:
    channel: Channel
    kind: Kind
    shop_id: int | None = None
    chat_id: str | None = None
    text: str | None = None  # text, caption or command line; voice handlers set the transcript here
    action: str | None = None
    file: StoredFile | None = None
    telegram_file_id: str | None = None
    phone: str | None = None
    lat: float | None = None
    lng: float | None = None
    forwarded: bool = False
    media_group_id: str | None = None
    started: float = field(default_factory=time.perf_counter)  # latency origin

    @property
    def command(self) -> str:
        """'/start' for '/start@Bot demo'; '' when not a command."""
        if self.kind != "command" or not (self.text or "").split():
            return ""
        return self.text.split()[0].split("@")[0].lower()


@dataclass
class Ctx:
    db: Session
    shop: Shop
    inbound: Inbound
    timings: dict[str, float] = field(default_factory=dict)

    def t(self, en: str, hi: str) -> str:
        return hi if self.shop.language == "hi" else en

    def expect(self, name: str, data: dict | None = None) -> None:
        self.shop.chat_state = {"expect": name, "data": data or {}}

    def clear_expect(self) -> None:
        self.shop.chat_state = {}

    def owned(self, model: type[T], id: int | str) -> T:
        try:
            row = self.db.get(model, int(id))
        except (TypeError, ValueError):
            row = None
        if row is None or getattr(row, "shop_id", None) != self.shop.id:
            raise NotFound(f"{model.__name__} {id}")
        return row

    def enqueue(self, job_type: str, key: str | None = None, payload: dict | None = None) -> Job:
        payload = {**(payload or {}), "channel": self.inbound.channel}
        return jobs.enqueue(self.db, self.shop.id, job_type, key=key, payload=payload)
