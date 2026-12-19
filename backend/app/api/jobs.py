import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import jobs
from app.api.deps import current_shop, get_db
from app.models import Job, Shop

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class JobIn(BaseModel):
    job_type: str = Field(min_length=1, max_length=64)
    key: str | None = Field(None, max_length=128)
    payload: dict | None = None


@router.get("")
def list_jobs(
    limit: int = Query(50, ge=1, le=500),
    shop: Shop = Depends(current_shop),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Newest first."""
    rows = db.scalars(
        select(Job).where(Job.shop_id == shop.id).order_by(Job.id.desc()).limit(limit)
    )
    return [j.to_dict() for j in rows]


@router.get("/types")
def list_job_types() -> list[str]:
    """Registered job types, so the dashboard can hide buttons for features not installed."""
    return jobs.registered_types()


@router.post("")
def create_job(
    body: JobIn, shop: Shop = Depends(current_shop), db: Session = Depends(get_db)
) -> dict:
    """Unregistered job types 404 so the dashboard can hide their buttons."""
    if not jobs.is_registered(body.job_type):
        raise HTTPException(404, f"unknown job type {body.job_type}")
    job = jobs.enqueue(
        db,
        shop.id,
        body.job_type,
        key=body.key or f"manual-{uuid.uuid4().hex}",
        payload=body.payload,
    )
    db.commit()
    return job.to_dict()
