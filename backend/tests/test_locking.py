"""SQLite write-lock behaviour under concurrent jobs, chat and API writes."""

import threading
import time

from sqlalchemy.exc import OperationalError

from app import db as database
from app import jobs
from app.agent import core
from app.models import KV, Job, Shop


def _run_in_thread(job_id: int) -> threading.Thread:
    t = threading.Thread(target=jobs._run, args=(job_id,))
    t.start()
    return t


def _claim_one(db, shop, job_type):
    jobs.enqueue(db, shop.id, job_type)
    db.commit()
    return jobs._claim(1, due_only=True)[0]


def test_job_that_commits_before_blocking_does_not_block_chat(db, shop, chat, inbound):
    release, committed = threading.Event(), threading.Event()

    @jobs.job("t.slow_io")
    def slow_io(db_, job):
        db_.get(Shop, job.shop_id).meta["seen"] = True
        db_.commit()  # the rule: commit before a slow external call
        committed.set()
        release.wait(5)

    worker = _run_in_thread(_claim_one(db, shop, "t.slow_io"))
    try:
        assert committed.wait(2)
        started = time.perf_counter()
        messages = chat(inbound("text", text="hello"))
        assert (time.perf_counter() - started) < 0.5
        assert len(messages) == 2
    finally:
        release.set()
        worker.join()
    db.expire_all()
    assert db.get(Job, 1).status == "done"


def test_job_fn_starts_without_the_write_lock(db, shop, chat, inbound):
    release, entered = threading.Event(), threading.Event()

    @jobs.job("t.io_first")
    def io_first(db_, job):
        entered.set()
        release.wait(5)

    worker = _run_in_thread(_claim_one(db, shop, "t.io_first"))
    try:
        assert entered.wait(2)
        started = time.perf_counter()
        chat(inbound("text", text="hello"))
        assert (time.perf_counter() - started) < 0.5
    finally:
        release.set()
        worker.join()


def _hold_lock_then_commit(shop_id: int, hold_s: float, ready: threading.Event) -> None:
    with database.write_session() as s:
        s.get(Shop, shop_id)
        s.add(KV(key=f"k{time.perf_counter()}", value=1))
        s.flush()
        ready.set()
        time.sleep(hold_s)
        s.commit()


def test_api_write_waits_for_a_concurrent_writer_instead_of_failing(client, shop):
    jobs.job("t.api_lock")(lambda d, j: None)
    for method, path, body in [
        ("patch", "/api/shop", {"name": "Renamed"}),
        ("post", "/api/jobs", {"job_type": "t.api_lock"}),
    ]:
        ready = threading.Event()
        holder = threading.Thread(target=_hold_lock_then_commit, args=(shop.id, 0.3, ready))
        holder.start()
        assert ready.wait(2)
        resp = getattr(client, method)(path, json=body, headers={"X-Shop-Id": str(shop.id)})
        holder.join()
        assert resp.status_code == 200, (path, resp.text)
    assert client.get("/api/shop").json()["name"] == "Renamed"


def test_database_failure_degrades_to_unsaved_apology(monkeypatch, chat, inbound):
    def locked(db, inbound_):
        raise OperationalError("SELECT", {}, Exception("database is locked"))

    monkeypatch.setattr(core, "_resolve_shop", locked)
    messages = chat(inbound("text", text="hi"))
    assert len(messages) == 1 and messages[0]["id"] is None
    assert messages[0]["payload"]["direction"] == "out"
    assert "Sorry" in messages[0]["payload"]["text"]
