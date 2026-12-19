import time
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app import jobs, scheduler, stock
from app.features.forecasting import service
from app.models import Forecast, Job, Product, Sale, Shop, Signal, Vendor

WEEKLY = [0.6, 0.8, 0.9, 1.0, 1.1, 1.6, 2.0]


@pytest.fixture
def paracetamol(make_product, make_sales):
    p = make_product(name="Paracetamol 500mg", category="fever_pain", stock_qty=25)
    make_sales(p, days=90, base=10)
    return p


def test_refresh_job_writes_cache_and_chains_alerts(db, shop, paracetamol, run_jobs, events_of):
    jobs.enqueue(db, shop.id, "forecast.refresh", payload={"product_ids": [paracetamol.id]})
    db.commit()
    run_jobs()
    p = db.get(Product, paracetamol.id)
    assert p.forecast_model == "moving_avg" and p.forecast_wape == 0
    assert p.reorder_point == 30 and p.days_to_stockout == 2.5
    assert p.order_qty == 75 and p.meta["forecast"]["status"] == "order_now"
    rows = db.scalars(select(Forecast).where(Forecast.product_id == p.id)).all()
    assert len(rows) == 42 and rows[0].day == date.today()
    assert events_of("forecast.updated") == [{"product_ids": [p.id], "shop_wape": 0.0}]
    chained = db.scalars(select(Job).where(Job.job_type == "alerts.check")).all()
    assert [j.payload for j in chained] == [{"product_ids": [p.id]}]


def test_refresh_replaces_rows(db, shop, paracetamol):
    service.refresh(db, shop.id)
    db.commit()
    service.refresh(db, shop.id, [paracetamol.id])
    db.commit()
    assert len(db.scalars(select(Forecast)).all()) == 42


def test_signal_raises_its_categories_on_its_dates(db, shop, paracetamol, make_product, make_sales):
    ors = make_product(name="ORS sachets", category="ors_hydration")
    make_sales(ors, days=90, base=10)
    today = date.today()
    db.add(
        Signal(
            shop_id=shop.id,
            day=today,
            kind="news",
            title="Dengue cases rising in Nagpur",
            categories=["fever_pain"],
            multiplier=1.25,
            starts=today + timedelta(days=2),
            ends=today + timedelta(days=4),
        )
    )
    db.commit()
    service.refresh(db, shop.id)
    db.commit()

    def by_day(product):
        q = select(Forecast).where(Forecast.product_id == product.id)
        return {r.day: r for r in db.scalars(q)}

    pcm, plain = by_day(paracetamol), by_day(ors)
    for offset in range(7):
        row = pcm[today + timedelta(days=offset)]
        if 2 <= offset <= 4:
            assert row.likely == 12.5 and row.multiplier == 1.25
            assert row.reasons[0]["text"] == "Dengue cases rising in Nagpur"
        else:
            assert row.likely == 10 and row.reasons == []
        assert plain[today + timedelta(days=offset)].likely == 10
    assert db.get(Product, paracetamol.id).meta["forecast"]["next7"]["likely"] == 77.5


def test_signal_resaved_daily_counts_once(db, shop, paracetamol):
    today = date.today()
    for day in (today - timedelta(days=1), today):
        db.add(
            Signal(
                shop_id=shop.id,
                day=day,
                kind="news",
                title="Dengue cases rising in Nagpur",
                categories=["fever_pain"],
                multiplier=1.3,
                starts=day,
                ends=today + timedelta(days=6),
            )
        )
    db.commit()
    service.refresh(db, shop.id, today=today)
    db.commit()
    row = db.scalars(
        select(Forecast).where(Forecast.product_id == paracetamol.id, Forecast.day == today)
    ).one()
    assert row.multiplier == 1.3 and row.likely == 13
    assert [r["text"] for r in row.reasons] == ["Dengue cases rising in Nagpur"]


def test_today_comes_from_the_shop_timezone(db, shop, monkeypatch):
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 19, 20, 30, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(service, "datetime", Frozen)
    assert service.local_today(shop) == date(2026, 12, 20)  # 02:00 IST, still 19th in UTC
    shop.timezone = "UTC"
    db.commit()
    assert service.load_inputs(db, shop.id).today == date(2026, 12, 19)
    assert service.local_today(None) == date(2026, 12, 20)


def test_signal_multipliers_are_capped(db, shop):
    today = date.today()
    signals = [
        Signal(id=i, day=today, kind="news", title=f"s{i}", categories=["x"], multiplier=m)
        for i, m in enumerate([1.5, 1.5, 9.0])
    ]
    [(mult, reasons)] = service.signal_effects(signals, "x", [today])
    assert mult == 2.0 and [r["multiplier"] for r in reasons] == [1.5, 1.5, 2.0]
    assert service.signal_effects(signals, "y", [today]) == [(1.0, [])]


def test_short_history_uses_category_profile(db, shop, paracetamol, make_product):
    new = make_product(name="Crocin 650", category="fever_pain")
    for i in range(1, 6):
        day = date.today() - timedelta(days=i)
        db.add(Sale(shop_id=shop.id, product_id=new.id, day=day, qty=4, source="demo"))
    db.commit()
    service.refresh(db, shop.id, [new.id])
    db.commit()
    p = db.get(Product, new.id)
    assert p.forecast_model == "category_profile" and p.forecast_wape is None
    assert p.meta["forecast"]["next7"]["likely"] == 28


