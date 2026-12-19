from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, defer

from app.agent import outbox
from app.api.deps import current_shop, get_db
from app.features.ingest import service
from app.features.ingest.rows import KINDS
from app.models import Product, Shop, Upload, iso

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

MAX_DETAIL_ROWS = 500


class UploadOut(BaseModel):
    id: int
    kind: str
    status: str
    filename: str | None
    mime: str | None
    size: int | None
    error: str | None
    summary: dict | None
    created_at: str | None
    confirmed_at: str | None


class UploadDetailOut(UploadOut):
    rows: list[dict]
    rows_total: int


class ConfirmIn(BaseModel):
    picks: dict[int, int | Literal["new", "skip"]] = {}
    kind: Literal["inventory", "sales_history", "daily_sales", "stock_received"] | None = None


def _out(upload: Upload) -> dict:
    return {
        **{
            f: getattr(upload, f)
            for f in ("id", "kind", "status", "filename", "mime", "size", "error", "summary")
        },
        "created_at": iso(upload.created_at),
        "confirmed_at": iso(upload.confirmed_at),
    }


def _detail(upload: Upload) -> dict:
    parsed = upload.parsed or {}
    rows, picks = parsed.get("rows") or [], parsed.get("picks") or {}
    shown = [
        {**r, "decision": service.decide(r, picks, upload.kind)} for r in rows[:MAX_DETAIL_ROWS]
    ]
    return {**_out(upload), "rows": shown, "rows_total": len(rows)}


def _owned(db: Session, shop: Shop, upload_id: int) -> Upload:
    upload = db.get(Upload, upload_id)
    if upload is None or upload.shop_id != shop.id:
        raise HTTPException(404, "upload not found")
    return service.batch_primary(db, upload)


@router.get("", response_model=list[UploadOut])
def list_uploads(
    limit: int = Query(30, ge=1, le=100),
    shop: Shop = Depends(current_shop),
    db: Session = Depends(get_db),
):
    """Newest first; a photo batch is listed once (its first page)."""
    firsts = select(func.min(Upload.id)).where(Upload.shop_id == shop.id).group_by(Upload.batch_key)
    rows = db.scalars(
        select(Upload)
        .options(defer(Upload.parsed))
        .where(Upload.shop_id == shop.id, or_(Upload.batch_key.is_(None), Upload.id.in_(firsts)))
        .order_by(Upload.id.desc())
        .limit(limit)
    )
    return [_out(u) for u in rows]


@router.get("/{upload_id}", response_model=UploadDetailOut)
def get_upload(upload_id: int, shop: Shop = Depends(current_shop), db: Session = Depends(get_db)):
    return _detail(_owned(db, shop, upload_id))


@router.post("/{upload_id}/confirm", response_model=UploadDetailOut)
def confirm_upload(
    upload_id: int,
    body: ConfirmIn,
    shop: Shop = Depends(current_shop),
    db: Session = Depends(get_db),
):
    upload = _owned(db, shop, upload_id)
    if upload.status != "review":
        raise HTTPException(409, f"upload is {upload.status}")
    if body.kind:
        service.set_kind(db, shop, upload, body.kind)
    if upload.kind not in KINDS:
        raise HTTPException(422, "choose what kind of file this is")
    rows = upload.parsed["rows"]
    for row, choice in body.picks.items():
        if not 0 <= row < len(rows):
            raise HTTPException(422, f"no row {row}")
        if isinstance(choice, int):
            product = db.get(Product, choice)
            if product is None or product.shop_id != shop.id:
                raise HTTPException(404, "product not found")
        service.pick(db, shop, upload, row, choice)
    service.clear_pending_name(shop, upload)
    outbox.deliver(db, shop, service.confirm(db, shop, upload))
    db.commit()
    return _detail(upload)


@router.post("/{upload_id}/cancel", response_model=UploadOut)
def cancel_upload(
    upload_id: int, shop: Shop = Depends(current_shop), db: Session = Depends(get_db)
):
    upload = _owned(db, shop, upload_id)
    if upload.status not in service.OPEN:
        raise HTTPException(409, f"upload is {upload.status}")
    service.clear_pending_name(shop, upload)
    service.cancel(db, shop, upload)
    db.commit()
    return _out(upload)
