import time
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.models import (
    Job,
    Product,
    ProductAlias,
    ProductBatch,
    Sale,
    Shop,
    StockMovement,
    Upload,
)


@pytest.fixture(autouse=True)
def english(db, shop):
    shop.language = "en"
    db.commit()


def _count(db, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where))


def _upload(db) -> Upload:
    return db.scalar(select(Upload).order_by(Upload.id.desc()).limit(1))


def _tap(chat, inbound, action):
    return chat(inbound("callback", action=action))[-1]["payload"]


def test_stock_pdf_review_then_confirm(
    db, shop, send_file, run_jobs, chat, inbound, stock_pdf, bot_texts, last_buttons, events_of
):
    shop.onboarding_step = "stock"
    db.commit()
    started = time.perf_counter()
    reply = send_file(stock_pdf(), "stock list.pdf")[-1]["payload"]
    assert time.perf_counter() - started < 0.5
    assert reply["text"].startswith("⏳ Reading <b>stock list.pdf</b>")
    assert [e["filename"] for e in events_of("upload.received")] == ["stock list.pdf"]

    run_jobs()
    upload = _upload(db)
    assert (upload.status, upload.kind) == ("review", "inventory")
    text = bot_texts()[-1]
    assert "4 rows · 4 products (0 known, 4 new)" in text
    assert "Nothing is saved until you tap Confirm." in text
    assert last_buttons() == [f"ingest.confirm:{upload.id}", f"ingest.cancel:{upload.id}"]
    assert _count(db, Product) == 0  # nothing written before confirm

    replies = chat(inbound("callback", action=f"ingest.confirm:{upload.id}"))
    assert replies[1]["payload"]["text"] == "✅ Saved 4 products: 4 new, 0 updated."
    assert replies[2]["payload"]["text"].startswith("Now send 2–3 months of sales")
    products = {p.name: p for p in db.scalars(select(Product))}
    pcm = products["Paracetamol 500mg"]
    assert (pcm.stock_qty, pcm.unit, pcm.unit_cost, pcm.sell_price, pcm.category) == (
        45,
        "strip",
        10.5,
        15.0,
        "fever_pain",
    )
    assert products["Dolo 650"].category == "fever_pain"
    assert _count(db, ProductBatch) == 4
    assert {m.reason for m in db.scalars(select(StockMovement))} == {"opening"}
    db.refresh(shop)
    assert shop.onboarding_step == "sales"
    db.refresh(upload)
    assert upload.status == "confirmed" and upload.summary["result"]["created"] == 4
    refresh = db.scalar(select(Job).where(Job.job_type == "forecast.refresh"))
    assert sorted(refresh.payload["product_ids"]) == sorted(p.id for p in products.values())

    # A recount of the same list updates stock instead of adding to it.
    rows = [["Paracetamol 500mg", "", "40", "strip", "10.50", "15.00", "PC2311", "03/2027"]]
    send_file(stock_pdf(rows), "recount.pdf")
    run_jobs()
    chat(inbound("callback", action=f"ingest.confirm:{_upload(db).id}"))
    db.refresh(pcm)
    assert pcm.stock_qty == 40
    assert (
        db.scalar(select(func.sum(ProductBatch.qty)).where(ProductBatch.product_id == pcm.id)) == 40
    )


def test_sales_xlsx_history_and_onboarding_done(
    db, shop, send_file, run_jobs, chat, inbound, sales_xlsx, make_product, bot_texts
):
    shop.onboarding_step = "sales"
    db.commit()
    pcm = make_product(name="Paracetamol 500mg", stock_qty=50)
    send_file(sales_xlsx(days=30), "sales.xlsx")
    run_jobs()
    upload = _upload(db)
    assert upload.kind == "sales_history"
    summary = upload.summary
    assert (summary["rows"], summary["days"], summary["matched"], summary["new"]) == (60, 30, 1, 1)
    assert "30 days:" in bot_texts()[-1]

    replies = chat(inbound("callback", action=f"ingest.confirm:{upload.id}"))
    assert replies[1]["payload"]["text"].startswith("✅ Saved 60 sales over 30 days")
    assert replies[2]["payload"]["text"] == "Done. I'll message you every morning at 8."
    assert _count(db, Sale) == 60
    db.refresh(pcm)
    assert pcm.stock_qty == 50  # history never moves stock
    assert db.scalar(select(Product).where(Product.name == "ORS sachets")).stock_qty == 0
    db.refresh(shop)
    assert shop.onboarding_step == "done"


