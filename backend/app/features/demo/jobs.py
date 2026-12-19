from sqlalchemy.orm import Session

from app.features.demo.preload import preload
from app.jobs import job
from app.models import Job


@job("demo.preload")
def preload_job(db: Session, job: Job) -> None:
    preload(db, reset=job.payload.get("reset", True))
