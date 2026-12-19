"""(Re)creates the fully onboarded demo shop. Only ever deletes rows of the `is_demo` shop."""

from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.orm import Session

from app import jobs, matching, stock
from app.db import utcnow
from app.events import emit
from app.features.demo import catalog
from app.models import (
    Event,
    Job,
    Product,
    Sale,
    Shop,
    Signal,
    StockMovement,
    Upload,
    Vendor,
)


def demo_shop(db: Session) -> Shop | None:
    return db.scalar(select(Shop).where(Shop.is_demo.is_(True)).order_by(Shop.id).limit(1))


def preload(db: Session, *, reset: bool = True, today: date | None = None) -> Shop:
    """reset=False keeps an existing demo shop untouched. Caller commits."""
    shop = demo_shop(db)
    if shop is not None and not reset:
        return shop
    today = today or date.today()
    if shop is None:
        shop = Shop(is_demo=True)
        db.add(shop)
        db.flush()
    _wipe(db, shop)
    _set_profile(db, shop)
    _add_products(db, shop, today)
    _add_vendors_and_signals(db, shop, today)
    jobs.enqueue(db, shop.id, "forecast.refresh", payload={"product_ids": None})
    jobs.enqueue(db, shop.id, "vendors.seed_demo", payload={"order": True})
    db.flush()
    return shop


def _wipe(db: Session, shop: Shop) -> None:
    marker = emit(db, shop.id, "shop.updated", {"fields": ["demo_reset"]})
    # Products cascade to aliases, batches, movements, sales, forecasts and quotes.
    for model in (Product, Upload, Signal):
        db.execute(delete(model).where(model.shop_id == shop.id))
    # Crustdata vendors stay cached so a rehearsal does not spend credits again.
    vendors = Vendor.shop_id == shop.id
    db.execute(delete(Vendor).where(vendors, Vendor.source != "crustdata"))
    db.execute(update(Vendor).where(vendors).values(is_supplier=False))
    db.execute(delete(Job).where(Job.shop_id == shop.id, Job.status != "running"))
    # Keep the marker so SQLite never reuses an event id the dashboard has already seen.
    db.execute(delete(Event).where(Event.shop_id == shop.id, Event.id < marker.id))
    db.expire_all()


def _set_profile(db: Session, shop: Shop) -> None:
    fields = dict(catalog.SHOP)
    if db.scalar(select(Shop.id).where(Shop.phone == fields["phone"], Shop.id != shop.id)):
        fields["phone"] = None
    for name, value in fields.items():
        setattr(shop, name, value)
    shop.onboarding_step = "done"
    shop.chat_state = {}
    shop.is_demo = True
    shop.meta = {**(shop.meta or {}), "alerts_enabled": True}


def _add_products(db: Session, shop: Shop, today: date) -> dict[str, Product]:
    history = catalog.sales_history(today)
    opening = catalog.opening_stock(today, history)
    products: dict[str, Product] = {}
    movements = []
    for item in catalog.CATALOG:
        batches = opening[item.name]
        qty = sum(b.qty for b in batches)
        product = stock.create_product(
            db,
            shop.id,
            item.name,
            category=item.category,
            unit=item.unit,
            stock_qty=qty,
            unit_cost=item.cost,
            sell_price=item.price,
            lead_time_days=3,
        )
        products[item.name] = product
        for b in batches:
            stock.add_batch(db, product, b.qty, expiry=b.expiry, batch_no=b.batch_no)
        for alias in item.aliases:
            matching.save_alias(db, shop.id, alias, product.id)
        movements.append(
            {
                "shop_id": shop.id,
                "product_id": product.id,
                "delta": qty,
                "qty_after": qty,
                "reason": "opening",
                "source": "demo",
                "created_at": _at(today - timedelta(days=catalog.HISTORY_DAYS + 1)),
            }
        )
    db.execute(insert(StockMovement), movements)
    # Bulk insert: 3,600 history rows through stock.record_sale would cost ~1 s of flushes.
    db.execute(
        insert(Sale),
        [
            {
                "shop_id": shop.id,
                "product_id": products[item.name].id,
                "day": day,
                "qty": qty,
                "amount": round(qty * item.price, 2),
                "source": "demo",
                "created_at": _at(day),
            }
            for day, item, qty in history
        ],
    )
    for name, qty in catalog.morning_sales(today, history).items():
        item = catalog.by_name()[name]
        db.add(
            Sale(
                shop_id=shop.id,
                product_id=products[name].id,
                day=today,
                qty=qty,
                amount=round(qty * item.price, 2),
                source="demo",
            )
        )
    return products


def _add_vendors_and_signals(db: Session, shop: Shop, today: date) -> None:
    now = utcnow()
    for s in catalog.SUPPLIERS:
        db.add(Vendor(shop_id=shop.id, is_supplier=True, source="saved", fetched_at=now, **s))
    for s in catalog.SIGNALS:
        fields = {k: v for k, v in s.items() if k != "days"}
        ends = today + timedelta(days=s["days"] - 1)
        db.add(Signal(shop_id=shop.id, day=today, starts=today, ends=ends, **fields))


def _at(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 12)


def counts(db: Session, shop_id: int) -> dict[str, int]:
    def n(model) -> int:
        return db.scalar(select(func.count()).select_from(model).where(model.shop_id == shop_id))

    return {
        "products": n(Product),
        "sales": n(Sale),
        "vendors": n(Vendor),
        "signals": n(Signal),
    }
