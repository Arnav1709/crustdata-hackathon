import asyncio
import base64
import time
from datetime import date
from pathlib import Path

import pytest

from app.config import settings
from app.events import bus
from app.features.forecasting import chart, first_forecast, service
from app.models import Event, Shop

PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def forecasted(db, shop, make_product, make_sales):
    """Five products with 90 days of sales and a fresh forecast; Paracetamol runs out first."""
    for i, (name, stock_qty) in enumerate(
        [("Paracetamol 500mg", 25), ("ORS", 400), ("Dolo 650", 90), ("Eno", 60), ("Vicks", 300)]
    ):
        make_sales(make_product(name=name, stock_qty=stock_qty), days=90, base=10 - i)
    service.refresh(db, shop.id)
    db.commit()
    return shop


@pytest.mark.parametrize(
    ("stock", "daily", "day"),
    [(25, [10] * 14, 2), (30, [10] * 14, 2), (0, [10] * 14, 0), (500, [10] * 14, None)],
)
def test_runout_day(stock, daily, day):
    assert chart.runout_day(stock, daily) == day


def test_lines_rank_by_demand_with_runout(db, forecasted):
    rows = chart.lines(db, forecasted)
    assert [r.name for r in rows] == ["Paracetamol 500mg", "ORS", "Dolo 650", "Eno", "Vicks"]
    assert rows[0].runout == 2 and rows[1].runout is None and len(rows[0].daily) == chart.DAYS


def test_chart_endpoint_returns_png_quickly(client, forecasted):
    client.get("/api/forecasts/chart.png", params={"shop_id": forecasted.id})  # warm fonts
    started = time.perf_counter()
    res = client.get("/api/forecasts/chart.png", params={"shop_id": forecasted.id})
    ms = (time.perf_counter() - started) * 1000
    print(f"chart.png: {ms:.0f} ms, {len(res.content) // 1024} KB")
    assert res.status_code == 200 and res.headers["content-type"] == "image/png"
    assert res.content.startswith(PNG) and ms < 300


@pytest.mark.parametrize(
    ("language", "hindi", "expected"),
    [
        ("hi", True, ["अगले 14 दिन", "2 दिन में खत्म", "25 strip स्टॉक में · बिकता ~10/दिन", "आज"]),
        ("en", True, ["Next 14 days", "Out in 2 days", "25 strip in stock · sells ~10/day"]),
        ("hi", False, ["Next 14 days", "Out in 2 days", "Today"]),  # no Raqm: English
    ],
)
def test_chart_labels_follow_shop_language(monkeypatch, language, hindi, expected):
    monkeypatch.setattr(chart, "HINDI", hindi)
    drawn = []
    draw = chart._Canvas.text
    monkeypatch.setattr(
        chart._Canvas,
        "text",
        lambda c, xy, text, **kw: drawn.append(text) or draw(c, xy, text, **kw),
    )
    row = chart.Line(1, "Paracetamol 500mg", "strip", 25, [10.0] * 14, 2)
    shop = Shop(name="Priya Medical Store", language=language)
    started = time.perf_counter()
    png = chart.render(shop, [row], today=date(2026, 12, 19))
    assert png.startswith(PNG) and (time.perf_counter() - started) * 1000 < 300
    assert set(expected) <= set(drawn) and "Paracetamol 500mg" in drawn


def test_runs_split_devanagari_from_latin():
    runs = chart._runs("25 strip स्टॉक में · ~10/दिन", 26, False)
    assert [r for r, _ in runs] == ["25 strip ", "स्टॉक में ", "· ~10/", "दिन"]
    fonts = [Path(f.path).name for _, f in runs]
    assert fonts == ["Vera.ttf", "NotoSansDevanagari-Regular.ttf", "Vera.ttf", fonts[1]]


def test_chart_without_forecasts_is_still_a_png(client, shop):
    res = client.get("/api/forecasts/chart.png", params={"shop_id": shop.id})
    assert res.status_code == 200 and res.content.startswith(PNG)


def test_first_forecast_sent_once_after_onboarding(db, forecasted, monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://stocksense.example/")
    shop = forecasted
    shop.onboarding_step = "sales"
    shop.meta = {"alerts_enabled": False, "forecast_graph": "pending"}
    db.commit()
    assert first_forecast.send_if_pending(shop.id) is False  # sales not confirmed yet
    shop.onboarding_step = "done"
    db.commit()
    assert first_forecast.send_if_pending(shop.id) is True
    assert first_forecast.send_if_pending(shop.id) is False
    db.expire_all()
    assert db.get(Shop, shop.id).meta == {"alerts_enabled": False, "forecast_graph": "sent"}
    sent = [e.payload for e in db.query(Event).filter_by(shop_id=shop.id, type="chat.message")]
    assert len(sent) == 1
    msg = sent[0]
    assert msg["kind"] == "image" and msg["image"].startswith("data:image/png;base64,")
    assert base64.b64decode(msg["image"].split(",", 1)[1]).startswith(PNG)
    assert msg["text"].splitlines()[0] == "📈 <b>अगले 14 दिन का अनुमान तैयार है।</b>"
    assert "Paracetamol 500mg (2 दिन में)" in msg["text"] and len(msg["text"].splitlines()) == 3
    assert msg["buttons"] == [
        [
            {
                "text": "📊 पूरा अनुमान देखें",
                "url": f"https://stocksense.example/forecasts?shop={shop.id}",
            }
        ]
    ]


def test_shops_never_onboarded_here_get_no_graph(db, forecasted):
    assert forecasted.onboarding_step == "done" and not forecasted.meta
    assert first_forecast.send_if_pending(forecasted.id) is False


@pytest.mark.anyio
async def test_forecast_updated_event_triggers_the_graph(db, forecasted):
    forecasted.meta = {"forecast_graph": "pending"}
    db.commit()
    bus.bind_loop(asyncio.get_running_loop())
    watcher = asyncio.create_task(first_forecast.watch_forecasts())
    await asyncio.sleep(0)
    service.refresh(db, forecasted.id)  # emits forecast.updated, as the refresh job does
    db.commit()
    for _ in range(200):
        await asyncio.sleep(0.01)
        db.commit()
        db.expire_all()
        if db.get(Shop, forecasted.id).meta["forecast_graph"] == "sent":
            break
    watcher.cancel()
    images = db.query(Event).filter_by(shop_id=forecasted.id, type="chat.message").all()
    assert [e.payload["kind"] for e in images] == ["image"]
