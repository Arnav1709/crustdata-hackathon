"""The only write path for products, stock, batches and sales."""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.events import emit
from app.models import Product, ProductBatch, Sale, StockMovement


def create_product(db: Session, shop_id: int, name: str, **fields) -> Product:
    product = Product(shop_id=shop_id, name=name.strip(), **fields)
    db.add(product)
    db.flush()
    emit(db, shop_id, "product.created", {"product_id": product.id, "name": product.name})
    return product


def change_stock(
    db: Session,
    product: Product,
    delta: float,
    *,
    reason: str,
    source: str,
    upload_id: int | None = None,
    note: str | None = None,
) -> StockMovement:
    """Floors stock at 0 (the movement records the delta actually applied); FEFO on decrements."""
    before = product.stock_qty or 0
    after = max(0.0, before + delta)
    applied = after - before
    product.stock_qty = after
    product.updated_at = utcnow()
    if applied < 0:
        _consume_batches(db, product, -applied)
    movement = StockMovement(
        shop_id=product.shop_id,
        product_id=product.id,
        delta=applied,
        qty_after=after,
        reason=reason,
        source=source,
        upload_id=upload_id,
        note=note,
    )
    db.add(movement)
    emit(
        db,
        product.shop_id,
        "stock.changed",
        {
            "product_id": product.id,
            "name": product.name,
            "delta": applied,
            "qty_after": after,
            "reason": reason,
            "source": source,
        },
    )
    return movement


def _consume_batches(db: Session, product: Product, qty: float) -> None:
    batches = db.scalars(
        select(ProductBatch)
        .where(ProductBatch.product_id == product.id, ProductBatch.qty > 0)
        .order_by(ProductBatch.expiry.is_(None), ProductBatch.expiry, ProductBatch.id)
    )
    for batch in batches:
        if qty <= 0:
            break
        take = min(batch.qty, qty)
        batch.qty -= take
        qty -= take


def record_sale(
    db: Session,
    product: Product,
    qty: float,
    *,
    day: date,
    source: str,
    amount: float | None = None,
    bill_no: str | None = None,
    upload_id: int | None = None,
    dedupe_key: str | None = None,
    decrement_stock: bool = True,
) -> Sale | None:
    """None when dedupe_key was already recorded for this shop."""
    if dedupe_key and db.scalar(
        select(Sale.id).where(Sale.shop_id == product.shop_id, Sale.dedupe_key == dedupe_key)
    ):
        return None
    sale = Sale(
        shop_id=product.shop_id,
        product_id=product.id,
        day=day,
        qty=qty,
        amount=amount,
        bill_no=bill_no,
        source=source,
        upload_id=upload_id,
        dedupe_key=dedupe_key,
    )
    db.add(sale)
    if decrement_stock:
        change_stock(db, product, -qty, reason="sale", source=source, upload_id=upload_id)
    else:
        db.flush()
    return sale


def add_batch(
    db: Session,
    product: Product,
    qty: float,
    *,
    expiry: date | None,
    batch_no: str | None = None,
    upload_id: int | None = None,
) -> ProductBatch:
    """Records a batch only; stock_qty changes go through change_stock."""
    batch = ProductBatch(
        shop_id=product.shop_id,
        product_id=product.id,
        batch_no=batch_no,
        qty=qty,
        expiry=expiry,
        upload_id=upload_id,
    )
    db.add(batch)
    db.flush()
    return batch
