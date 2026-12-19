import io
from datetime import datetime
from typing import Literal

import qrcode
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import outbox
from app.api.deps import current_shop, get_db
from app.features.vendors import catalog, orders, quotes, replies
from app.features.vendors.jobs import search_running, start_search
from app.models import Product, QuoteRequest, Shop, Vendor

vendors_router = APIRouter(prefix="/api/vendors", tags=["vendors"])
quotes_router = APIRouter(prefix="/api/quotes", tags=["quotes"])
# Not shop-scoped: the unguessable token is the credential (opened on the shopkeeper's phone).
pay_router = APIRouter(prefix="/api/pay", tags=["pay"])


class VendorOut(BaseModel):
    id: int
    name: str
    city: str | None
    address: str | None
    distance_km: float | None
    within_km: int | None
    website: str | None
    contact_name: str | None
    contact_title: str | None
    phone: str | None
    upi_vpa: str | None
    lead_time_days: int | None
    is_supplier: bool
    categories: list[str]
    source: str
    fetched_at: datetime | None


class VendorPatch(BaseModel):
    upi_vpa: str | None = Field(None, max_length=330)
    is_supplier: bool | None = None


class SearchIn(BaseModel):
    product_id: int
    quantity: float | None = Field(None, gt=0, le=100_000)


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ActionIn(BaseModel):
    action: Literal["approve", "confirm", "cancel", "paid", "delivered"]


class QuoteOut(BaseModel):
    id: int
    product: dict
    vendor: dict
    quantity: float
    status: str
    price_per_unit: float | None
    delivery_days: int | None
    total: float | None
    late: bool
    stated_total: float | None
    reply_raw: str | None
    wa_link: str | None
    upi_link: str | None
    created_at: datetime
    replied_at: datetime | None
    ordered_at: datetime | None
    paid_at: datetime | None
    expires_at: datetime | None
    eta: datetime | None
    pay_url: str | None


class PriceVendor(BaseModel):
    id: int
    name: str
    contact_name: str | None
    lead_hours: int


class PriceRow(BaseModel):
    product_id: int
    name: str
    unit: str
    days_left: float | None
    prices: dict[int, float]


class PriceListOut(BaseModel):
    vendors: list[PriceVendor]
    items: list[PriceRow]


class PayItem(BaseModel):
    name: str
    unit: str | None
    quantity: float
    price_per_unit: float | None
    total: float | None


class PayOut(BaseModel):
    ref: str
    status: str
    shop_name: str | None
    language: str
    vendor: dict
    items: list[PayItem]
    amount: float | None
    payee: str
    eta: datetime
    eta_text: str
    upi_link: str | None


def _vendor_out(v: Vendor) -> VendorOut:
    return VendorOut(
        **{f: getattr(v, f) for f in VendorOut.model_fields if hasattr(v, f)},
        within_km=(v.meta or {}).get("within_km"),
    )


def _quote_out(db: Session, shop: Shop, q: QuoteRequest, left: dict) -> QuoteOut:
    product = db.get(Product, q.product_id)
    vendor = db.get(Vendor, q.vendor_id)
    if product.id not in left:
        left[product.id] = quotes.days_left(db, product)
    days = left[product.id]
    return QuoteOut(
        id=q.id,
        product={"id": product.id, "name": product.name, "unit": product.unit},
        vendor={
            "id": vendor.id,
            "name": vendor.name,
            "phone": vendor.phone,
            "contact_name": vendor.contact_name,
            "upi_vpa": vendor.upi_vpa,
            "is_supplier": vendor.is_supplier,
        },
        quantity=q.quantity,
        status=quotes.effective_status(q),
        price_per_unit=q.price_per_unit,
        delivery_days=q.delivery_days,
        total=q.total,
        late=days is not None and q.delivery_days is not None and q.delivery_days > days,
        stated_total=quotes.stated_total(q),
        reply_raw=q.reply_raw,
        wa_link=quotes.quote_wa_link(shop, q, vendor, product),
        upi_link=quotes.quote_upi_link(q, vendor, product),
        created_at=q.created_at,
        replied_at=q.replied_at,
        ordered_at=q.ordered_at,
        paid_at=q.paid_at,
        expires_at=q.expires_at,
        eta=orders.eta(q),
        pay_url=orders.pay_url(q) if (q.meta or {}).get("pay_token") else None,
    )


