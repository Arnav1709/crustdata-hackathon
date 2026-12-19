import asyncio
from datetime import date

import pytest

from app import jobs, scheduler
from app.models import Job, Shop


def test_same_key_runs_once(db, shop, run_jobs):
    calls = []
    jobs.job("t.count")(lambda db_, job: calls.append(job.payload))
    first = jobs.enqueue(db, shop.id, "t.count", key="k", payload={"n": 1})
    second = jobs.enqueue(db, shop.id, "t.count", key="k", payload={"n": 2})
    db.commit()
    assert first.id == second.id
    assert run_jobs() == 1
    jobs.enqueue(db, shop.id, "t.count", key="k")
    db.commit()
    assert run_jobs() == 0
    assert calls == [{"n": 1}]


def test_default_key_is_unique(db, shop):
    a = jobs.enqueue(db, shop.id, "t.x")
    b = jobs.enqueue(db, shop.id, "t.x")
    assert a.key != b.key and len(a.key) == 32


def test_retries_three_times_then_failed(db, shop, run_jobs, events_of):
    attempts = []

    @jobs.job("t.flaky")
    def flaky(db_, job):
        attempts.append(job.attempts)
        raise ValueError("vendor down")

    j = jobs.enqueue(db, shop.id, "t.flaky")
    db.commit()
    run_jobs()
    db.refresh(j)
    assert attempts == [0, 1, 2]
    assert (j.status, j.attempts, j.error) == ("failed", 3, "ValueError: vendor down")
    statuses = [e["status"] for e in events_of("job.updated")]
    assert statuses == ["pending", "running", "pending", "running", "pending", "running", "failed"]


def test_failed_attempt_backs_off(db, shop):
    @jobs.job("t.fail_once")
    def fail_once(db_, job):
        raise RuntimeError("x")

    j = jobs.enqueue(db, shop.id, "t.fail_once")
    db.commit()
    jobs._run(jobs._claim(10, due_only=True)[0])
    db.refresh(j)
    assert j.status == "pending" and j.attempts == 1
    assert jobs._claim(10, due_only=True) == []  # not due for 2 s


def test_job_writes_roll_back_on_failure(db, shop, run_jobs):
    @jobs.job("t.half")
    def half(db_, job):
        db_.get(Shop, job.shop_id).name = "changed"
        db_.flush()
        raise RuntimeError("x")

    jobs.enqueue(db, shop.id, "t.half")
    db.commit()
    run_jobs()
    assert db.get(Shop, shop.id).name == "Priya Test Pharmacy"


def test_unknown_type_fails(db, shop, run_jobs):
    j = jobs.enqueue(db, shop.id, "t.nobody")
    db.commit()
    run_jobs()
    db.refresh(j)
    assert j.status == "failed" and "unknown job type" in j.error


def test_running_reset_on_startup(db, shop):
    db.add(Job(shop_id=shop.id, job_type="t.x", key="stuck", status="running"))
    db.commit()
    assert jobs.reset_running() == 1
    assert db.query(Job).one().status == "pending"


def test_chained_enqueue_runs_in_same_run_pending(db, shop, run_jobs):
    order = []

    @jobs.job("t.first")
    def first(db_, job):
        order.append("first")
        jobs.enqueue(db_, job.shop_id, "t.second", payload={"from": job.id}, delay_s=3)

    @jobs.job("t.second")
    def second(db_, job):
        order.append("second")

    jobs.enqueue(db, shop.id, "t.first")
    db.commit()
    assert run_jobs() == 2
    assert order == ["first", "second"]


def test_duplicate_job_type_raises():
    jobs.job("t.dupjob")(lambda d, j: None)
    with pytest.raises(ValueError):
        jobs.job("t.dupjob")(lambda d, j: None)


@pytest.mark.anyio
async def test_run_forever_picks_up_due_jobs(db, shop, monkeypatch):
    monkeypatch.setattr(jobs, "POLL_S", 0.01)
    done = asyncio.Event()
    loop = asyncio.get_running_loop()
    jobs.job("t.bg")(lambda db_, job: loop.call_soon_threadsafe(done.set))
    jobs.enqueue(db, shop.id, "t.bg")
    db.commit()
    task = asyncio.create_task(jobs.run_forever())
    try:
        await asyncio.wait_for(done.wait(), 2)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_daily_enqueues_one_per_onboarded_shop_per_date(db, shop):
    db.add_all(
        [Shop(name="new", onboarding_step="stock"), Shop(name="done2", onboarding_step="done")]
    )
    db.commit()
    scheduler.daily("t.morning", 8)
    day = date(2026, 12, 19)
    assert scheduler.enqueue_daily("t.morning", day) == 2
    assert scheduler.enqueue_daily("t.morning", day) == 2
    rows = db.query(Job).filter_by(job_type="t.morning").all()
    assert len(rows) == 2 and {r.key for r in rows} == {"2026-12-19"}
    scheduler.enqueue_daily("t.morning", date(2026, 12, 20))
    db.commit()
    assert db.query(Job).filter_by(job_type="t.morning").count() == 4
    with pytest.raises(ValueError):
        scheduler.daily("t.morning", 9)


@pytest.mark.anyio
async def test_scheduler_registers_cron_jobs():
    scheduler.daily("t.cron", 6, 30)
    scheduler.start()
    try:
        trigger = scheduler._scheduler.get_job("t.cron").trigger
        assert str(trigger) == "cron[hour='6', minute='30']"
    finally:
        scheduler.shutdown()


def test_jobs_api(client, db, shop):
    jobs.job("t.api")(lambda db_, job: None)
    assert client.post("/api/jobs", json={"job_type": "t.missing"}).status_code == 404
    created = client.post("/api/jobs", json={"job_type": "t.api", "payload": {"a": 1}}).json()
    assert created["key"].startswith("manual-") and created["status"] == "pending"
    assert created["payload"] == {"a": 1}
    listed = client.get("/api/jobs").json()
    assert [j["id"] for j in listed] == [created["id"]]


def test_job_error_redacts_tokens(db, shop, run_jobs, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "GROQ_API_KEY", "gsk_supersecret")

    @jobs.job("t.leaky")
    def leaky(db_, job):
        raise RuntimeError(
            "GET https://api.telegram.org/bot123456:AAH-x_y/getFile key gsk_supersecret"
        )

    j = jobs.enqueue(db, shop.id, "t.leaky")
    db.commit()
    run_jobs()
    db.refresh(j)
    assert "bot<redacted>/getFile" in j.error and "<redacted>" in j.error
    assert "AAH" not in j.error and "gsk_supersecret" not in j.error


def test_run_skips_deleted_job(db, shop):
    j = jobs.enqueue(db, shop.id, "t.gone")
    db.commit()
    db.delete(shop)
    db.commit()
    jobs._run(j.id)  # no exception


def test_job_types_endpoint(client):
    jobs.job("t.listed")(lambda d, j: None)
    assert "t.listed" in client.get("/api/jobs/types").json()
