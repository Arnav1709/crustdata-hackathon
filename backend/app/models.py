from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utcnow

JsonDict = MutableDict.as_mutable(JSON)


def _shop_fk() -> Mapped[int]:
    return mapped_column(ForeignKey("shops.id", ondelete="CASCADE"), index=True)


def _product_fk() -> Mapped[int]:
    return mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)


def _upload_fk() -> Mapped[int | None]:
    return mapped_column(ForeignKey("uploads.id", ondelete="SET NULL"), nullable=True)


class TimestampMixin:
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Shop(TimestampMixin, Base):
    __tablename__ = "shops"

    name: Mapped[str | None]
    shop_type: Mapped[str | None]  # pharmacy / kirana / general
    phone: Mapped[str | None] = mapped_column(unique=True)  # E.164
    telegram_chat_id: Mapped[str | None] = mapped_column(unique=True)
    city: Mapped[str | None]
    lat: Mapped[float | None]
    lng: Mapped[float | None]
    language: Mapped[str] = mapped_column(default="hi")
    timezone: Mapped[str] = mapped_column(default="Asia/Kolkata")
    onboarding_step: Mapped[str] = mapped_column(default="phone")
    chat_state: Mapped[dict] = mapped_column(JsonDict, default=dict)
    is_demo: Mapped[bool] = mapped_column(default=False)
    meta: Mapped[dict] = mapped_column(JsonDict, default=dict)


class Product(TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("shop_id", "name"),)

    shop_id: Mapped[int] = _shop_fk()
    name: Mapped[str]
    category: Mapped[str] = mapped_column(default="other")
    unit: Mapped[str] = mapped_column(default="pcs")
    stock_qty: Mapped[float] = mapped_column(default=0)
    unit_cost: Mapped[float | None]
    sell_price: Mapped[float | None]
    lead_time_days: Mapped[int] = mapped_column(default=3)
    min_order_qty: Mapped[int] = mapped_column(default=1)
    review_period_days: Mapped[int] = mapped_column(default=7)
    service_level: Mapped[float] = mapped_column(default=0.95)
    alert_snoozed_until: Mapped[datetime | None]
    # Written only by the forecasting feature; null = not computed yet.
    days_to_stockout: Mapped[float | None]
    reorder_point: Mapped[float | None]
    order_qty: Mapped[float | None]
    safety_stock: Mapped[float | None]
    forecast_model: Mapped[str | None]
    forecast_wape: Mapped[float | None]
    meta: Mapped[dict] = mapped_column(JsonDict, default=dict)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class ProductAlias(TimestampMixin, Base):
    __tablename__ = "product_aliases"
    __table_args__ = (UniqueConstraint("shop_id", "alias"),)

    shop_id: Mapped[int] = _shop_fk()
    alias: Mapped[str]  # matching.normalize() output
    product_id: Mapped[int] = _product_fk()


class ProductBatch(TimestampMixin, Base):
    __tablename__ = "product_batches"

    shop_id: Mapped[int] = _shop_fk()
    product_id: Mapped[int] = _product_fk()
    batch_no: Mapped[str | None]
    qty: Mapped[float] = mapped_column(default=0)
    expiry: Mapped[date | None]
    upload_id: Mapped[int | None] = _upload_fk()


class StockMovement(TimestampMixin, Base):
    __tablename__ = "stock_movements"

    shop_id: Mapped[int] = _shop_fk()
    product_id: Mapped[int] = _product_fk()
    delta: Mapped[float]
    qty_after: Mapped[float]
    reason: Mapped[str]  # opening / sale / received / adjustment / expired
    source: Mapped[str]  # voice / text / upload / web / demo
    upload_id: Mapped[int | None] = _upload_fk()
    note: Mapped[str | None]


class Sale(TimestampMixin, Base):
    __tablename__ = "sales"
    __table_args__ = (UniqueConstraint("shop_id", "dedupe_key"),)

    shop_id: Mapped[int] = _shop_fk()
    product_id: Mapped[int] = _product_fk()
    day: Mapped[date] = mapped_column(index=True)
    qty: Mapped[float]
    amount: Mapped[float | None]
    bill_no: Mapped[str | None]
    source: Mapped[str]
    upload_id: Mapped[int | None] = _upload_fk()
    dedupe_key: Mapped[str | None]


class Upload(TimestampMixin, Base):
    __tablename__ = "uploads"
    __table_args__ = (UniqueConstraint("shop_id", "file_hash"),)

    shop_id: Mapped[int] = _shop_fk()
    # inventory / sales_history / daily_sales / stock_received / vendor_reply / unknown
    kind: Mapped[str] = mapped_column(default="unknown")
    # received / parsing / review / confirmed / duplicate / failed / cancelled
    status: Mapped[str] = mapped_column(default="received")
    filename: Mapped[str | None]
    path: Mapped[str | None]
    mime: Mapped[str | None]
    size: Mapped[int | None]
    file_hash: Mapped[str | None]
    telegram_file_id: Mapped[str | None]
    batch_key: Mapped[str | None] = mapped_column(index=True)
    parsed: Mapped[Any | None] = mapped_column(JSON)
    summary: Mapped[Any | None] = mapped_column(JSON)
    error: Mapped[str | None]
    confirmed_at: Mapped[datetime | None]


