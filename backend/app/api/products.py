from datetime import date, timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.api.deps import current_shop, get_db
from app.models import Product, ProductBatch, Shop

router = APIRouter(prefix="/api/products", tags=["products"])


class ProductOut(BaseModel):
    id: int
    name: str
    category: str
    unit: str
    stock_qty: float
    unit_cost: float | None
    sell_price: float | None
    lead_time_days: int
    min_order_qty: int
    days_to_stockout: float | None
    reorder_point: float | None
    order_qty: float | None
    forecast_model: str | None
    forecast_wape: float | None
    nearest_expiry: date | None
    expiring_30d_qty: float


@router.get("", response_model=list[ProductOut])
def list_products(shop: Shop = Depends(current_shop), db: Session = Depends(get_db)):
    soon = date.today() + timedelta(days=30)
    batches = (
        select(
            ProductBatch.product_id,
            func.min(ProductBatch.expiry).label("nearest_expiry"),
            func.sum(case((ProductBatch.expiry <= soon, ProductBatch.qty), else_=0)).label(
                "expiring_30d_qty"
            ),
        )
        .where(ProductBatch.shop_id == shop.id, ProductBatch.qty > 0)
        .group_by(ProductBatch.product_id)
        .subquery()
    )
    rows = db.execute(
        select(Product, batches.c.nearest_expiry, batches.c.expiring_30d_qty)
        .outerjoin(batches, batches.c.product_id == Product.id)
        .where(Product.shop_id == shop.id)
        .order_by(Product.name)
    )
    return [
        ProductOut.model_validate(
            {
                **{f: getattr(p, f) for f in ProductOut.model_fields if hasattr(p, f)},
                "nearest_expiry": nearest,
                "expiring_30d_qty": expiring or 0,
            }
        )
        for p, nearest, expiring in rows
    ]
