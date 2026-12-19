import asyncio
import logging
import re
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import utcnow, write_session
from app.events import emit
from app.models import Job

log = logging.getLogger(__name__)

JobFn = Callable[[Session, Job], None]
_REGISTRY: dict[str, JobFn] = {}
POLL_S = 0.5
_BOT_TOKEN = re.compile(r"bot\d+:[\w-]+")
SECRET_SETTINGS = [
    "TELEGRAM_BOT_TOKEN",
    "GROQ_API_KEY",
    "GEMINI_API_KEY",
    "SARVAM_API_KEY",
    "CRUSTDATA_API_KEY",
    "WHATSAPP_TOKEN",
    "WHATSAPP_APP_SECRET",
    "WHATSAPP_VERIFY_TOKEN",
]


def job(job_type: str) -> Callable[[JobFn], JobFn]:
    """Register fn(db, job); raising marks the attempt failed and schedules a retry.

    db holds the SQLite write lock from its first statement: call db.commit() before any
    llm.*, crustdata.post or other HTTP call (loaded rows stay usable after commit).
    """

    def register(fn: JobFn) -> JobFn:
        if job_type in _REGISTRY:
            raise ValueError(f"job type already registered: {job_type}")
        _REGISTRY[job_type] = fn
        return fn

    return register


def is_registered(job_type: str) -> bool:
    return job_type in _REGISTRY


def registered_types() -> list[str]:
    return sorted(_REGISTRY)


def enqueue(
    db: Session,
    shop_id: int,
    job_type: str,
    key: str | None = None,
    payload: dict | None = None,
    delay_s: float = 0,
) -> Job:
    """Idempotent on (shop_id, job_type, key): an existing row is returned unchanged."""
    key = key or uuid.uuid4().hex
    existing = _find(db, shop_id, job_type, key)
    if existing:
        return existing
    j = Job(
        shop_id=shop_id,
        job_type=job_type,
        key=key,
        payload=payload or {},
        run_after=utcnow() + timedelta(seconds=delay_s),
    )
    try:
        with db.begin_nested():
            db.add(j)
    except IntegrityError:
        return _find(db, shop_id, job_type, key)
    _emit_status(db, j)
    return j


def _find(db: Session, shop_id: int, job_type: str, key: str) -> Job | None:
    return db.scalar(
        select(Job).where(Job.shop_id == shop_id, Job.job_type == job_type, Job.key == key)
    )


def _emit_status(db: Session, j: Job) -> None:
    emit(db, j.shop_id, "job.updated", {"job_id": j.id, "job_type": j.job_type, "status": j.status})


def reset_running() -> int:
    """Jobs left `running` by a crash go back to pending."""
    with write_session() as db:
        n = db.execute(
            update(Job).where(Job.status == "running").values(status="pending", started_at=None)
        ).rowcount
        db.commit()
    return n


def _claim(limit: int, *, due_only: bool) -> list[int]:
    now = utcnow()
    with write_session() as db:
        q = select(Job.id).where(Job.status == "pending").order_by(Job.id).limit(limit)
        if due_only:
            q = q.where(Job.run_after <= now)
        ids = list(db.scalars(q))
        claimed = []
        for job_id in ids:
            j = db.get(Job, job_id)
            j.status, j.started_at = "running", now
            _emit_status(db, j)
            claimed.append(job_id)
        db.commit()
    return claimed


def _redact(text: str) -> str:
    text = _BOT_TOKEN.sub("bot<redacted>", text)
    for name in SECRET_SETTINGS:
        secret = getattr(settings, name, "")
        if secret and len(secret) >= 6:
            text = text.replace(secret, "<redacted>")
    return text


def _run(job_id: int) -> None:
    with write_session() as db:
        j = db.get(Job, job_id)
        if j is None:  # deleted with its shop while queued
            return
        fn = _REGISTRY.get(j.job_type)
        if fn is None:
            j.status, j.error, j.finished_at = "failed", f"unknown job type {j.job_type}", utcnow()
            _emit_status(db, j)
            db.commit()
            log.warning("job %s failed: unknown type %s", job_id, j.job_type)
            return
        db.commit()  # start fn without the write lock
        try:
            fn(db, j)
            j.status, j.finished_at, j.error = "done", utcnow(), None
            _emit_status(db, j)
            db.commit()
            return
        except Exception as exc:
            db.rollback()
            error = _redact(f"{type(exc).__name__}: {exc}")[:2000]
            log.warning("job %s (%s) failed: %s", job_id, j.job_type, error)
            log.debug("job %s traceback", job_id, exc_info=True)  # may contain secrets
        j = db.get(Job, job_id)
        if j is None:
            return
        j.attempts += 1
        j.error = error
        if j.attempts >= j.max_attempts:
            j.status, j.finished_at = "failed", utcnow()
        else:
            j.status = "pending"
            j.run_after = utcnow() + timedelta(seconds=2**j.attempts)
        _emit_status(db, j)
        db.commit()


def run_pending(max_rounds: int = 20) -> int:
    """Sync runner for tests/scripts: every pending job, ignoring run_after, incl. chained ones."""
    ran = 0
    for _ in range(max_rounds):
        ids = _claim(1000, due_only=False)
        if not ids:
            break
        for job_id in ids:
            _run(job_id)
        ran += len(ids)
    return ran


async def run_forever() -> None:
    loop = asyncio.get_running_loop()
    workers = max(1, settings.JOB_WORKERS)
    inflight: set[asyncio.Future] = set()
    with ThreadPoolExecutor(workers, thread_name_prefix="job") as pool:
        while True:
            try:
                free = workers - len(inflight)
                if free > 0:
                    for job_id in await asyncio.to_thread(_claim, free, due_only=True):
                        fut = loop.run_in_executor(pool, _run, job_id)
                        inflight.add(fut)
                        fut.add_done_callback(inflight.discard)
            except Exception:
                log.exception("job runner poll failed")
            await asyncio.sleep(POLL_S)
