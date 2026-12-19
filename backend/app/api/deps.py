from collections.abc import Iterator

from fastapi import Depends, Header, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import db as database
from app.models import Shop


def get_db(request: Request) -> Iterator[Session]:
    """GET: deferred read session. Other methods: write session (BEGIN IMMEDIATE), because a
    deferred read upgraded to a write fails at once if another writer committed meanwhile."""
    make = database.session if request.method in ("GET", "HEAD") else database.write_session
    with make() as db:
        yield db


def resolve_shop(db: Session, shop_id: int | None) -> Shop:
    """The given shop, else the demo shop, else the first shop; 404 when none."""
    if shop_id is not None:
        shop = db.get(Shop, shop_id)
    else:
        shop = db.scalar(select(Shop).order_by(Shop.is_demo.desc(), Shop.id).limit(1))
    if shop is None:
        raise HTTPException(404, "shop not found")
    return shop


def current_shop(
    db: Session = Depends(get_db),
    x_shop_id: int | None = Header(None),
    shop_id: int | None = Query(None),
) -> Shop:
    """X-Shop-Id header or ?shop_id=. Commits so the route holds no lock or snapshot meanwhile."""
    shop = resolve_shop(db, x_shop_id or shop_id)
    db.commit()
    return shop
