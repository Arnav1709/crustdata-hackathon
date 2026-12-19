from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.chat import MessagesOut, handle_upload
from app.api.deps import current_shop, get_db
from app.features.demo.files import FILES, demo_dir
from app.features.demo.preload import counts, demo_shop, preload
from app.models import Shop

router = APIRouter(prefix="/api/demo", tags=["demo"])


class DemoFileOut(BaseModel):
    name: str
    kind: str
    size: int
    label: str


class SendIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class PreloadIn(BaseModel):
    reset: bool = True


class PreloadOut(BaseModel):
    shop_id: int
    products: int
    sales: int
    vendors: int
    signals: int
    status: Literal["created", "kept"]


@router.get("/files", response_model=list[DemoFileOut])
def list_files():
    folder = demo_dir()
    return [
        DemoFileOut(name=name, kind=kind, size=(folder / name).stat().st_size, label=label)
        for name, (kind, label) in FILES.items()
        if (folder / name).is_file()
    ]


@router.post("/send", response_model=MessagesOut)
def send_file(body: SendIn, shop: Shop = Depends(current_shop)):
    """Only names from the demo manifest; the request never builds a path of its own."""
    path = demo_dir() / body.name
    if body.name not in FILES or not path.is_file():
        raise HTTPException(404, "demo file not found")
    as_voice = FILES[body.name][0] == "voice"
    return {"messages": handle_upload(shop, path.read_bytes(), body.name, as_voice=as_voice)}


@router.post("/preload", response_model=PreloadOut)
def preload_demo(body: PreloadIn | None = None, db: Session = Depends(get_db)):
    reset = body.reset if body else True
    kept = not reset and demo_shop(db) is not None
    shop = preload(db, reset=reset)
    out = PreloadOut(shop_id=shop.id, status="kept" if kept else "created", **counts(db, shop.id))
    db.commit()
    return out
