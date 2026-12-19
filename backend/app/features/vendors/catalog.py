"""Demo vendor catalog: fictional wholesalers with a price for every item and a lead time."""

import hashlib
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import utcnow
from app.features.vendors.quotes import tr
from app.features.vendors.replies import name_variants
from app.features.vendors.search import normalize_phone
from app.matching import normalize
from app.models import Product, Shop, Vendor

PREFIX = "demo:"
# Fake +91 90000… numbers; DEMO_VENDOR_PHONE replaces Mahesh's for live tests.
VENDORS = [
    {
        "key": "mahesh",
        "name": "Mahesh Traders",
        "contact_name": "Mahesh Gupta",
        "contact_title": "Proprietor",
        "phone": "+919000000101",
        "distance_km": 2.4,
        "factor": 0.94,
        "lead_hours": 6,
    },
    {
        "key": "balaji",
        "name": "Balaji Wholesale Agencies",
        "contact_name": "Suresh Patil",
        "contact_title": "Owner",
        "phone": "+919000000102",
        "distance_km": 6.1,
        "factor": 0.96,
        "lead_hours": 30,
    },
    {
        "key": "omsai",
        "name": "Om Sai Distributors",
        "contact_name": "Anil Jain",
        "contact_title": "Partner",
        "phone": "+919000000103",
        "distance_km": 1.2,
        "factor": 1.02,
        "lead_hours": 4,
    },
]
HI_MONTHS = "जन फ़र मार्च अप्रैल मई जून जुल अग सित अक्टू नव दिस".split()


@dataclass
class Offer:
    vendor: Vendor
    price: float
    total: float
    lead_hours: int
    late: bool


def seed(db: Session, shop: Shop) -> list[Vendor]:
    """Upserts the catalog vendors for the shop (idempotent; refreshes the override phone)."""
    existing = {v.crustdata_company_id: v for v in vendors(db, shop)}
    out = []
    for spec in VENDORS:
        key = PREFIX + spec["key"]
        v = existing.get(key) or Vendor(
            shop_id=shop.id, crustdata_company_id=key, name=spec["name"]
        )
        phone = spec["phone"]
        if spec["key"] == "mahesh" and settings.DEMO_VENDOR_PHONE:
            phone = normalize_phone(settings.DEMO_VENDOR_PHONE) or phone
        v.name, v.city, v.phone = spec["name"], shop.city, phone
        v.contact_name, v.contact_title = spec["contact_name"], spec["contact_title"]
        v.distance_km = spec["distance_km"]
        v.lead_time_days = max(1, math.ceil(spec["lead_hours"] / 24))
        v.source, v.fetched_at = "demo", utcnow()
        v.meta = {
            **(v.meta or {}),
            "catalog": spec["key"],
            "price_factor": spec["factor"],
            "lead_hours": spec["lead_hours"],
        }
        db.add(v)
        out.append(v)
    db.flush()
    return out


def vendors(db: Session, shop: Shop) -> list[Vendor]:
    rows = db.scalars(
        select(Vendor)
        .where(Vendor.shop_id == shop.id, Vendor.crustdata_company_id.like(PREFIX + "%"))
        .order_by(Vendor.id)
    )
    return list(rows)


def price(vendor: Vendor, product: Product) -> float | None:
    """Vendor factor × the item's cost, ±3 % per vendor-item pair, to the nearest 50 paise."""
    factor = (vendor.meta or {}).get("price_factor")
    base = product.unit_cost or (product.sell_price or 0) * 0.8
    if not factor or not base:
        return None
    seed_text = f"{vendor.crustdata_company_id}|{normalize(product.name)}".encode()
    jitter = int(hashlib.sha256(seed_text).hexdigest()[:4], 16) / 0xFFFF * 0.06 - 0.03
    return max(0.5, round(base * factor * (1 + jitter) * 2) / 2)


def lead_hours(vendor: Vendor) -> int:
    hours = (vendor.meta or {}).get("lead_hours")
    return int(hours) if hours else (vendor.lead_time_days or 3) * 24


def offers(
    db: Session, shop: Shop, product: Product, qty: float, days_left: float | None
) -> list[Offer]:
    """Catalog vendors that price the item: on time first, then cheapest."""
    out = []
    for v in vendors(db, shop):
        p = price(v, product)
        if p is None:
            continue
        hours = lead_hours(v)
        late = days_left is not None and hours > days_left * 24
        out.append(Offer(v, p, round(p * qty, 2), hours, late))
    return sorted(out, key=lambda o: (o.late, o.total, o.vendor.id))


def short_name(vendor: Vendor) -> str:
    names = name_variants(vendor.name, None)
    return names[1] if len(names) > 1 else vendor.name


def lead_text(shop: Shop, hours: int) -> str:
    if hours < 24:
        return tr(shop, f"{hours} h", f"{hours} घंटे")
    days = math.ceil(hours / 24)
    return tr(shop, f"{days} d", f"{days} दिन")


def eta_text(shop: Shop, eta: datetime) -> str:
    """'today, 6:00 PM' / 'आज शाम 6:00 बजे' in the shop's time zone."""
    tz = ZoneInfo(shop.timezone or settings.TIMEZONE)
    local = eta.astimezone(tz)
    days = (local.date() - datetime.now(tz).date()).days
    hour = local.hour % 12 or 12
    if shop.language != "hi":
        day = {0: "today", 1: "tomorrow"}.get(days, local.strftime("%a %d %b"))
        return f"{day}, {hour}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"
    day = {0: "आज", 1: "कल"}.get(days, f"{local.day} {HI_MONTHS[local.month - 1]}")
    h = local.hour
    part = "रात" if h < 4 or h >= 20 else "सुबह" if h < 12 else "दोपहर" if h < 16 else "शाम"
    return f"{day} {part} {hour}:{local.minute:02d} बजे"


def eta_after(hours: int, now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)) + timedelta(hours=hours)
