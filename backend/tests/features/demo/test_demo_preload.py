import time
from datetime import date, timedelta

from sqlalchemy import func, select

from app import matching, stock
from app.features.demo import catalog
from app.features.demo.files import REGISTER
from app.features.demo.preload import counts, demo_shop, preload
from app.models import Event, Job, Product, ProductBatch, Sale, Shop, Vendor


def _preload(db, **kw):
    shop = preload(db, **kw)
    db.commit()
    return shop


def _days_to_stockout(db, product, today):
    """T4's walk: a weekday-shaped forecast, day 0 netted by what was already sold today."""

    def sold(*where):
        return db.scalar(select(func.sum(Sale.qty)).where(Sale.product_id == product.id, *where))

    daily = sold(Sale.day >= today - timedelta(days=14), Sale.day < today) / 14
    daily *= catalog.signal_multiplier(product.category)
    left, sold_today = product.stock_qty, sold(Sale.day == today) or 0
    for i in range(60):
        need = daily * catalog.WEEKDAY[(today + timedelta(days=i)).weekday()]
        if i == 0:
            need = max(0.0, need - sold_today)
        if need >= left:
            return i + left / need
        left -= need
    return 60.0


def test_preload_builds_onboarded_shop(db):
    started = time.perf_counter()
    shop = _preload(db)
    assert time.perf_counter() - started < 2
    assert (shop.name, shop.city, shop.onboarding_step, shop.is_demo) == (
        "Priya Medical Store",
        "Nagpur",
        "done",
        True,
    )
    summary = counts(db, shop.id)
    assert (summary["products"], summary["vendors"], summary["signals"]) == (40, 2, 2)
    assert summary["sales"] > 2500
    assert db.scalar(select(func.count()).select_from(Vendor).where(Vendor.is_supplier)) == 2
    job = db.scalar(select(Job).where(Job.job_type == "forecast.refresh"))
    assert (job.status, job.payload) == ("pending", {"product_ids": None})

    soon = date.today() + timedelta(days=30)
    near = db.scalars(select(ProductBatch).where(ProductBatch.expiry <= soon, ProductBatch.qty > 0))
    assert len(list(near)) == len(catalog.NEAR_EXPIRY)
    for p in db.scalars(select(Product).where(Product.shop_id == shop.id)):
        batches = db.scalar(
            select(func.sum(ProductBatch.qty)).where(ProductBatch.product_id == p.id)
        )
        assert batches == p.stock_qty > 0


def test_stock_is_tuned_for_the_alert_demo(db):
    today = date(2026, 12, 19)  # fixed weekday; T4's real model reads about 0.2 d higher
    shop = _preload(db, today=today)
    pcm = matching.match_product(db, shop.id, "पीसीएम").product
    assert pcm.name == "Paracetamol 500mg"
    lead = pcm.lead_time_days + 1  # alerts fire at days_to_stockout ≤ lead time + 1
    assert lead < _days_to_stockout(db, pcm, today) < lead + 0.5
    stock.record_sale(db, pcm, 12, day=today, source="voice")  # the demo voice note
    assert lead - 0.6 < _days_to_stockout(db, pcm, today) <= lead
    dolo = matching.match_product(db, shop.id, "Dolo 650").product
    assert _days_to_stockout(db, dolo, today) <= 3


def test_demo_words_match_the_catalogue(db):
    shop = _preload(db)
    words = {
        "पीसीएम": "Paracetamol 500mg",
        "PCM": "Paracetamol 500mg",
        "ओआरएस": "ORS sachets",
        "सेट्रीज़ीन": "Cetirizine 10mg",
        "cetrizine": "Cetirizine 10mg",
        "सित्रीजिन": "Cetirizine 10mg",  # how Groq Whisper spells the demo voice note
        "ओवारेस": "ORS sachets",
    }
    words.update({text: name for text, name, _ in REGISTER})
    for text, name in words.items():
        assert matching.match_product(db, shop.id, text).product.name == name, text


def test_preload_twice_same_counts_and_keeps_telegram_link(db):
    shop = _preload(db)
    first = counts(db, shop.id)
    shop.telegram_chat_id = "4242"
    db.commit()
    again = _preload(db)
    assert again.id == shop.id and counts(db, shop.id) == first
    assert again.telegram_chat_id == "4242"
    assert db.scalar(select(func.count()).select_from(Shop)) == 1
    assert (
        db.scalar(select(func.count()).select_from(Job).where(Job.job_type == "forecast.refresh"))
        == 1
    )


def test_reset_false_keeps_existing_shop(db):
    shop = _preload(db)
    product = db.scalar(select(Product).where(Product.shop_id == shop.id).limit(1))
    stock.change_stock(db, product, -1, reason="sale", source="web")
    db.commit()
    before = product.stock_qty
    assert _preload(db, reset=False).id == shop.id
    db.refresh(product)
    assert product.stock_qty == before


def test_reset_never_touches_other_shops(db, shop, make_product, make_sales):
    other = make_product(name="Paracetamol 500mg", stock_qty=7)
    make_sales(other, days=10)
    stock.change_stock(db, other, -1, reason="sale", source="web")
    db.add(Job(shop_id=shop.id, job_type="x.y", key="k"))
    db.commit()

    def snapshot():
        return [
            db.scalar(select(func.count()).select_from(m).where(m.shop_id == shop.id))
            for m in (Product, Sale, Event, Job)
        ]

    before = snapshot()
    demo = _preload(db)
    _preload(db)
    assert demo.id != shop.id and snapshot() == before
    db.refresh(other)
    assert other.stock_qty == 6 and demo_shop(db).id == demo.id


def test_reset_clears_old_chat_without_reusing_event_ids(db):
    shop = _preload(db)
    db.add(Event(shop_id=shop.id, type="chat.message", payload={"text": "old"}))
    db.commit()
    top = db.scalar(select(func.max(Event.id)))
    _preload(db)
    remaining = list(db.scalars(select(Event).where(Event.shop_id == shop.id).order_by(Event.id)))
    assert all(e.type != "chat.message" for e in remaining)
    assert remaining[0].type == "shop.updated" and remaining[0].id > top


def test_phone_taken_by_another_shop(db, shop):
    shop.phone = catalog.SHOP["phone"]
    db.commit()
    assert _preload(db).phone is None


def test_reset_keeps_cached_crustdata_vendors(db):
    shop = _preload(db)
    db.add(Vendor(shop_id=shop.id, name="Found Pharma", source="crustdata", is_supplier=True))
    db.commit()
    _preload(db)
    vendors = {v.name: v.is_supplier for v in db.scalars(select(Vendor))}
    assert vendors == {s["name"]: True for s in catalog.SUPPLIERS} | {"Found Pharma": False}
