from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import db as database
from app.config import settings
from app.models import (
    KV,
    Event,
    Forecast,
    Job,
    Product,
    ProductAlias,
    ProductBatch,
    QuoteRequest,
    Sale,
    Shop,
    Signal,
    StockMovement,
    Upload,
    Vendor,
)


def test_database_file_is_wal(db):
    assert (settings.DATA_DIR / "app.db").exists()
    assert db.execute(text("PRAGMA journal_mode")).scalar() == "wal"


def test_one_row_per_table(db, shop):
    product = Product(shop_id=shop.id, name="ORS sachets", category="ors_hydration")
    db.add(product)
    db.flush()
    upload = Upload(shop_id=shop.id, kind="inventory", filename="stock.pdf", file_hash="abc")
    vendor = Vendor(shop_id=shop.id, crustdata_company_id="42", name="Mehta Pharma")
    db.add_all([upload, vendor])
    db.flush()
    db.add_all(
        [
            ProductAlias(shop_id=shop.id, alias="ors", product_id=product.id),
            ProductBatch(shop_id=shop.id, product_id=product.id, qty=10, expiry=date(2027, 1, 1)),
            StockMovement(
                shop_id=shop.id,
                product_id=product.id,
                delta=5,
                qty_after=5,
                reason="opening",
                source="upload",
            ),
            Sale(shop_id=shop.id, product_id=product.id, day=date.today(), qty=2, source="text"),
            Forecast(
                shop_id=shop.id, product_id=product.id, day=date.today(), likely=3, low=1, high=5
            ),
            Signal(shop_id=shop.id, day=date.today(), kind="news", title="Dengue rising"),
            QuoteRequest(shop_id=shop.id, product_id=product.id, vendor_id=vendor.id, quantity=100),
            Job(shop_id=shop.id, job_type="x.y", key="k"),
            Event(shop_id=shop.id, type="x.happened", payload={"a": 1}),
            KV(key="telegram.offset", value=123),
        ]
    )
    db.commit()
    db.expire_all()
    assert db.get(KV, "telegram.offset").value == 123
    assert db.get(Shop, shop.id).chat_state == {}
    assert db.get(Product, product.id).lead_time_days == 3
    for model in (ProductAlias, ProductBatch, StockMovement, Sale, Forecast, Signal, QuoteRequest):
        assert db.query(model).count() == 1


@pytest.mark.parametrize(
    "rows",
    [
        lambda s, p: [Shop(phone=s.phone)],
        lambda s, p: [Shop(telegram_chat_id="1"), Shop(telegram_chat_id="1")],
        lambda s, p: [Product(shop_id=s.id, name=p.name)],
        lambda s, p: [
            ProductAlias(shop_id=s.id, alias="a", product_id=p.id),
            ProductAlias(shop_id=s.id, alias="a", product_id=p.id),
        ],
        lambda s, p: [
            Sale(
                shop_id=s.id, product_id=p.id, day=date.today(), qty=1, source="t", dedupe_key="k"
            ),
            Sale(
                shop_id=s.id, product_id=p.id, day=date.today(), qty=1, source="t", dedupe_key="k"
            ),
        ],
        lambda s, p: [Upload(shop_id=s.id, file_hash="h"), Upload(shop_id=s.id, file_hash="h")],
        lambda s, p: [
            Signal(shop_id=s.id, day=date.today(), kind="news", title="t"),
            Signal(shop_id=s.id, day=date.today(), kind="news", title="t"),
        ],
        lambda s, p: [
            Vendor(shop_id=s.id, crustdata_company_id="1", name="a"),
            Vendor(shop_id=s.id, crustdata_company_id="1", name="b"),
        ],
        lambda s, p: [
            Job(shop_id=s.id, job_type="a", key="k"),
            Job(shop_id=s.id, job_type="a", key="k"),
        ],
    ],
)
def test_unique_constraints(db, shop, make_product, rows):
    product = make_product()
    db.add_all(rows(shop, product))
    with pytest.raises(IntegrityError):
        db.commit()


def test_nullable_unique_columns_allow_many_nulls(db, shop, make_product):
    product = make_product()
    db.add_all(
        [
            Sale(shop_id=shop.id, product_id=product.id, day=date.today(), qty=1, source="t"),
            Sale(shop_id=shop.id, product_id=product.id, day=date.today(), qty=1, source="t"),
            Vendor(shop_id=shop.id, name="saved a"),
            Vendor(shop_id=shop.id, name="saved b"),
            Shop(),
            Shop(),
        ]
    )
    db.commit()


def test_deleting_a_shop_cascades(db, shop, make_product):
    make_product()
    db.delete(shop)
    db.commit()
    assert db.query(Product).count() == 0
    assert database.get_engine().dialect.name == "sqlite"
