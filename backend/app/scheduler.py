import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select

from app import jobs
from app.config import settings
from app.db import write_session
from app.models import Shop

log = logging.getLogger(__name__)

_DAILY: dict[str, tuple[int, int]] = {}
_scheduler: AsyncIOScheduler | None = None


def daily(job_type: str, hour: int, minute: int = 0) -> None:
    """Call at import time: daily at hour:minute (TIMEZONE), enqueue job_type per onboarded shop."""
    if job_type in _DAILY:
        raise ValueError(f"daily job already registered: {job_type}")
    _DAILY[job_type] = (hour, minute)


def enqueue_daily(job_type: str, day: date | None = None) -> int:
    """Enqueue job_type with key=<local date ISO> for every shop with onboarding_step == 'done'."""
    day = day or datetime.now(ZoneInfo(settings.TIMEZONE)).date()
    with write_session() as db:
        shop_ids = list(db.scalars(select(Shop.id).where(Shop.onboarding_step == "done")))
        for shop_id in shop_ids:
            jobs.enqueue(db, shop_id, job_type, key=day.isoformat())
        db.commit()
    log.info("daily %s enqueued for %d shops", job_type, len(shop_ids))
    return len(shop_ids)


def start() -> None:
    global _scheduler
    tz = ZoneInfo(settings.TIMEZONE)
    _scheduler = AsyncIOScheduler(timezone=tz)
    for job_type, (hour, minute) in _DAILY.items():
        _scheduler.add_job(
            enqueue_daily,
            CronTrigger(hour=hour, minute=minute, timezone=tz),
            args=[job_type],
            id=job_type,
            misfire_grace_time=3600,
            coalesce=True,
        )
    _scheduler.start()


def shutdown() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
    _scheduler = None
