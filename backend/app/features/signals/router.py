from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_shop, get_db
from app.db import utcnow
from app.features.signals.signals import detail_hi, local_today, signal_text
from app.models import Event, Product, Shop, Signal

router = APIRouter(prefix="/api", tags=["signals"])


class ProductRef(BaseModel):
    id: int
    name: str


class SignalOut(BaseModel):
    id: int
    day: date
    kind: str
    title: str
    title_hi: str
    detail: str | None
    detail_hi: str | None
    categories: list[str]
    multiplier: float
    starts: date | None
    ends: date | None
    source_url: str | None
    source_text: str | None
    created_at: datetime
    affected_products: list[ProductRef]


class AlertOut(BaseModel):
    id: int
    kind: str
    product_id: int | None
    text: str
    created_at: datetime


@router.get("/signals", response_model=list[SignalOut])
def list_signals(
    days: int = Query(7, ge=1, le=60),
    shop: Shop = Depends(current_shop),
    db: Session = Depends(get_db),
):
    """Signals of the last `days` local days (1 = today), newest day first."""
    since = local_today(shop) - timedelta(days=days - 1)
    rows = db.scalars(
        select(Signal)
        .where(Signal.shop_id == shop.id, Signal.day >= since)
        .order_by(Signal.day.desc(), Signal.multiplier.desc(), Signal.id)
    )
    by_category: dict[str, list[ProductRef]] = {}
    for p in db.scalars(select(Product).where(Product.shop_id == shop.id).order_by(Product.name)):
        by_category.setdefault(p.category, []).append(ProductRef(id=p.id, name=p.name))
    return [
        SignalOut(
            **{f: getattr(s, f) for f in SignalOut.model_fields if hasattr(s, f)},
            title_hi=signal_text(s, "hi"),
            detail_hi=detail_hi(s),
            affected_products=[p for c in s.categories or [] for p in by_category.get(c, [])],
        )
        for s in rows
    ]


@router.get("/alerts", response_model=list[AlertOut])
def list_alerts(
    days: int = Query(7, ge=1, le=60),
    shop: Shop = Depends(current_shop),
    db: Session = Depends(get_db),
):
    """alert.raised events of the last `days` days, newest first."""
    rows = db.scalars(
        select(Event)
        .where(
            Event.shop_id == shop.id,
            Event.type == "alert.raised",
            Event.created_at >= utcnow() - timedelta(days=days),
        )
        .order_by(Event.id.desc())
        .limit(200)
    )
    return [
        AlertOut(
            id=e.id,
            kind=e.payload.get("kind", ""),
            product_id=e.payload.get("product_id"),
            text=e.payload.get("text", ""),
            created_at=e.created_at,
        )
        for e in rows
    ]
