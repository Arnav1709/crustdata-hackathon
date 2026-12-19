from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import current_shop, get_db
from app.events import emit
from app.models import Shop

router = APIRouter(prefix="/api", tags=["shops"])


class ShopOut(BaseModel):
    id: int
    name: str | None
    shop_type: str | None
    phone: str | None
    city: str | None
    lat: float | None
    lng: float | None
    language: str
    timezone: str
    onboarding_step: str
    is_demo: bool
    telegram_linked: bool


class ShopIn(BaseModel):
    name: str | None = None


class ShopPatch(BaseModel):
    name: str | None = None
    shop_type: (
        Literal[
            "pharmacy",
            "kirana",
            "general",
            "electrical",
            "shoes",
            "clothing",
            "hardware",
            "other",
            "",
        ]
        | None
    ) = None
    phone: str | None = None
    city: str | None = None
    lat: float | None = None
    lng: float | None = None
    language: Literal["hi", "en", ""] | None = None


def shop_out(shop: Shop) -> ShopOut:
    return ShopOut(
        **{f: getattr(shop, f) for f in ShopOut.model_fields if f != "telegram_linked"},
        telegram_linked=bool(shop.telegram_chat_id),
    )


@router.get("/shops", response_model=list[ShopOut])
def list_shops(db: Session = Depends(get_db)):
    return [shop_out(s) for s in db.scalars(select(Shop).order_by(Shop.id))]


@router.post("/shops", response_model=ShopOut)
def create_shop(body: ShopIn, db: Session = Depends(get_db)):
    shop = Shop(name=body.name, onboarding_step="name")
    db.add(shop)
    db.flush()
    emit(db, shop.id, "shop.updated", {"fields": ["created"]})
    db.commit()
    return shop_out(shop)


@router.get("/shop", response_model=ShopOut)
def get_shop(shop: Shop = Depends(current_shop)):
    return shop_out(shop)


@router.patch("/shop", response_model=ShopOut)
def patch_shop(body: ShopPatch, shop: Shop = Depends(current_shop), db: Session = Depends(get_db)):
    fields = body.model_dump(exclude_unset=True)
    fields = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in fields.items()}
    for name in ("language", "shop_type"):  # blank means unchanged for these
        if name in fields and fields[name] is None:
            del fields[name]
    for name, value in fields.items():
        setattr(shop, name, value)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "phone already used by another shop") from None
    emit(db, shop.id, "shop.updated", {"fields": sorted(fields)})
    db.commit()
    return shop_out(shop)
