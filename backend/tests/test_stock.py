from datetime import date, timedelta

from app import stock
from app.models import ProductBatch, StockMovement


def test_create_product_emits(db, shop, events_of):
    p = stock.create_product(db, shop.id, " ORS sachets ", category="ors_hydration")
    db.commit()
    assert p.name == "ORS sachets"
    assert events_of("product.created") == [{"product_id": p.id, "name": "ORS sachets"}]


def test_change_stock_floors_at_zero_and_emits(db, make_product, events_of):
    p = make_product(stock_qty=5)
    movement = stock.change_stock(db, p, -12, reason="sale", source="voice")
    db.commit()
    assert p.stock_qty == 0
    assert (movement.delta, movement.qty_after) == (-5, 0)
    assert events_of("stock.changed")[-1] == {
        "product_id": p.id,
        "name": p.name,
        "delta": -5,
        "qty_after": 0,
        "reason": "sale",
        "source": "voice",
    }


def test_fefo_decrements_earliest_expiry_first(db, make_product):
    p = make_product(stock_qty=30)
    today = date.today()
    late = stock.add_batch(db, p, 10, expiry=today + timedelta(days=90))
    undated = stock.add_batch(db, p, 10, expiry=None)
    early = stock.add_batch(db, p, 10, expiry=today + timedelta(days=10))
    stock.change_stock(db, p, -15, reason="sale", source="text")
    db.commit()
    assert [db.get(ProductBatch, b.id).qty for b in (early, late, undated)] == [0, 5, 10]


def test_received_stock_does_not_touch_batches(db, make_product):
    p = make_product(stock_qty=0)
    batch = stock.add_batch(db, p, 20, expiry=date.today())
    stock.change_stock(db, p, 20, reason="received", source="text")
    db.commit()
    assert p.stock_qty == 20 and batch.qty == 20


def test_record_sale_decrements_and_dedupes(db, make_product):
    p = make_product(stock_qty=50)
    first = stock.record_sale(db, p, 12, day=date.today(), source="upload", dedupe_key="d|1|p")
    dup = stock.record_sale(db, p, 12, day=date.today(), source="upload", dedupe_key="d|1|p")
    db.commit()
    assert first is not None and dup is None
    assert p.stock_qty == 38
    assert db.query(StockMovement).filter_by(reason="sale").count() == 1


def test_record_sale_history_keeps_stock(db, make_product):
    p = make_product(stock_qty=50)
    stock.record_sale(db, p, 7, day=date.today(), source="upload", decrement_stock=False)
    db.commit()
    assert p.stock_qty == 50
