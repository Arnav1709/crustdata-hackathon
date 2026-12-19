from sqlalchemy.orm import Session

from app.config import settings
from app.features.forecasting import service
from app.jobs import job
from app.models import Job
from app.scheduler import daily


def _product_ids(payload: dict) -> list[int] | None:
    ids = (payload or {}).get("product_ids")
    if not isinstance(ids, list):
        return None
    return [int(i) for i in ids if isinstance(i, int | str) and str(i).isdigit()]


@job("forecast.refresh")
def refresh(db: Session, job: Job) -> None:
    service.refresh(db, job.shop_id, _product_ids(job.payload))


@job("forecast.nightly")
def nightly(db: Session, job: Job) -> None:
    service.refresh(db, job.shop_id, None)


daily("forecast.nightly", settings.NIGHTLY_FORECAST_HOUR)