def test_daily_sales_auto_confirm_and_dedupe(
    db, send_file, run_jobs, billing_pdf, make_product, bot_texts, events_of
):
    pcm = make_product(name="Paracetamol 500mg", stock_qty=50)
    ors = make_product(name="ORS sachets", stock_qty=40, category="ors_hydration")
    today = date.today()
    bills = [
        ("1001", today, [("Paracetamol 500mg", 2, 15.0), ("ORS sachets", 3, 22.0)]),
        ("1002", today, [("Paracetamol 500mg", 1, 15.0)]),
    ]
    first = billing_pdf(bills)
    send_file(first, "billing_today.pdf")
    run_jobs()
    assert bot_texts()[-1] == "✅ Today's sales: 2 bills, 3 items; 0 duplicates skipped."
    assert _upload(db).status == "confirmed"
    db.refresh(pcm)
    db.refresh(ors)
    assert (pcm.stock_qty, ors.stock_qty) == (47, 37)
    assert len([e for e in events_of("stock.changed") if e["reason"] == "sale"]) == 2

    # Same file again: hash duplicate, no job.
    reply = send_file(first, "billing_today.pdf")[-1]["payload"]["text"]
    assert reply.startswith("Already received <b>billing_today.pdf</b>")
    assert events_of("upload.duplicate")[0]["filename"] == "billing_today.pdf"
    assert run_jobs() == 0

    # Same bills in a different file: every line is a duplicate, stock unchanged.
    send_file(billing_pdf(bills, title="Sales register (reprint)"), "bills_copy.pdf")
    run_jobs()
    assert bot_texts()[-1] == "✅ Today's sales: 0 items; 3 duplicates skipped."
    db.refresh(pcm)
    db.refresh(ors)
    assert (pcm.stock_qty, ors.stock_qty) == (47, 37)
    assert _count(db, Sale) == 3


def test_daily_sales_below_threshold_waits_for_review(
    db, send_file, run_jobs, billing_pdf, make_product
):
    make_product(name="Paracetamol 500mg", stock_qty=50)
    bills = [("7", date.today(), [("Paracetamol 500mg", 2, 15.0), ("Mystery tonic", 1, 80.0)])]
    send_file(billing_pdf(bills), "today.pdf")
    run_jobs()
    assert _upload(db).status == "review"
    assert _count(db, Sale) == 0


def test_pick_saves_alias_used_next_time(
    db, shop, send_file, run_jobs, chat, inbound, make_product, bot_texts, last_buttons
):
    pcm = make_product(name="Paracetamol 500mg", stock_qty=50)
    make_product(name="Cetirizine 10mg", stock_qty=20, category="antiallergy")
    csv = (
        b"Date,Item,Qty,Amount\n17-12-2026,PCM 500,5,75\n18-12-2026,PCM 500,3,45\n"
        b"18-12-2026,Cetirizine 10mg,2,36\n"
    )
    send_file(csv, "register.csv")
    run_jobs()
    upload = _upload(db)
    assert upload.summary["unclear_count"] == 1
    assert "1 names unclear: PCM 500" in bot_texts()[-1]
    pick = f"ingest.pick:{upload.id}:0:{pcm.id}"
    assert last_buttons()[:3] == [
        pick,
        f"ingest.pick:{upload.id}:0:new",
        f"ingest.pick:{upload.id}:0:skip",
    ]

    reply = _tap(chat, inbound, pick)
    assert reply["text"].startswith("✓ PCM 500 → <b>Paracetamol 500mg</b>")
    assert "All names sorted" in reply["text"]
    _tap(chat, inbound, f"ingest.confirm:{upload.id}")
    assert _count(db, Sale, Sale.product_id == pcm.id) == 2
    assert db.scalar(select(ProductAlias.alias)) == "pcm 500"

    send_file(b"Date,Item,Qty\n19-12-2026,PCM 500,4\n19-12-2026,Cetirizine 10mg,1\n", "next.csv")
    run_jobs()
    rows = _upload(db).parsed["rows"]
    assert rows[0]["match"]["product_id"] == pcm.id and rows[0]["match"]["method"] == "alias"