def _owned(db: Session, model, id: int, shop: Shop):
    row = db.get(model, id)
    if row is None or row.shop_id != shop.id:
        raise HTTPException(404, f"{model.__name__.lower()} not found")
    return row


@vendors_router.get("", response_model=list[VendorOut])
def list_vendors(shop: Shop = Depends(current_shop), db: Session = Depends(get_db)):
    rows = db.scalars(select(Vendor).where(Vendor.shop_id == shop.id))
    return [_vendor_out(v) for v in _ordered(rows)]


def _ordered(rows) -> list[Vendor]:
    return sorted(
        rows, key=lambda v: (not v.is_supplier, not v.phone, (v.meta or {}).get("rank", 999), v.id)
    )


@vendors_router.get("/prices", response_model=PriceListOut)
def price_list(shop: Shop = Depends(current_shop), db: Session = Depends(get_db)):
    """Demo catalog prices per item, items that run out soonest first."""
    vendors = catalog.vendors(db, shop)
    items = []
    for p in db.scalars(select(Product).where(Product.shop_id == shop.id)) if vendors else []:
        prices = {v.id: catalog.price(v, p) for v in vendors}
        items.append(
            PriceRow(
                product_id=p.id,
                name=p.name,
                unit=p.unit,
                days_left=quotes.days_left(db, p),
                prices={k: v for k, v in prices.items() if v is not None},
            )
        )
    items.sort(key=lambda r: (r.days_left is None, r.days_left or 0, r.name))
    return PriceListOut(
        vendors=[
            PriceVendor(
                id=v.id,
                name=v.name,
                contact_name=v.contact_name,
                lead_hours=catalog.lead_hours(v),
            )
            for v in vendors
        ],
        items=items,
    )


@vendors_router.patch("/{vendor_id}", response_model=VendorOut)
def patch_vendor(
    vendor_id: int,
    body: VendorPatch,
    shop: Shop = Depends(current_shop),
    db: Session = Depends(get_db),
):
    vendor = _owned(db, Vendor, vendor_id, shop)
    if "upi_vpa" in body.model_fields_set:
        vpa = quotes.valid_vpa(body.upi_vpa or "")
        if body.upi_vpa and vpa is None:
            raise HTTPException(422, "invalid UPI ID")
        vendor.upi_vpa = vpa
    if body.is_supplier is not None:
        vendor.is_supplier = body.is_supplier
    db.commit()
    return _vendor_out(vendor)


@vendors_router.post("/search")
def search_vendors(
    body: SearchIn, shop: Shop = Depends(current_shop), db: Session = Depends(get_db)
) -> dict:
    product = _owned(db, Product, body.product_id, shop)
    if search_running(db, shop.id, product.id):
        return {"status": "running"}
    j = start_search(db, shop, product, body.quantity, None)
    db.commit()
    return {"status": "queued", "job_id": j.id}


@quotes_router.get("", response_model=list[QuoteOut])
def list_quotes(
    status: str | None = Query(None),
    product_id: int | None = Query(None),
    limit: int = Query(200, ge=1, le=500),
    shop: Shop = Depends(current_shop),
    db: Session = Depends(get_db),
):
    """Newest first. Expiry is computed on read, so `expired` also matches stored drafted/sent."""
    q = select(QuoteRequest).where(QuoteRequest.shop_id == shop.id)
    if product_id is not None:
        q = q.where(QuoteRequest.product_id == product_id)
    wanted = set(status.split(",")) if status else None
    if wanted:
        stored = wanted | (set(quotes.AWAITING) if "expired" in wanted else set())
        q = q.where(QuoteRequest.status.in_(stored))
    left: dict = {}
    rows = db.scalars(q.order_by(QuoteRequest.id.desc()).limit(limit))
    return [
        out
        for out in (_quote_out(db, shop, r, left) for r in rows)
        if wanted is None or out.status in wanted
    ]


