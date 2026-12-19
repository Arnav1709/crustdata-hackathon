from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import jobs
from app.api.deps import current_shop, get_db
from app.features.forecasting import chart, service
from app.models import Forecast, Product, ProductBatch, QuoteRequest, Sale, Shop, Vendor

router = APIRouter(prefix="/api", tags=["forecasting"])

HISTORY_DAYS = 56
STATUS_ORDER = {"order_now": 0, "soon": 1, "ok": 2}


class Range(BaseModel):
    likely: float | None
    low: float | None
    high: float | None


class LowStockOut(BaseModel):
    product_id: int
    name: str
    unit: str
    stock_qty: float
    days_to_stockout: float | None
    reorder_point: float | None
    order_qty: float | None
    status: str


class ExpiringOut(BaseModel):
    count: int
    qty: float
    value: float


class OverviewOut(BaseModel):
    products: int
    stock_value: float
    low_stock: list[LowStockOut]
    low_stock_count: int
    expiring_30d: ExpiringOut
    accuracy_pct: float | None
    baseline_accuracy_pct: float | None
    wape: float | None
    baseline_wape: float | None
    model_mix: dict[str, int]
    last_forecast_at: str | None


class SummaryOut(BaseModel):
    product_id: int
    name: str
    category: str
    unit: str
    model: str | None
    wape: float | None
    accuracy_pct: float | None
    backtest_volume: float | None
    history_days: int | None
    days_to_stockout: float | None
    next7: Range | None
    reasons: list[dict]


class ProductRef(BaseModel):
    id: int
    name: str
    category: str
    unit: str
    stock_qty: float


class DetailOut(BaseModel):
    product: ProductRef
    model: str | None
    wape: float | None
    accuracy_pct: float | None
    baseline_wape: float | None
    history: list[dict]
    backtest: list[dict]
    forecast: list[dict]


class SupplierRef(BaseModel):
    vendor_id: int
    name: str


class ReorderOut(BaseModel):
    product_id: int
    name: str
    unit: str
    stock_qty: float
    usable_qty: float | None
    expiring_qty: float | None
    lead_time_days: int
    safety_stock: float | None
    reorder_point: float | None
    order_up_to: float | None
    review_period_days: int
    order_qty: float | None
    order_value: float | None
    days_to_stockout: float | None
    status: str
    supplier: SupplierRef | None


def _fc(product: Product) -> dict:
    return (product.meta or {}).get("forecast") or {}


def _status(product: Product) -> str:
    return _fc(product).get("status") or ("order_now" if (product.stock_qty or 0) <= 0 else "ok")


def _urgency(product: Product):
    days = product.days_to_stockout
    return (STATUS_ORDER[_status(product)], 9999 if days is None else days, product.name)


def _products(db: Session, shop: Shop) -> list[Product]:
    return list(db.scalars(select(Product).where(Product.shop_id == shop.id)))


@router.get("/overview", response_model=OverviewOut)
def overview(shop: Shop = Depends(current_shop), db: Session = Depends(get_db)):
    products = _products(db, shop)
    soon = service.local_today(shop) + timedelta(days=30)
    expiring = db.execute(
        select(
            func.count(func.distinct(ProductBatch.product_id)),
            func.coalesce(func.sum(ProductBatch.qty), 0),
            func.coalesce(func.sum(ProductBatch.qty * func.coalesce(Product.unit_cost, 0)), 0),
        )
        .join(Product, Product.id == ProductBatch.product_id)
        .where(ProductBatch.shop_id == shop.id, ProductBatch.qty > 0, ProductBatch.expiry <= soon)
    ).one()
    low = sorted((p for p in products if _status(p) != "ok"), key=_urgency)
    return {
        "products": len(products),
        "stock_value": round(sum((p.stock_qty or 0) * (p.unit_cost or 0) for p in products), 2),
        "low_stock": [
            {
                "product_id": p.id,
                "name": p.name,
                "unit": p.unit,
                "stock_qty": p.stock_qty,
                "days_to_stockout": p.days_to_stockout,
                "reorder_point": p.reorder_point,
                "order_qty": p.order_qty,
                "status": _status(p),
            }
            for p in low[:5]
        ],
        "low_stock_count": len(low),
        "expiring_30d": {"count": expiring[0], "qty": expiring[1], "value": round(expiring[2], 2)},
        **service.accuracy(products),
    }