class Forecast(TimestampMixin, Base):
    __tablename__ = "forecasts"
    __table_args__ = (Index("ix_forecasts_shop_product_day", "shop_id", "product_id", "day"),)

    shop_id: Mapped[int] = _shop_fk()
    product_id: Mapped[int] = _product_fk()
    day: Mapped[date]
    likely: Mapped[float]
    low: Mapped[float]
    high: Mapped[float]
    multiplier: Mapped[float] = mapped_column(default=1.0)
    reasons: Mapped[list] = mapped_column(JSON, default=list)  # [{signal_id, text, multiplier}]
    model: Mapped[str | None]
    wape: Mapped[float | None]


class Signal(TimestampMixin, Base):
    __tablename__ = "signals"
    __table_args__ = (UniqueConstraint("shop_id", "day", "kind", "title"),)

    shop_id: Mapped[int] = _shop_fk()
    day: Mapped[date]
    kind: Mapped[str]  # weather / news / festival
    title: Mapped[str]
    detail: Mapped[str | None]
    categories: Mapped[list] = mapped_column(JSON, default=list)
    multiplier: Mapped[float] = mapped_column(default=1.0)
    starts: Mapped[date | None]
    ends: Mapped[date | None]
    source_url: Mapped[str | None]
    source_text: Mapped[str | None]


class Vendor(TimestampMixin, Base):
    __tablename__ = "vendors"
    __table_args__ = (UniqueConstraint("shop_id", "crustdata_company_id"),)

    shop_id: Mapped[int] = _shop_fk()
    crustdata_company_id: Mapped[str | None]
    name: Mapped[str]
    city: Mapped[str | None]
    address: Mapped[str | None]
    distance_km: Mapped[float | None]
    website: Mapped[str | None]
    contact_name: Mapped[str | None]
    contact_title: Mapped[str | None]
    phone: Mapped[str | None]
    upi_vpa: Mapped[str | None]
    lead_time_days: Mapped[int | None]
    is_supplier: Mapped[bool] = mapped_column(default=False)
    categories: Mapped[list] = mapped_column(JSON, default=list)
    source: Mapped[str] = mapped_column(default="crustdata")  # crustdata / saved / demo
    fetched_at: Mapped[datetime | None]
    meta: Mapped[dict] = mapped_column(JsonDict, default=dict)


class QuoteRequest(TimestampMixin, Base):
    __tablename__ = "quote_requests"

    shop_id: Mapped[int] = _shop_fk()
    product_id: Mapped[int] = _product_fk()
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id", ondelete="CASCADE"), index=True)
    quantity: Mapped[float]
    # drafted / sent / replied / approved / ordered / paid / cancelled / expired
    status: Mapped[str] = mapped_column(default="drafted")
    message: Mapped[str | None]
    channel: Mapped[str] = mapped_column(default="link")  # link / cloud_api
    price_per_unit: Mapped[float | None]
    delivery_days: Mapped[int | None]
    total: Mapped[float | None]
    reply_raw: Mapped[str | None]
    sent_at: Mapped[datetime | None]
    replied_at: Mapped[datetime | None]
    approved_at: Mapped[datetime | None]
    ordered_at: Mapped[datetime | None]
    paid_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
    meta: Mapped[dict] = mapped_column(JsonDict, default=dict)


class Job(TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("shop_id", "job_type", "key"),
        Index("ix_jobs_status_run_after", "status", "run_after"),
    )

    shop_id: Mapped[int] = _shop_fk()
    job_type: Mapped[str]
    key: Mapped[str]
    payload: Mapped[dict] = mapped_column(JsonDict, default=dict)
    status: Mapped[str] = mapped_column(default="pending")  # pending / running / done / failed
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    error: Mapped[str | None]
    run_after: Mapped[datetime] = mapped_column(default=utcnow)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "job_type": self.job_type,
            "key": self.key,
            "status": self.status,
            "attempts": self.attempts,
            "error": self.error,
            "payload": self.payload,
            "created_at": iso(self.created_at),
            "started_at": iso(self.started_at),
            "finished_at": iso(self.finished_at),
        }


class Event(TimestampMixin, Base):
    __tablename__ = "events"
    __table_args__ = (
        Index("ix_events_shop_id", "shop_id", "id"),
        Index("ix_events_shop_type_id", "shop_id", "type", "id"),
    )

    shop_id: Mapped[int | None] = mapped_column(
        ForeignKey("shops.id", ondelete="CASCADE"), nullable=True
    )
    type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "type": self.type,
            "shop_id": self.shop_id,
            "payload": self.payload,
            "created_at": iso(self.created_at),
        }


class KV(Base):
    __tablename__ = "kv"

    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[Any | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


def iso(value: datetime | None) -> str | None:
    """Wire format for timestamps: UTC with a Z suffix."""
    return value.isoformat() + "Z" if value else None