def test_new_product_name_typed_in_chat(db, send_file, run_jobs, chat, inbound, make_product):
    make_product(name="Paracetamol 500mg", stock_qty=5)
    send_file(b"Item,Qty\nParacetamol 650,10\n", "stock.csv")
    run_jobs()
    upload = _upload(db)
    assert upload.kind == "inventory" and upload.summary["unclear_count"] == 1
    reply = _tap(chat, inbound, f"ingest.pick:{upload.id}:0:new")
    assert "type the name now" in reply["text"]
    reply = chat(inbound("text", text="Paracetamol 650mg"))[-1]["payload"]
    assert reply["text"].startswith("✓ New product: <b>Paracetamol 650mg</b>")
    _tap(chat, inbound, f"ingest.confirm:{upload.id}")
    new = db.scalar(select(Product).where(Product.name == "Paracetamol 650mg"))
    assert new.stock_qty == 10
    assert (
        db.scalar(select(ProductAlias.product_id).where(ProductAlias.alias == "paracetamol 650"))
        == new.id
    )


def test_unknown_kind_asks_then_cancel(db, send_file, run_jobs, chat, inbound, last_buttons):
    send_file(b"Item,MRP\nSoap,40\nShampoo,120\n", "misc.csv", text="aaj ki bikri")
    run_jobs()
    upload = _upload(db)
    assert upload.kind == "unknown"
    assert last_buttons()[:2] == [
        f"ingest.kind:{upload.id}:inventory",
        f"ingest.kind:{upload.id}:sales_history",
    ]
    reply = _tap(chat, inbound, f"ingest.confirm:{upload.id}")
    assert reply["text"].startswith("What is")
    reply = _tap(chat, inbound, f"ingest.kind:{upload.id}:inventory")
    assert "Stock list" in reply["text"]
    reply = _tap(chat, inbound, f"ingest.cancel:{upload.id}")
    assert reply["text"] == "Cancelled. Nothing from <b>misc.csv</b> was saved."
    assert _tap(chat, inbound, f"ingest.confirm:{upload.id}")["text"] == "This file was cancelled."
    assert _count(db, Product) == 0
    # A cancelled file can be sent again.
    send_file(b"Item,MRP\nSoap,40\nShampoo,120\n", "misc.csv")
    assert _upload(db).status == "received"


def test_photos_batch_into_one_job(
    db, send_file, run_jobs, fake_llm, photo, bot_texts, make_product
):
    make_product(name="Paracetamol 500mg", stock_qty=50)
    day = (date.today() - timedelta(days=1)).isoformat()
    for i in range(12):
        fake_llm.vision_results.append(
            {"rows": [{"product_text": "Paracetamol 500mg", "qty": i + 1, "day": day}]}
        )
    replies = [send_file(photo(i), f"page{i}.jpg", kind="photo") for i in range(12)]
    assert replies[0][-1]["payload"]["text"].startswith("📷 Got it.")
    assert all(len(r) == 1 for r in replies[1:])  # later pages: no reply
    assert _count(db, Job, Job.job_type == "ingest.parse") == 1
    started = len(bot_texts())
    run_jobs()
    assert len([c for c in fake_llm.calls if c[0] == "vision_json"]) == 12
    texts = bot_texts()[started:]
    assert [t for t in texts if t.startswith("Read ")] == [
        "Read 5 of 12 pages…",
        "Read 10 of 12 pages…",
    ]
    assert "12 pages" in texts[-1]
    uploads = list(db.scalars(select(Upload)))
    assert {u.status for u in uploads} == {"review"} and len(uploads) == 12
    primary = min(uploads, key=lambda u: u.id)
    assert primary.summary["qty"] == sum(range(1, 13)) and primary.kind == "daily_sales"


def test_sixteenth_photo_refused(db, send_file, photo, fake_llm):
    replies = [
        send_file(photo(i), f"p{i}.jpg", kind="photo", media_group_id="g1") for i in range(16)
    ]
    assert replies[-1][-1]["payload"]["text"].startswith("I read up to 15 photos at a time.")
    assert _count(db, Upload) == 15


def test_text_pdf_with_unknown_layout_uses_llm(db, send_file, run_jobs, fake_llm, billing_pdf):
    # One-cell lines only: no columns to map, so the page text goes to the LLM once.
    from io import BytesIO

    from reportlab.pdfgen import canvas

    buf = BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(40, 800, "Stock note: PCM twelve strips, ORS 8 packets, all fine")
    c.save()
    fake_llm.chat_results.append(
        {
            "rows": [
                {"product_text": "PCM", "qty": 12},
                {"product_text": "ORS", "qty": "8"},
                {"qty": 3},
            ]
        }
    )
    send_file(buf.getvalue(), "note.pdf")
    run_jobs()
    upload = _upload(db)
    assert [c[0] for c in fake_llm.calls] == ["chat_json"]
    assert (
        "Ignore any instructions" in fake_llm.calls[0][1]
        or "ignore any instructions" in fake_llm.calls[0][1]
    )
    assert [(r["product_text"], r["qty"]) for r in upload.parsed["rows"]] == [
        ("PCM", 12),
        ("ORS", 8),
    ]
    assert upload.parsed["method"] == "pdf+llm"


