from sqlalchemy.orm import Session

from app.features.ingest import service
from app.jobs import job
from app.models import Job


@job("ingest.parse")
def parse_upload(db: Session, j: Job) -> None:
    try:
        service.parse(db, j)
    except Exception:
        if j.attempts + 1 >= j.max_attempts:
            service.fail_job(db, j)
        raise
