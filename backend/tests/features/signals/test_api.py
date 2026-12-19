from datetime import timedelta

from app.events import emit
from app.features.signals.signals import local_today
from app.models import Shop, Signal


def test_signals_api_shape_and_scope(client, db, shop, make_product):
    pcm = make_product()
    make_product(name="Odomos", category="mosquito_repellent")
    make_product(name="Rice 5kg", category="staples")
    today = local_today(shop)
    other = Shop(name="Other", onboarding_step="done", phone="+919800000002")
    db.add(other)
    db.flush()
    db.add_all(
        [
            Signal(
                shop_id=shop.id,
                day=today,
                kind="news",
                title="Dengue cases rising in Nagpur",
                categories=["fever_pain", "mosquito_repellent"],
                multiplier=1.3,
                starts=today,
                ends=today + timedelta(days=7),
                source_url="https://example.com/a",
            ),
            Signal(shop_id=shop.id, day=today - timedelta(days=3), kind="festival", title="Old"),
            Signal(shop_id=shop.id, day=today - timedelta(days=9), kind="festival", title="Older"),
            Signal(shop_id=other.id, day=today, kind="news", title="Foreign"),
        ]
    )
    db.commit()
    rows = client.get("/api/signals", params={"shop_id": shop.id}).json()
    assert [r["title"] for r in rows] == ["Dengue cases rising in Nagpur", "Old"]
    first = rows[0]
    assert first["title_hi"] == "Nagpur में डेंगू के मामले बढ़ रहे हैं"
    assert [p["name"] for p in first["affected_products"]] == ["Paracetamol 500mg", "Odomos"]
    assert first["affected_products"][0]["id"] == pcm.id
    assert set(first) >= {
        "id", "day", "kind", "title", "detail", "categories", "multiplier", "starts", "ends",
        "source_url", "affected_products",
    }  # fmt: skip
    today_only = client.get("/api/signals", params={"shop_id": shop.id, "days": 1}).json()
    assert [r["title"] for r in today_only] == ["Dengue cases rising in Nagpur"]


def test_alerts_api_lists_raised_alerts(client, db, shop):
    emit(db, shop.id, "alert.raised", {"kind": "stockout", "product_id": 7, "text": "⚠️ low"})
    emit(db, shop.id, "alert.raised", {"kind": "morning", "text": "☀️ hi"})
    emit(db, None, "alert.raised", {"kind": "morning", "text": "global"})
    db.commit()
    rows = client.get("/api/alerts", headers={"X-Shop-Id": str(shop.id)}).json()
    assert [(r["kind"], r["product_id"], r["text"]) for r in rows] == [
        ("morning", None, "☀️ hi"),
        ("stockout", 7, "⚠️ low"),
    ]