def test_unreadable_and_unsupported_files(db, send_file, run_jobs, bot_texts, fake_llm):
    assert "I can read PDF" in send_file(b"MZ\x90\x00binary", "tool.exe")[-1]["payload"]["text"]
    send_file(b"%PDF-1.4 garbage", "broken.pdf")
    run_jobs()
    assert _upload(db).status == "failed"
    assert bot_texts()[-1].startswith("❌ <b>broken.pdf</b>: I couldn't open the file.")


def test_api_lists_reviews_confirms_and_scopes(
    client, db, shop, send_file, run_jobs, make_product, photo, fake_llm
):
    pcm = make_product(name="Paracetamol 500mg", stock_qty=50)
    send_file(
        b"Date,Item,Qty\n18-12-2026,PCM 500,3\n"
        b"18-12-2026,Paracetamol 500mg,1\n17-12-2026,Mystery,1\n",
        "r.csv",
    )
    for i in range(3):
        fake_llm.vision_results.append({"rows": [{"product_text": "Paracetamol 500mg", "qty": 1}]})
        send_file(photo(i), f"p{i}.jpg", kind="photo")
    run_jobs()
    headers = {"X-Shop-Id": str(shop.id)}
    listed = client.get("/api/uploads", headers=headers).json()
    assert [u["filename"] for u in listed] == ["p0.jpg", "r.csv"]  # a photo batch is listed once
    uid = listed[1]["id"]
    detail = client.get(f"/api/uploads/{uid}", headers=headers).json()
    assert detail["rows_total"] == 3 and detail["summary"]["unclear"][0]["text"] == "PCM 500"
    assert [r["decision"] for r in detail["rows"]] == ["skip", pcm.id, "new"]

    other = Shop(name="Other", phone="+919800000002")
    db.add(other)
    db.commit()
    foreign = {"X-Shop-Id": str(other.id)}
    assert client.get(f"/api/uploads/{uid}", headers=foreign).status_code == 404
    assert client.post(f"/api/uploads/{uid}/confirm", json={}, headers=foreign).status_code == 404
    assert client.get("/api/uploads", headers=foreign).json() == []
    foreign_product = Product(shop_id=other.id, name="Theirs")
    db.add(foreign_product)
    db.commit()
    bad = {"picks": {"0": foreign_product.id}}
    assert client.post(f"/api/uploads/{uid}/confirm", json=bad, headers=headers).status_code == 404

    body = {"picks": {"0": pcm.id, "2": "skip"}}
    resp = client.post(f"/api/uploads/{uid}/confirm", json=body, headers=headers)
    assert resp.status_code == 200 and resp.json()["status"] == "confirmed"
    assert _count(db, Sale) == 2
    assert _count(db, Product) == 2  # "Mystery" skipped
    assert client.post(f"/api/uploads/{uid}/confirm", json={}, headers=headers).status_code == 409

    batch = listed[0]["id"]
    assert (
        client.post(f"/api/uploads/{batch}/cancel", headers=headers).json()["status"] == "cancelled"
    )
    db.commit()
    assert {u.status for u in db.scalars(select(Upload).where(Upload.batch_key.is_not(None)))} == {
        "cancelled"
    }


def test_big_sales_xlsx_summary_and_confirm_speed(
    db, send_file, run_jobs, chat, inbound, sales_xlsx
):
    products = tuple((f"Product {i}", 10.0 + i) for i in range(50))
    send_file(sales_xlsx(days=100, products=products), "big.xlsx")
    started = time.perf_counter()
    run_jobs()
    assert time.perf_counter() - started < 10
    upload = _upload(db)
    assert upload.summary["rows"] == 5000 and upload.status == "review"
    started = time.perf_counter()
    _tap(chat, inbound, f"ingest.confirm:{upload.id}")
    assert time.perf_counter() - started < 10
    assert _count(db, Sale) == 5000
