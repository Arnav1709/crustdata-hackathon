from sqlalchemy.orm import Session

from app.features.ingest import service
from app.jobs import job
from app.models import Job


@job("ingest.parse")
def parse_upload(db: Session, j: Job) -> None:
    service.parse(db, j)