@quotes_router.post("/{quote_id}/reply", response_model=QuoteOut)
def post_reply(
    quote_id: int, body: ReplyIn, shop: Shop = Depends(current_shop), db: Session = Depends(get_db)
):
    q = _owned(db, QuoteRequest, quote_id, shop)
    product = db.get(Product, q.product_id)
    db.commit()  # parse may call the LLM
    text = body.text.strip()
    parsed = replies.parse(
        text,
        product_name=product.name,
        quantity=q.quantity,
        unit=product.unit,
        unit_cost=product.unit_cost,
    )
    if parsed is None and not replies.unavailable(text):
        raise HTTPException(422, "no price found in the reply")
    parsed = parsed or {"price_per_unit": None, "total": None, "delivery_days": None}
    try:
        quotes.record_reply(db, q, text, parsed, product)
    except quotes.IllegalTransition as exc:
        raise HTTPException(409, f"quote is {exc.current}") from exc
    outbox.deliver(db, shop, [quotes.comparison_reply(db, shop, product)])
    db.commit()
    return _quote_out(db, shop, q, {})


@quotes_router.post("/{quote_id}/action", response_model=QuoteOut)
def quote_action(
    quote_id: int, body: ActionIn, shop: Shop = Depends(current_shop), db: Session = Depends(get_db)
):
    q = _owned(db, QuoteRequest, quote_id, shop)
    vendor = db.get(Vendor, q.vendor_id)
    product = db.get(Product, q.product_id)
    try:
        if body.action == "approve":
            quotes.approve(db, q)
        elif body.action == "confirm":
            quotes.confirm(db, shop, q, vendor, product)
        elif body.action == "cancel":
            quotes.cancel(db, q)
        elif body.action == "delivered":
            orders.mark_delivered(db, q, source="web")
        else:
            quotes.mark_paid(db, q)
    except quotes.IllegalTransition as exc:
        raise HTTPException(409, f"quote is {exc.current}") from exc
    db.commit()
    return _quote_out(db, shop, q, {})


@quotes_router.get("/{quote_id}/upi.png")
def upi_qr(quote_id: int, shop: Shop = Depends(current_shop), db: Session = Depends(get_db)):
    q = _owned(db, QuoteRequest, quote_id, shop)
    link = quotes.quote_upi_link(q, db.get(Vendor, q.vendor_id), db.get(Product, q.product_id))
    if link is None:
        raise HTTPException(404, "no UPI payment for this quote")
    buf = io.BytesIO()
    qrcode.make(link, box_size=8, border=2).save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


def _pay_order(db: Session, token: str) -> QuoteRequest:
    order = orders.by_token(db, token)
    if order is None:
        raise HTTPException(404, "payment link not found")
    return order


@pay_router.get("/{token}", response_model=PayOut)
def get_payment(token: str, db: Session = Depends(get_db)):
    return orders.pay_view(db, _pay_order(db, token))


@pay_router.post("/{token}/confirm", response_model=PayOut)
def confirm_payment(token: str, db: Session = Depends(get_db)):
    """Demo confirmation (no UPI callback): marks paid and places the order once."""
    order = _pay_order(db, token)
    try:
        orders.confirm_payment(db, order)
    except quotes.IllegalTransition as exc:
        raise HTTPException(409, f"order is {exc.current}") from exc
    db.commit()
    return orders.pay_view(db, order)


router = APIRouter()
router.include_router(vendors_router)
router.include_router(quotes_router)
router.include_router(pay_router)
