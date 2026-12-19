from datetime import date

from sqlalchemy.orm import Session

from app import jobs, scheduler
from app.config import settings
from app.features.signals import alerts, signals
from app.jobs import job
from app.models import Job, Product, ProductBatch, Shop

scheduler.daily("signals.daily", settings.SIGNALS_HOUR)
scheduler.daily("alerts.morning", settings.MORNING_SUMMARY_HOUR)


def job_day(j: Job, shop: Shop) -> date:
    """Scheduled jobs carry the local date as key; manual runs use today."""
    try:
        return date.fromisoformat(j.key)
    except ValueError:
        return signals.local_today(shop)


@job("signals.daily")
def signals_daily(db: Session, j: Job) -> None:
    shop = db.get(Shop, j.shop_id)
    if shop is None:
        return
    signals.run(db, shop, job_day(j, shop))
    jobs.enqueue(db, shop.id, "forecast.refresh", payload={"product_ids": None})


@job("alerts.check")
def alerts_check(db: Session, j: Job) -> None:
    shop = db.get(Shop, j.shop_id)
    if shop is None:
        return
    ids = j.payload.get("product_ids")
    alerts.check(db, shop, [int(i) for i in ids] if ids is not None else None, job_day(j, shop))


@job("alerts.stockout")
def alerts_stockout(db: Session, j: Job) -> None:
    product_id, _, day = j.key.partition(":")
    product = db.get(Product, int(product_id))
    shop = db.get(Shop, j.shop_id)
    if product is None or shop is None or product.shop_id != shop.id:
        return
    alerts.stockout_alert(db, shop, product, date.fromisoformat(day))


@job("alerts.expiry")
def alerts_expiry(db: Session, j: Job) -> None:
    batch = db.get(ProductBatch, int(j.key.removeprefix("expiry:")))
    shop = db.get(Shop, j.shop_id)
    if batch is None or shop is None or batch.shop_id != shop.id:
        return
    alerts.expiry_alert(db, shop, batch, signals.local_today(shop))


@job("alerts.morning")
def alerts_morning(db: Session, j: Job) -> None:
    shop = db.get(Shop, j.shop_id)
    if shop is None:
        return
    alerts.send_morning(db, shop, job_day(j, shop), force=j.key.startswith("manual-"))
