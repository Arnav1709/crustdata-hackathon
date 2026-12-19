"""Shared fixtures: blank-key settings, a fresh SQLite file and no network for every test."""

from datetime import date, timedelta

import pytest
import respx
from sqlalchemy import select

from app import db as database
from app import jobs, llm, scheduler, stock
from app.agent import core, registry
from app.agent.types import Inbound
from app.config import Settings, settings
from app.events import bus
from app.features import _STARTUP, load_features
from app.models import Event, Sale, Shop

load_features()

SECRET_FIELDS = [name for name in Settings.model_fields if name.endswith(("_KEY", "_TOKEN"))] + [
    "WHATSAPP_PHONE_ID",
    "WHATSAPP_APP_SECRET",
    "DEMO_LINK_CODE",
]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def settings_env(tmp_path, monkeypatch):
    """tmp DATA_DIR, every key blank (even with a real .env), no background work, no demo mode."""
    for name in SECRET_FIELDS:
        monkeypatch.setattr(settings, name, "")
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(settings, "DATABASE_URL", "")
    monkeypatch.setattr(settings, "ENABLE_BACKGROUND", False)
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "DEMO_NEWS", "")
    database.dispose_engine()
    database.init_db()
    yield settings
    database.dispose_engine()
    bus.bind_loop(None)
    bus._subs.clear()


@pytest.fixture(autouse=True)
def _restore_registries():
    """Handlers, jobs and daily schedules registered inside a test do not leak into the next."""
    saved = (
        list(registry._HANDLERS),
        dict(registry._ACTIONS),
        dict(registry._EXPECTS),
        dict(jobs._REGISTRY),
        dict(scheduler._DAILY),
        list(_STARTUP),
    )
    yield
    registry._HANDLERS[:] = saved[0]
    for target, value in zip(
        (registry._ACTIONS, registry._EXPECTS, jobs._REGISTRY, scheduler._DAILY),
        saved[1:5],
        strict=True,
    ):
        target.clear()
        target.update(value)
    _STARTUP[:] = saved[5]


@pytest.fixture(autouse=True)
def no_network():
    """respx router; any request without a matching route fails the test."""
    with respx.mock(assert_all_called=False, assert_all_mocked=True) as router:
        yield router


@pytest.fixture
def respx_mock(no_network):
    return no_network


@pytest.fixture
def db():
    with database.session() as session:
        yield session


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


class FakeLLM:
    """Scripted llm.*: append results to the *_results lists (callables get the call args)."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.chat_results: list = []
        self.vision_results: list = []
        self.transcribe_results: list = []
        self.stt_models: list = []

    def _next(self, results: list, *args, **kwargs):
        if not results:
            return None
        value = results.pop(0)
        return value(*args, **kwargs) if callable(value) else value

    def chat_json(self, system, user, *, timeout=3.0):
        self.calls.append(("chat_json", system, user))
        return self._next(self.chat_results, system, user)

    def vision_json(self, prompt, image, mime, *, timeout=25.0):
        self.calls.append(("vision_json", prompt, mime))
        return self._next(self.vision_results, prompt, image, mime)

    def transcribe(self, audio, filename, *, language="hi", prompt=None, timeout=4.0, model=None):
        self.calls.append(("transcribe", filename, language, prompt))
        self.stt_models.append(model)
        return self._next(self.transcribe_results, audio, filename)


@pytest.fixture
def fake_llm(monkeypatch):
    fake = FakeLLM()
    for name in ("chat_json", "vision_json", "transcribe"):
        monkeypatch.setattr(llm, name, getattr(fake, name))
    return fake


@pytest.fixture
def shop(db):
    s = Shop(
        name="Priya Test Pharmacy",
        shop_type="pharmacy",
        phone="+919800000001",
        city="Nagpur",
        lat=21.1458,
        lng=79.0882,
        language="hi",
        onboarding_step="done",
    )
    db.add(s)
    db.commit()
    return s


@pytest.fixture
def make_product(db, shop):
    def make(**kw):
        shop_id = kw.pop("shop_id", shop.id)
        fields = {
            "name": "Paracetamol 500mg",
            "category": "fever_pain",
            "unit": "strip",
            "stock_qty": 50,
            "unit_cost": 10.0,
            "sell_price": 15.0,
            **kw,
        }
        product = stock.create_product(db, shop_id, **fields)
        db.commit()
        return product

    return make


@pytest.fixture
def make_sales(db):
    """Daily sales for the `days` days before today: base × weekday factor (Mon=0)."""

    def make(product, days=90, base=10, weekday_factors=None):
        factors = weekday_factors or [1] * 7
        today = date.today()
        rows = []
        for i in range(days, 0, -1):
            day = today - timedelta(days=i)
            qty = round(base * factors[day.weekday()])
            rows.append(
                Sale(
                    shop_id=product.shop_id, product_id=product.id, day=day, qty=qty, source="demo"
                )
            )
        db.add_all(rows)
        db.commit()
        return rows

    return make


def _fresh(session):
    """End the test session's read snapshot (WAL) and reload rows written by other sessions."""
    session.commit()
    session.expire_all()


@pytest.fixture
def events_of(db):
    """Payloads of committed events of one type, oldest first."""

    def get(type_: str) -> list[dict]:
        _fresh(db)
        return [
            e.payload
            for e in db.scalars(select(Event).where(Event.type == type_).order_by(Event.id))
        ]

    return get


@pytest.fixture
def run_jobs(db):
    def run(max_rounds: int = 20) -> int:
        count = jobs.run_pending(max_rounds)
        _fresh(db)
        return count

    return run


@pytest.fixture
def inbound(shop):
    """inbound("text", text="hi"); defaults to the web channel and the `shop` fixture."""

    def make(kind, **kw):
        kw.setdefault("channel", "web")
        if kw["channel"] == "web":
            kw.setdefault("shop_id", shop.id)
        return Inbound(kind=kind, **kw)

    return make


@pytest.fixture
def chat(db):
    def send(message: Inbound) -> list[dict]:
        result = core.handle(message)
        _fresh(db)
        return result

    return send