@router.get("/forecasts/summary", response_model=list[SummaryOut])
def forecast_summary(shop: Shop = Depends(current_shop), db: Session = Depends(get_db)):
    out = []
    for p in sorted(_products(db, shop), key=lambda p: p.name):
        fc = _fc(p)
        out.append(
            {
                "product_id": p.id,
                "name": p.name,
                "category": p.category,
                "unit": p.unit,
                "model": fc.get("model"),
                "wape": fc.get("wape"),
                "accuracy_pct": service.pct(fc.get("wape")),
                "backtest_volume": fc.get("actual_sum"),
                "history_days": fc.get("history_days"),
                "days_to_stockout": p.days_to_stockout,
                "next7": fc.get("next7"),
                "reasons": fc.get("reasons") or [],
            }
        )
    return out


@router.get("/forecasts/chart.png")
def forecast_chart(shop: Shop = Depends(current_shop), db: Session = Depends(get_db)):
    """Top products' stock vs the next 14 days of demand (the image the bot sends)."""
    png = chart.chart_png(db, shop)
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/forecasts/{product_id}", response_model=DetailOut)
def forecast_detail(
    product_id: int, shop: Shop = Depends(current_shop), db: Session = Depends(get_db)
):
    p = db.get(Product, product_id)
    if p is None or p.shop_id != shop.id:
        raise HTTPException(404, "product not found")
    today = service.local_today(shop)
    start = today - timedelta(days=HISTORY_DAYS)
    sold = dict(
        db.execute(
            select(Sale.day, func.sum(Sale.qty))
            .where(Sale.product_id == p.id, Sale.day >= start, Sale.day < today)
            .group_by(Sale.day)
        ).all()
    )
    rows = db.scalars(
        select(Forecast).where(Forecast.product_id == p.id).order_by(Forecast.day)
    ).all()
    fc = _fc(p)
    return {
        "product": {
            "id": p.id,
            "name": p.name,
            "category": p.category,
            "unit": p.unit,
            "stock_qty": p.stock_qty,
        },
        "model": fc.get("model"),
        "wape": fc.get("wape"),
        "accuracy_pct": service.pct(fc.get("wape")),
        "baseline_wape": fc.get("baseline_wape"),
        "history": [
            {"day": day.isoformat(), "qty": sold.get(day, 0)}
            for day in (start + timedelta(days=i) for i in range(HISTORY_DAYS))
        ],
        "backtest": fc.get("backtest") or [],
        "forecast": [
            {
                "day": r.day.isoformat(),
                "likely": r.likely,
                "low": r.low,
                "high": r.high,
                "multiplier": r.multiplier,
                "reasons": r.reasons or [],
            }
            for r in rows
        ],
    }


def _suppliers(db: Session, shop: Shop) -> tuple[dict[int, Vendor], list[Vendor]]:
    """Vendor last ordered from per product, and saved suppliers for the category fallback."""
    ordered = db.execute(
        select(QuoteRequest.product_id, Vendor)
        .join(Vendor, Vendor.id == QuoteRequest.vendor_id)
        .where(QuoteRequest.shop_id == shop.id, QuoteRequest.status.in_(["ordered", "paid"]))
        .order_by(QuoteRequest.id)
    ).all()
    by_product = {pid: vendor for pid, vendor in ordered}
    saved = list(
        db.scalars(
            select(Vendor).where(Vendor.shop_id == shop.id, Vendor.is_supplier).order_by(Vendor.id)
        )
    )
    return by_product, saved


@router.get("/reorder", response_model=list[ReorderOut])
def reorder_list(shop: Shop = Depends(current_shop), db: Session = Depends(get_db)):
    by_product, saved = _suppliers(db, shop)
    out = []
    for p in sorted(_products(db, shop), key=_urgency):
        fc = _fc(p)
        vendor = by_product.get(p.id) or next(
            (v for v in saved if p.category in (v.categories or [])), None
        )
        out.append(
            {
                "product_id": p.id,
                "name": p.name,
                "unit": p.unit,
                "stock_qty": p.stock_qty,
                "usable_qty": fc.get("usable_qty"),
                "expiring_qty": fc.get("expiring_qty"),
                "lead_time_days": p.lead_time_days,
                "safety_stock": p.safety_stock,
                "reorder_point": p.reorder_point,
                "order_up_to": fc.get("order_up_to"),
                "review_period_days": p.review_period_days,
                "order_qty": p.order_qty,
                "order_value": round(p.order_qty * p.unit_cost, 2)
                if p.order_qty and p.unit_cost
                else None,
                "days_to_stockout": p.days_to_stockout,
                "status": _status(p),
                "supplier": {"vendor_id": vendor.id, "name": vendor.name} if vendor else None,
            }
        )
    return out


@router.post("/forecasts/refresh")
def refresh(shop: Shop = Depends(current_shop), db: Session = Depends(get_db)):
    j = jobs.enqueue(db, shop.id, "forecast.refresh", payload={"product_ids": None})
    db.commit()
    return j.to_dict()