def test_expiring_stock_shows_in_reorder(client, db, shop, make_product, make_sales):
    p = make_product(name="Cough syrup", category="cold_cough", stock_qty=50)
    make_sales(p, days=60, base=2)
    stock.add_batch(db, p, 50, expiry=date.today() + timedelta(days=6))
    db.commit()
    service.refresh(db, shop.id)
    db.commit()
    [row] = client.get("/api/reorder").json()
    assert (row["expiring_qty"], row["usable_qty"], row["status"]) == (50, 0, "order_now")
    assert row["order_qty"] == 20 and row["days_to_stockout"] == 7


def test_nightly_is_scheduled():
    assert scheduler._DAILY["forecast.nightly"] == (2, 0)
    assert jobs.is_registered("forecast.nightly") and jobs.is_registered("forecast.refresh")


def test_api_shapes(client, db, shop, paracetamol, make_product, make_sales):
    ors = make_product(name="ORS sachets", category="ors_hydration", stock_qty=500, unit_cost=8)
    make_sales(ors, days=90, base=10, weekday_factors=WEEKLY)
    db.add(
        Vendor(shop_id=shop.id, name="Nagpur Pharma", is_supplier=True, categories=["fever_pain"])
    )
    stock.add_batch(db, ors, 12, expiry=date.today() + timedelta(days=20))
    db.commit()
    assert client.get("/api/overview").json()["accuracy_pct"] is None

    resp = client.post("/api/forecasts/refresh")
    assert resp.json()["job_type"] == "forecast.refresh"
    jobs.run_pending()

    ov = client.get("/api/overview").json()
    assert ov["products"] == 2 and ov["stock_value"] == 25 * 10 + 500 * 8
    assert [x["name"] for x in ov["low_stock"]] == ["Paracetamol 500mg"]
    assert ov["expiring_30d"] == {"count": 1, "qty": 12, "value": 96}
    assert 0 < ov["accuracy_pct"] <= 100 and ov["baseline_accuracy_pct"] < ov["accuracy_pct"]
    assert sum(ov["model_mix"].values()) == 2 and ov["last_forecast_at"]

    summary = {r["name"]: r for r in client.get("/api/forecasts/summary").json()}
    assert summary["ORS sachets"]["model"] in ("seasonal_naive", "holt_winters")
    assert set(summary["Paracetamol 500mg"]["next7"]) == {"likely", "low", "high"}
    assert summary["ORS sachets"]["backtest_volume"] > 14 * 5

    detail = client.get(f"/api/forecasts/{ors.id}").json()
    assert detail["product"]["name"] == "ORS sachets"
    assert (len(detail["history"]), len(detail["backtest"]), len(detail["forecast"])) == (
        56,
        14,
        42,
    )
    assert detail["history"][-1]["day"] == (date.today() - timedelta(days=1)).isoformat()
    assert set(detail["forecast"][0]) == {"day", "likely", "low", "high", "multiplier", "reasons"}

    rows = client.get("/api/reorder").json()
    assert [r["status"] for r in rows] == ["order_now", "ok"]

    empty = make_product(name="Aspirin", category="fever_pain", stock_qty=0)
    make_sales(empty, days=30, base=1)
    service.refresh(db, shop.id, [empty.id])
    db.commit()
    first = client.get("/api/reorder").json()[0]
    assert first["name"] == "Aspirin" and first["days_to_stockout"] == 0
    assert rows[0]["supplier"]["name"] == "Nagpur Pharma" and rows[1]["supplier"] is None


def test_api_is_scoped_to_the_shop(client, db, shop, paracetamol):
    other = Shop(name="Other")
    db.add(other)
    db.commit()
    mine = {"X-Shop-Id": str(shop.id)}
    theirs = {"X-Shop-Id": str(other.id)}
    assert client.get(f"/api/forecasts/{paracetamol.id}", headers=mine).status_code == 200
    assert client.get(f"/api/forecasts/{paracetamol.id}", headers=theirs).status_code == 404
    assert client.get("/api/forecasts/999", headers=mine).status_code == 404
    assert client.get("/api/reorder", headers=theirs).json() == []
    assert client.get("/api/overview", headers=theirs).json()["products"] == 0


def test_speed_full_shop_and_small_refresh(db, shop, make_product, make_sales):
    products = []
    for i in range(40):
        p = make_product(name=f"Product {i:02d}", category=["fever_pain", "digestive"][i % 2])
        make_sales(p, days=90, base=5 + i % 7, weekday_factors=WEEKLY)
        products.append(p)
    started = time.perf_counter()
    assert len(service.refresh(db, shop.id)) == 40
    db.commit()
    full = time.perf_counter() - started
    started = time.perf_counter()
    service.refresh(db, shop.id, [p.id for p in products[:3]])
    db.commit()
    small = time.perf_counter() - started
    print(f"refresh 40 products: {full * 1000:.0f} ms, 3 products: {small * 1000:.0f} ms")
    assert full < 5 and small < 0.5
