from datetime import date

from sqlalchemy import select

from app.agent.registry import handler
from app.agent.types import Ctx, Reply
from app.features.demo.files import FILES, VOICE, demo_dir, write_files
from app.models import Job, Shop


def test_files_lists_existing_demo_files(client):
    assert client.get("/api/demo/files").json() == []
    write_files(date(2026, 12, 19), audio=False)
    rows = client.get("/api/demo/files").json()
    assert [r["name"] for r in rows] == [n for n in FILES if not n.endswith(".ogg")]
    first = rows[0]
    assert (first["kind"], first["label"]) == ("inventory", "Stock list (PDF)")
    assert first["size"] == (demo_dir() / first["name"]).stat().st_size


def test_send_goes_through_the_chat_upload(client, shop):
    write_files(date(2026, 12, 19), audio=False)
    (demo_dir() / "04_voice_sold.ogg").write_bytes(b"OggS-demo")
    seen = []

    @handler(name="t.demo", kinds={"document", "photo", "voice"}, priority=1)
    def capture(ctx: Ctx):
        seen.append(
            (ctx.inbound.kind, ctx.inbound.file.filename, ctx.inbound.file.path.read_bytes())
        )
        return [Reply("ok")]

    for name in ("04_voice_sold.ogg", "07_register_page.jpg", "01_inventory.pdf"):
        resp = client.post("/api/demo/send", json={"name": name})
        assert resp.status_code == 200
        assert resp.json()["messages"][0]["payload"]["file_name"] == name
    assert [s[:2] for s in seen] == [
        ("voice", "04_voice_sold.ogg"),
        ("photo", "07_register_page.jpg"),
        ("document", "01_inventory.pdf"),
    ]
    assert seen[1][2] == (demo_dir() / "07_register_page.jpg").read_bytes()


def test_send_rejects_names_outside_the_demo_folder(client, shop):
    write_files(date(2026, 12, 19), audio=False)
    (demo_dir().parent / "secret.txt").write_text("x")
    bad = ["../secret.txt", "../app.db", "/etc/passwd", "recorded.json", "08_vendor_reply.txt",
           "..%2Fsecret.txt", "05_voice_received.ogg"]  # fmt: skip
    for name in bad:
        assert client.post("/api/demo/send", json={"name": name}).status_code == 404, name
    assert client.post("/api/demo/send", json={"name": ""}).status_code == 422
    assert "05_voice_received.ogg" in VOICE  # listed but not generated here (no `say`)


def test_preload_endpoint_works_on_an_empty_database(client, db):
    body = client.post("/api/demo/preload", json={"reset": True}).json()
    assert body["status"] == "created" and body["products"] == 40
    assert client.get("/api/shop").json()["name"] == "Priya Medical Store"
    kept = client.post("/api/demo/preload", json={"reset": False}).json()
    assert (kept["status"], kept["shop_id"], kept["sales"]) == (
        "kept",
        body["shop_id"],
        body["sales"],
    )
    assert client.post("/api/demo/preload").json()["products"] == 40


def test_preload_job(db, shop, run_jobs, events_of):
    db.add(Job(shop_id=shop.id, job_type="demo.preload", key="k", payload={"reset": True}))
    db.commit()
    run_jobs()
    demo = db.scalar(select(Shop).where(Shop.is_demo.is_(True)))
    assert demo.onboarding_step == "done"
    done = [e for e in events_of("job.updated") if e["job_type"] == "demo.preload"]
    assert done[-1]["status"] == "done"
