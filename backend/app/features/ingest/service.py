"""Upload lifecycle: receive (handler) → parse (job) → review → confirm or cancel."""

import logging
import re
import time
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, date, datetime, timedelta
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import categories, jobs, matching, stock
from app.agent import outbox
from app.agent.types import Button, Ctx, Reply
from app.config import settings
from app.db import utcnow
from app.events import emit
from app.features.ingest import extract
from app.features.ingest import rows as rowlib
from app.models import Job, Product, ProductBatch, Sale, Shop, Upload
from app.storage import StoredFile

log = logging.getLogger(__name__)

MAX_PHOTOS = 15
BATCH_WINDOW_S = 60
BATCH_DELAY_S = 3
AUTO_CONFIRM_RATIO = 0.95
UNCLEAR_MIN = 60
MAX_PICK_BUTTONS = 10
OPEN = ("received", "parsing", "review")

KIND_LABEL = {
    "inventory": ("Stock list", "स्टॉक लिस्ट"),
    "sales_history": ("Sales history", "बिक्री का रिकॉर्ड"),
    "daily_sales": ("Daily sales", "एक दिन की बिक्री"),
    "stock_received": ("Supplier bill", "सप्लायर का बिल"),
    "unknown": ("File", "फ़ाइल"),
}
FAIL_REASON = {
    "too_big": ("The file is too large to read safely.", "फ़ाइल बहुत बड़ी है।"),
    "corrupt": ("I couldn't open the file.", "फ़ाइल खुल नहीं पाई।"),
    "not_image": ("That photo couldn't be opened.", "फ़ोटो खुल नहीं पाई।"),
    "no_rows": ("I couldn't find any product rows.", "मुझे कोई सामान की लाइन नहीं मिली।"),
}


def tr(shop: Shop, en: str, hi: str) -> str:
    return hi if shop.language == "hi" else en


def local_today(shop: Shop) -> date:
    return datetime.now(ZoneInfo(shop.timezone or settings.TIMEZONE)).date()


def inr(value: float) -> str:
    """₹1,23,456 (Indian digit grouping)."""
    digits = f"{round(value or 0):d}"
    head, tail = digits[:-3], digits[-3:]
    head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
    return f"₹{head},{tail}" if head else f"₹{tail}"


def _qty(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.1f}"


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b}"


def event_payload(upload: Upload) -> dict:
    return {
        "upload_id": upload.id,
        "kind": upload.kind,
        "status": upload.status,
        "filename": upload.filename,
        "summary": upload.summary,
    }


def batch_primary(db: Session, upload: Upload) -> Upload:
    """A batch's later photos point at the first one, which holds the rows and the review."""
    first = (upload.parsed or {}).get("batch_of")
    return (db.get(Upload, first) or upload) if first else upload


def members(db: Session, upload: Upload) -> list[Upload]:
    """The upload plus the other photos of its batch."""
    if not upload.batch_key:
        return [upload]
    return list(
        db.scalars(
            select(Upload).where(
                Upload.shop_id == upload.shop_id, Upload.batch_key == upload.batch_key
            )
        )
    )


# ---- receive (chat handler, must stay fast) -------------------------------------------------


def _photo_batch(db: Session, shop_id: int, media_group_id: str | None) -> tuple[str, int]:
    """(batch key, photos already in it): a Telegram media group, else a 60 s window."""
    if media_group_id:
        key = f"mg:{media_group_id}"
    else:
        since = utcnow() - timedelta(seconds=BATCH_WINDOW_S)
        key = db.scalar(
            select(Upload.batch_key)
            .where(
                Upload.shop_id == shop_id,
                Upload.batch_key.like("win:%"),
                Upload.created_at >= since,
            )
            .order_by(Upload.id.desc())
            .limit(1)
        )
    job = key and db.scalar(
        select(Job).where(Job.shop_id == shop_id, Job.job_type == "ingest.parse", Job.key == key)
    )
    if key is None or (job and job.status != "pending"):
        return f"{key or 'win'}:{uuid.uuid4().hex[:10]}", 0
    count = db.scalar(
        select(func.count())
        .select_from(Upload)
        .where(Upload.shop_id == shop_id, Upload.batch_key == key)
    )
    return key, count or 0


def receive(ctx: Ctx, stored: StoredFile, ftype: str) -> list[Reply]:
    db, shop, inbound = ctx.db, ctx.shop, ctx.inbound
    name = escape(stored.filename)
    existing = db.scalar(
        select(Upload).where(Upload.shop_id == shop.id, Upload.file_hash == stored.sha256)
    )
    if existing and existing.status not in ("cancelled", "failed"):
        emit(db, shop.id, "upload.duplicate", event_payload(existing))
        when = _day(existing.created_at.date().isoformat())
        reply = Reply(
            ctx.t(
                f"Already received <b>{name}</b> on {when}. Nothing was added twice.",
                f"<b>{name}</b> {when} को मिल चुकी है। कुछ भी दोबारा नहीं जोड़ा।",
            )
        )
        if existing.status == "review":
            reply.buttons = [confirm_row(shop, existing)]
        return [reply]

    photo = ftype == "image"
    batch_key, count = _photo_batch(db, shop.id, inbound.media_group_id) if photo else (None, 0)
    if count >= MAX_PHOTOS:
        return [
            Reply(
                ctx.t(
                    f"I read up to {MAX_PHOTOS} photos at a time. This one was not added: "
                    "send it again after my summary.",
                    f"मैं एक बार में {MAX_PHOTOS} फ़ोटो तक पढ़ता हूँ। यह फ़ोटो नहीं जोड़ी: "
                    "मेरे जवाब के बाद फिर भेजें।",
                )
            )
        ]

    # A cancelled or failed file may be sent again: its row (unique per hash) starts over.
    upload = existing or Upload(shop_id=shop.id, file_hash=stored.sha256)
    fields = {
        "kind": "unknown",
        "status": "received",
        "filename": stored.filename,
        "path": str(stored.path),
        "mime": stored.mime,
        "size": stored.size,
        "telegram_file_id": inbound.telegram_file_id,
        "batch_key": batch_key,
        "parsed": None,
        "summary": None,
        "error": None,
        "confirmed_at": None,
        "created_at": utcnow(),
    }
    for field, value in fields.items():
        setattr(upload, field, value)
    db.add(upload)
    db.flush()
    emit(db, shop.id, "upload.received", event_payload(upload))

    payload = {
        "upload_ids": [upload.id],
        "batch_key": batch_key,
        "caption": inbound.text,
        "channel": inbound.channel,
    }
    if not photo:
        jobs.enqueue(db, shop.id, "ingest.parse", payload=payload)
        return [
            Reply(
                ctx.t(
                    f"⏳ Reading <b>{name}</b>… I'll show you what I found before saving anything.",
                    f"⏳ <b>{name}</b> पढ़ रहा हूँ… सेव करने से पहले आपको दिखाऊँगा।",
                )
            )
        ]
    job = jobs.enqueue(
        db, shop.id, "ingest.parse", key=batch_key, payload=payload, delay_s=BATCH_DELAY_S
    )
    if job.status == "pending":  # every new page pushes the read back a little
        job.run_after = utcnow() + timedelta(seconds=BATCH_DELAY_S)
    if count:
        return []
    return [
        Reply(
            ctx.t(
                f"📷 Got it. Send all the pages (up to {MAX_PHOTOS}); "
                "I'll read them in a few seconds.",
                f"📷 मिल गई। सारे पन्ने भेज दें ({MAX_PHOTOS} तक); कुछ सेकंड में पढ़ता हूँ।",
            )
        )
    ]


# ---- parse (job) ----------------------------------------------------------------------------


def _progress(db: Session, shop: Shop, primary: Upload, done: int, total: int, channel) -> None:
    primary.summary = {"progress": {"done": done, "total": total}}
    emit(
        db,
        shop.id,
        "upload.progress",
        {"upload_id": primary.id, "filename": primary.filename, "done": done, "total": total},
    )
    if total > 5 and done and done % 5 == 0 and done < total:
        text = tr(shop, f"Read {done} of {total} pages…", f"{total} में से {done} पन्ने पढ़ लिए…")
        outbox.deliver(db, shop, [Reply(text)], channel=channel)
    db.commit()


def _vision(db, shop, primary, images, channel) -> tuple[list[dict], int]:
    """Pages through Gemini concurrently; (records, unreadable page count)."""
    db.commit()
    results: list[list[dict] | None] = [None] * len(images)
    with ThreadPoolExecutor(min(extract.VISION_POOL, len(images))) as pool:
        futures = {pool.submit(extract.vision_rows, *img): i for i, img in enumerate(images)}
        for done, fut in enumerate(as_completed(futures), 1):
            try:
                results[futures[fut]] = fut.result()
            except Exception:
                log.warning("vision page failed", exc_info=True)
            _progress(db, shop, primary, done, len(images), channel)
    recs = [r for page in results for r in map(rowlib.clean, page or []) if r]
    return recs, sum(page is None for page in results)


def _extract(db, shop, uploads: list[Upload], channel) -> tuple[list[dict], dict]:
    primary = uploads[0]
    data = Path(primary.path).read_bytes()
    ftype = extract.sniff(data[:16], primary.filename or "")
    info = {"method": ftype, "text": "", "pages": 1, "unread": 0}
    if ftype == "image":
        images = [extract.prepare_image(Path(u.path).read_bytes()) for u in uploads]
        recs, info["unread"] = _vision(db, shop, primary, images, channel)
        info["pages"] = len(images)
        return recs, info
    if ftype in ("csv", "xlsx", "xls"):
        lines = {"csv": extract.csv_lines, "xlsx": extract.xlsx_lines, "xls": extract.xls_lines}[
            ftype
        ](data)
        recs, found = rowlib.records(lines)
        if not found:  # unrecognised layout: let the LLM say which column is which
            body = [line for line in lines if line is not None]
            mapped = extract.column_mapping(body)
            if mapped and "product" in mapped[1]:
                header, columns = mapped
                start = header + 1 if header is not None else 0
                llm_recs, _ = rowlib.records(body[start:], mapping=columns)
                if len(llm_recs) >= len(recs):
                    recs, info["method"] = llm_recs, f"{ftype}+llm"
        return recs, info
    if ftype != "pdf":
        raise extract.Unreadable("corrupt")
    lines, texts, scanned = [], [], []
    pages, total = extract.pdf_pages(data)
    info["pages"], info["unread"] = total, total - len(pages)
    for index, page_lines, text in pages:
        if page_lines is None:
            scanned.append(index)
        else:
            lines += page_lines
            texts.append(text)
    info["text"] = "\n".join(texts)
    recs, _ = rowlib.records(lines)
    if not recs and info["text"].strip():
        got = extract.text_rows(info["text"])
        recs, info["method"] = [r for r in map(rowlib.clean, got or []) if r], "pdf+llm"
    if scanned:
        images = []
        for i in scanned[: extract.MAX_SCAN_PAGES]:
            try:
                images.append((extract.pdf_page_image(data, i), "image/jpeg"))
            except extract.Unreadable:
                pass
        page_recs, unread = _vision(db, shop, primary, images, channel) if images else ([], 0)
        recs += page_recs
        info["unread"] += unread + len(scanned) - len(images)
        info["method"] += "+vision"
    return recs, info


def _strengths(text: str) -> list[str]:
    return re.findall(r"\d+", matching.normalize(text))


def confident(m: matching.Match, text: str) -> Product | None:
    # Fuzzy rates "Paracetamol 650" vs "Paracetamol 500mg" at 93: ask instead.
    if m.method == "fuzzy" and _strengths(text) != _strengths(m.product.name):
        return None
    return m.product


def _match(db: Session, shop_id: int, recs: list[dict]) -> list[dict]:
    """Each distinct name is matched once (a 5,000-row export has a few dozen products)."""
    cache: dict[str, dict] = {}
    for i, rec in enumerate(recs):
        norm = matching.normalize(rec["product_text"]) or rec["product_text"].lower()
        if norm not in cache:
            m = matching.match_product(db, shop_id, rec["product_text"])
            product = confident(m, rec["product_text"])
            cache[norm] = {
                "product_id": product.id if product else None,
                "name": product.name if product else None,
                "score": round(m.score, 1),
                "method": m.method if product else "none",
                "candidates": []
                if product
                else [
                    {"product_id": p.id, "name": p.name, "score": s}
                    for p, s in m.candidates
                    if s >= UNCLEAR_MIN
                ],
            }
        rec.update(row=i, norm=norm, match=cache[norm])
    return recs


def _job_uploads(db: Session, job: Job) -> list[Upload]:
    payload = job.payload or {}
    q = select(Upload).where(
        Upload.shop_id == job.shop_id, Upload.status.in_(("received", "parsing"))
    )
    if payload.get("batch_key"):
        q = q.where(Upload.batch_key == payload["batch_key"])
    else:
        q = q.where(Upload.id.in_(payload.get("upload_ids") or []))
    return list(db.scalars(q.order_by(Upload.id)))


def parse(db: Session, job: Job) -> None:
    shop = db.get(Shop, job.shop_id)
    payload = job.payload or {}
    channel = payload.get("channel")
    uploads = _job_uploads(db, job)
    if not uploads:
        return
    primary = uploads[0]
    for u in uploads:
        u.status = "parsing"
    _progress(db, shop, primary, 0, len(uploads), channel)

    started = time.perf_counter()
    reason, recs, info = None, [], {}
    try:
        recs, info = _extract(db, shop, uploads, channel)
    except extract.Unreadable as exc:
        reason = str(exc)
    except Exception:
        log.warning("ingest: could not parse upload %s", primary.id, exc_info=True)
        reason = "corrupt"
    db.refresh(primary)
    if primary.status == "cancelled":
        return
    if not recs:
        _fail(db, shop, uploads, reason or "no_rows", channel)
        return

    kind = rowlib.detect_kind(
        recs, text=info["text"], caption=payload.get("caption"), hint=shop.onboarding_step
    )
    primary.parsed = {
        "rows": _match(db, shop.id, recs),
        "picks": {},
        "names": {},
        "method": info["method"],
        "pages": info["pages"],
        "unread": info["unread"],
        "ms": round((time.perf_counter() - started) * 1000),
    }
    for u in uploads:
        u.kind, u.status = kind, "review"
        if u is not primary:
            u.parsed = {"batch_of": primary.id}
    primary.summary = summarize(primary)
    emit(db, shop.id, "upload.parsed", event_payload(primary))

    matched = sum(1 for r in recs if r["match"]["product_id"])
    # LLM and vision output always gets a human look.
    read_exactly = info["method"] in ("pdf", "csv", "xlsx", "xls")
    if kind == "daily_sales" and read_exactly and matched >= AUTO_CONFIRM_RATIO * len(recs):
        replies = confirm(db, shop, primary, channel=channel, auto=True)
    elif kind == "unknown":
        replies = [ask_kind(shop, primary)]
    else:
        replies = [review_reply(shop, primary)]
    outbox.deliver(db, shop, replies, channel=channel)


def fail_job(db: Session, job: Job) -> None:
    """Last attempt failed: mark the uploads failed so the file can be sent again."""
    db.rollback()
    if uploads := _job_uploads(db, job):
        _fail(db, db.get(Shop, job.shop_id), uploads, "corrupt", (job.payload or {}).get("channel"))
        db.commit()


def _fail(db, shop, uploads, reason, channel) -> None:
    for u in uploads:
        u.status, u.error, u.summary = "failed", reason, None
    emit(db, shop.id, "upload.parsed", event_payload(uploads[0]))
    en, hi = FAIL_REASON.get(reason, FAIL_REASON["corrupt"])
    name = escape(uploads[0].filename or "")
    text = tr(
        shop,
        f"❌ <b>{name}</b>: {en} Please send a clearer PDF, Excel or CSV, or photos of the pages.",
        f"❌ <b>{name}</b>: {hi} साफ़ PDF, Excel, CSV या पन्नों की फ़ोटो भेजें।",
    )
    outbox.deliver(db, shop, [Reply(text)], channel=channel)


# ---- review ---------------------------------------------------------------------------------


def decide(row: dict, picks: dict, kind: str, *, auto: bool = False) -> int | str:
    """Product id, "new" or "skip" for one row."""
    if row["norm"] in picks:
        return picks[row["norm"]]
    match = row["match"]
    if match["product_id"]:
        return match["product_id"]
    if auto or (match["candidates"] and kind != "inventory"):
        return "skip"
    return "new"


def unclear(upload: Upload) -> list[dict]:
    """Distinct names with a near (not confident) match that the shop hasn't picked yet."""
    parsed = upload.parsed or {}
    picks, seen, out = parsed.get("picks") or {}, set(), []
    for row in parsed.get("rows") or []:
        norm, match = row["norm"], row["match"]
        if match["product_id"] or not match["candidates"] or norm in picks or norm in seen:
            continue
        seen.add(norm)
        out.append(
            {
                "row": row["row"],
                "norm": norm,
                "text": row["product_text"],
                "candidates": match["candidates"],
                "decision": decide(row, picks, upload.kind),
            }
        )
    return out


def summarize(upload: Upload) -> dict:
    parsed = upload.parsed or {}
    rows, picks = parsed.get("rows") or [], parsed.get("picks") or {}
    decisions = [decide(r, picks, upload.kind) for r in rows]
    days = sorted({r["day"] for r in rows if r.get("day")})
    pending = unclear(upload)
    value = sum(
        r["amount"]
        if r.get("amount") is not None
        else (r.get("qty") or 0) * (r.get("cost") or r.get("price") or 0)
        for r in rows
    )
    return {
        "kind": upload.kind,
        "rows": len(rows),
        "products": len({r["norm"] for r in rows}),
        "matched": len(
            {r["norm"] for r, d in zip(rows, decisions, strict=True) if isinstance(d, int)}
        ),
        "new": len({r["norm"] for r, d in zip(rows, decisions, strict=True) if d == "new"}),
        "skipped": sum(d == "skip" for d in decisions),
        "unclear": pending[:50],
        "unclear_count": len(pending),
        "date_from": days[0] if days else None,
        "date_to": days[-1] if days else None,
        "days": len(days),
        "bills": len({(r.get("day"), r["bill_no"]) for r in rows if r.get("bill_no")}),
        "qty": sum(r.get("qty") or 0 for r in rows),
        "value": round(value, 2),
        "pages": parsed.get("pages"),
        "unread_pages": parsed.get("unread") or 0,
        "method": parsed.get("method"),
        "ms": parsed.get("ms"),
    }


def confirm_row(shop: Shop, upload: Upload) -> list[Button]:
    return [
        Button(tr(shop, "✅ Confirm", "✅ पक्का करें"), action=f"ingest.confirm:{upload.id}"),
        Button(tr(shop, "✖ Cancel", "✖ रद्द करें"), action=f"ingest.cancel:{upload.id}"),
    ]


def _pick_rows(shop: Shop, upload: Upload) -> list[list[Button]]:
    rows = []
    for item in unclear(upload)[:MAX_PICK_BUTTONS]:
        best = item["candidates"][0]
        prefix = f"ingest.pick:{upload.id}:{item['row']}"
        rows.append(
            [
                Button(
                    f"{item['text'][:24]} → {best['name'][:24]}",
                    action=f"{prefix}:{best['product_id']}",
                ),
                Button(tr(shop, "➕ New", "➕ नया"), action=f"{prefix}:new"),
                Button(tr(shop, "Skip", "छोड़ें"), action=f"{prefix}:skip"),
            ]
        )
    return rows


def review_reply(shop: Shop, upload: Upload) -> Reply:
    s = upload.summary or summarize(upload)
    en_kind, hi_kind = KIND_LABEL.get(upload.kind, KIND_LABEL["unknown"])
    name = escape(upload.filename or "")
    pages = f" · {s['pages']} pages" if (s.get("pages") or 1) > 1 else ""
    unclear_en = f", {s['unclear_count']} unclear" if s["unclear_count"] else ""
    unclear_hi = f", {s['unclear_count']} साफ़ नहीं" if s["unclear_count"] else ""
    lines = [
        tr(shop, f"📄 <b>{name}</b> · {en_kind}{pages}", f"📄 <b>{name}</b> · {hi_kind}{pages}"),
        tr(
            shop,
            f"{_qty(s['rows'])} rows · {s['products']} products "
            f"({s['matched']} known, {s['new']} new{unclear_en})",
            f"{_qty(s['rows'])} लाइनें · {s['products']} सामान "
            f"({s['matched']} पहचाने, {s['new']} नए{unclear_hi})",
        ),
    ]
    if s["days"] > 1:
        lines.append(
            tr(
                shop,
                f"{s['days']} days: {_day(s['date_from'])} – {_day(s['date_to'])}",
                f"{s['days']} दिन: {_day(s['date_from'])} – {_day(s['date_to'])}",
            )
        )
    elif s["days"] == 1:
        lines.append(tr(shop, f"Date: {_day(s['date_from'])}", f"तारीख: {_day(s['date_from'])}"))
    if s["bills"]:
        lines.append(tr(shop, f"{_qty(s['bills'])} bills", f"{_qty(s['bills'])} बिल"))
    if s["value"]:
        lines.append(tr(shop, f"Value: {inr(s['value'])}", f"कीमत: {inr(s['value'])}"))
    if s["unread_pages"]:
        n = s["unread_pages"]
        lines.append(tr(shop, f"⚠️ {n} pages could not be read.", f"⚠️ {n} पन्ने पढ़े नहीं जा सके।"))
    if s["unclear_count"]:
        names = ", ".join(escape(u["text"]) for u in s["unclear"][:MAX_PICK_BUTTONS])
        n = s["unclear_count"]
        lines.append(
            tr(
                shop,
                f"\n⚠️ {n} names unclear: {names}\nTap the right product for each.",
                f"\n⚠️ {n} नाम साफ़ नहीं: {names}\nहर एक के लिए सही सामान चुनें।",
            )
        )
    lines.append(
        tr(
            shop,
            "\nNothing is saved until you tap Confirm.",
            "\nपक्का करें दबाने तक कुछ भी सेव नहीं होगा।",
        )
    )
    return Reply("\n".join(lines), buttons=_pick_rows(shop, upload) + [confirm_row(shop, upload)])


def ask_kind(shop: Shop, upload: Upload) -> Reply:
    name = escape(upload.filename or "")
    buttons = [
        Button(tr(shop, *KIND_LABEL[k]), action=f"ingest.kind:{upload.id}:{k}")
        for k in rowlib.KINDS
    ]
    return Reply(
        tr(shop, f"What is <b>{name}</b>?", f"<b>{name}</b> किस चीज़ की फ़ाइल है?"),
        buttons=[
            buttons[:2],
            buttons[2:],
            [Button(tr(shop, "✖ Cancel", "✖ रद्द करें"), action=f"ingest.cancel:{upload.id}")],
        ],
    )


def _save_parsed(upload: Upload, **changes) -> None:
    # Upload.parsed is plain JSON: assign a new dict so the change is saved.
    upload.parsed = {**(upload.parsed or {}), **changes}
    upload.summary = summarize(upload)


def set_kind(db: Session, shop: Shop, upload: Upload, kind: str) -> Reply:
    for u in members(db, upload):
        u.kind = kind
    upload.summary = summarize(upload)
    return review_reply(shop, upload)


def pick(db: Session, shop: Shop, upload: Upload, row: int, choice: int | str) -> str:
    """Stores the choice for every row with that name; returns the row's product text."""
    rows = upload.parsed["rows"]
    norm = rows[row]["norm"]
    _save_parsed(upload, picks={**(upload.parsed.get("picks") or {}), norm: choice})
    return rows[row]["product_text"]


def name_new(upload: Upload, row: int, name: str) -> None:
    norm = upload.parsed["rows"][row]["norm"]
    names = {**(upload.parsed.get("names") or {}), norm: name}
    _save_parsed(upload, names=names, picks={**(upload.parsed.get("picks") or {}), norm: "new"})


def clear_pending_name(shop: Shop, upload: Upload) -> None:
    """Drops the "type a name" question once its upload is confirmed or cancelled."""
    state = shop.chat_state or {}
    if (
        state.get("expect") == "ingest.new_product"
        and (state.get("data") or {}).get("upload_id") == upload.id
    ):
        shop.chat_state = {}


def cancel(db: Session, shop: Shop, upload: Upload) -> None:
    for u in members(db, upload):
        if u.status in OPEN:
            u.status = "cancelled"
    emit(db, shop.id, "upload.cancelled", event_payload(upload))


# ---- confirm --------------------------------------------------------------------------------


def _product_for(db, shop, row, decision, names, created) -> Product | None:
    if decision == "skip":
        return None
    if isinstance(decision, int):
        product = db.get(Product, decision)
        return product if product and product.shop_id == shop.id else None
    if row["norm"] in created:
        return created[row["norm"]]
    name = (names.get(row["norm"]) or row["product_text"]).strip()[:120]
    product = db.scalar(select(Product).where(Product.shop_id == shop.id, Product.name == name))
    if product is None:
        slug = categories.to_slug(row.get("category"))
        fields = {
            "category": slug if slug != "other" else categories.to_slug(name),
            "unit": row.get("unit"),
            "unit_cost": row.get("cost"),
            "sell_price": row.get("price"),
        }
        product = stock.create_product(
            db, shop.id, name, **{k: v for k, v in fields.items() if v is not None}
        )
    created[row["norm"]] = product
    return product


def _batches(db, product, rows, upload) -> None:
    for r in rows:
        if r.get("expiry") or r.get("batch"):
            expiry = date.fromisoformat(r["expiry"]) if r.get("expiry") else None
            stock.add_batch(
                db,
                product,
                r.get("qty") or 0,
                expiry=expiry,
                batch_no=r.get("batch"),
                upload_id=upload.id,
            )


def _apply_stock(db, upload, kind, grouped, created) -> dict:
    """inventory sets stock to the counted qty; stock_received adds it."""
    out = {"created": 0, "updated": 0, "qty": 0.0}
    new_ids = {p.id for p in created.values()}
    for product, rows in grouped.values():
        is_new = product.id in new_ids
        out["created" if is_new else "updated"] += 1
        qtys = [r["qty"] for r in rows if r.get("qty") is not None]
        cost = next((r.get("cost") for r in rows if r.get("cost") is not None), None)
        price = next((r.get("price") for r in rows if r.get("price") is not None), None)
        if kind == "stock_received":
            cost = cost if cost is not None else price
            price = None
        if cost is not None:
            product.unit_cost = cost
        if price is not None:
            product.sell_price = price
        has_batches = any(r.get("expiry") or r.get("batch") for r in rows)
        if kind == "inventory":
            if has_batches and not is_new:  # the count replaces old batches
                for batch in db.scalars(
                    select(ProductBatch).where(
                        ProductBatch.product_id == product.id, ProductBatch.qty > 0
                    )
                ):
                    batch.qty = 0
            delta = sum(qtys) - (product.stock_qty or 0) if qtys else 0
            reason = "opening" if is_new else "adjustment"
        else:
            delta, reason = sum(qtys), "received"
        if delta:
            stock.change_stock(
                db, product, delta, reason=reason, source="upload", upload_id=upload.id
            )
        out["qty"] += sum(qtys)
        _batches(db, product, rows, upload)
    return out


def _apply_sales(db, shop, upload, kind, resolved) -> dict:
    """FR-11 keys: day|bill|pid, else day|pid|qty|amount|<upload date>|<nth identical row>.

    History is kept per day and product (key day|pid), so a day-wise Excel export and a bill-wise
    PDF of the same sales dedupe against each other; days already imported from a file are skipped.
    """
    tz = ZoneInfo(shop.timezone or settings.TIMEZONE)
    upload_day = upload.created_at.replace(tzinfo=UTC).astimezone(tz).date().isoformat()
    today = local_today(shop).isoformat()
    history = kind == "sales_history"
    lines: dict[str, dict] = {}
    seen: Counter = Counter()
    skipped = 0
    for row, product in resolved:
        day = row.get("day") or (today if kind == "daily_sales" else None)
        if not day or not row.get("qty"):
            skipped += 1
            continue
        if history:
            key = f"{day}|{product.id}"
        elif row.get("bill_no"):
            key = f"{day}|{row['bill_no']}|{product.id}"
        else:
            base = f"{day}|{product.id}|{row['qty']:g}|{row.get('amount') or 0:g}|{upload_day}"
            seen[base] += 1
            key = f"{base}|{seen[base]}"
        if key in lines:
            lines[key]["qty"] += row["qty"]
            if row.get("amount") is not None:
                lines[key]["amount"] = (lines[key]["amount"] or 0) + row["amount"]
        else:
            lines[key] = {
                "product": product,
                "day": day,
                "qty": row["qty"],
                "amount": row.get("amount"),
                "bill_no": None if history else row.get("bill_no"),
            }
    taken: set[tuple[str, int]] = set()
    if history and lines:
        days = [line["day"] for line in lines.values()]
        taken = {
            (d.isoformat(), pid)
            for d, pid in db.execute(
                select(Sale.day, Sale.product_id).where(
                    Sale.shop_id == shop.id,
                    Sale.source == "upload",
                    Sale.day.between(date.fromisoformat(min(days)), date.fromisoformat(max(days))),
                )
            )
        }
    added, dups, sold, bills = 0, 0, defaultdict(float), set()
    for key, line in lines.items():
        if (line["day"], line["product"].id) in taken:
            dups += 1
            continue
        sale = stock.record_sale(
            db,
            line["product"],
            line["qty"],
            day=date.fromisoformat(line["day"]),
            source="upload",
            amount=line["amount"],
            bill_no=line["bill_no"],
            upload_id=upload.id,
            dedupe_key=key,
            decrement_stock=False,
        )
        if sale is None:
            dups += 1
            continue
        added += 1
        sold[line["product"]] += line["qty"]
        if line["bill_no"]:
            bills.add((line["day"], line["bill_no"]))
    if kind == "daily_sales":  # one movement per product instead of one per bill line
        for product, qty in sold.items():
            stock.change_stock(
                db, product, -qty, reason="sale", source="upload", upload_id=upload.id
            )
    return {
        "sales": added,
        "duplicates": dups,
        "skipped": skipped,
        "bills": len(bills),
        "products_sold": len(sold),
    }


def _advance_onboarding(db, shop, kind) -> str | None:
    step = shop.onboarding_step
    if step == "stock" and kind == "inventory":
        shop.onboarding_step = "sales"
        text = tr(
            shop,
            "Now send 2–3 months of sales: an export from your billing app, "
            "or photos of your register (up to 15).",
            "अब 2–3 महीने की बिक्री भेजें: बिलिंग ऐप का एक्सपोर्ट, या रजिस्टर की फ़ोटो (15 तक)।",
        )
    elif step in ("stock", "sales") and kind in ("sales_history", "daily_sales"):
        shop.onboarding_step = "done"
        text = tr(
            shop,
            "Sales saved. Working out your forecast now…\n"
            "Each evening, send that day's sales PDF and I'll tell you what may run out.",
            "बिक्री सेव हो गई। अभी आपका अनुमान बना रहा हूँ…\n"
            "हर शाम उस दिन की बिक्री की PDF भेजें, मैं बताऊँगा क्या खत्म हो सकता है।",
        )
    else:
        return None
    emit(db, shop.id, "shop.updated", {"fields": ["onboarding_step"]})
    return text


def confirm(
    db: Session, shop: Shop, upload: Upload, *, channel=None, auto: bool = False
) -> list[Reply]:
    """One transaction through app.stock; the caller commits."""
    kind = upload.kind
    parsed = upload.parsed or {}
    picks, names = parsed.get("picks") or {}, parsed.get("names") or {}
    created: dict[str, Product] = {}
    resolved: list[tuple[dict, Product]] = []
    skipped_names: list[str] = []
    for row in parsed.get("rows") or []:
        product = _product_for(db, shop, row, decide(row, picks, kind, auto=auto), names, created)
        if product is None:
            if row["product_text"] not in skipped_names:
                skipped_names.append(row["product_text"])
            continue
        resolved.append((row, product))

    for norm, choice in picks.items():
        row = next(r for r in parsed["rows"] if r["norm"] == norm)
        if isinstance(choice, int):
            matching.save_alias(db, shop.id, row["product_text"], choice)
        elif choice == "new" and norm in created and created[norm].name != row["product_text"]:
            matching.save_alias(db, shop.id, row["product_text"], created[norm].id)

    if kind in ("inventory", "stock_received"):
        grouped: dict[int, tuple[Product, list[dict]]] = {}
        for row, product in resolved:
            grouped.setdefault(product.id, (product, []))[1].append(row)
        result = _apply_stock(db, upload, kind, grouped, created)
    else:
        result = _apply_sales(db, shop, upload, kind, resolved)
    result["skipped_names"] = skipped_names[:20]
    product_ids = sorted({p.id for _, p in resolved})

    now = utcnow()
    for u in members(db, upload):
        u.status, u.confirmed_at = "confirmed", now
    upload.summary = {**summarize(upload), "result": result, "auto": auto}
    emit(db, shop.id, "upload.confirmed", event_payload(upload))
    if product_ids:
        jobs.enqueue(
            db,
            shop.id,
            "forecast.refresh",
            key=f"upload-{upload.id}",
            payload={"product_ids": product_ids, "channel": channel},
        )
    replies = [Reply(_result_text(shop, upload, result, auto))]
    if text := _advance_onboarding(db, shop, kind):
        replies.append(Reply(text))
    elif kind == "daily_sales":
        # End-of-day sales turn alerts on; alerts.check then sends one shortage summary.
        due = {"shortage_due": upload.id} if product_ids else {}
        shop.meta = {**(shop.meta or {}), "alerts_enabled": True, **due}
    return replies


def _result_text(shop: Shop, upload: Upload, result: dict, auto: bool) -> str:
    s = upload.summary
    kind = upload.kind
    if kind == "inventory":
        n = result["created"] + result["updated"]
        text = tr(
            shop,
            f"✅ Saved {n} products: {result['created']} new, {result['updated']} updated.",
            f"✅ {n} सामान सेव: {result['created']} नए, {result['updated']} अपडेट।",
        )
    elif kind == "stock_received":
        n = result["created"] + result["updated"]
        text = tr(
            shop,
            f"✅ Stock added: {n} products, +{_qty(result['qty'])} units.",
            f"✅ स्टॉक जुड़ा: {n} सामान, +{_qty(result['qty'])} यूनिट।",
        )
    elif kind == "daily_sales":
        bills = (
            tr(shop, f"{result['bills']} bills, ", f"{result['bills']} बिल, ")
            if result["bills"]
            else ""
        )
        day = s.get("date_from")
        if day in (None, local_today(shop).isoformat()):
            when = tr(shop, "Today's sales", "आज की बिक्री")
        else:
            when = tr(shop, f"Sales on {_day(day)}", f"{_day(day)} की बिक्री")
        text = tr(
            shop,
            f"✅ {when}: {bills}{result['sales']} items; "
            f"{result['duplicates']} duplicates skipped.",
            f"✅ {when}: {bills}{result['sales']} आइटम; {result['duplicates']} डुप्लीकेट छोड़े।",
        )
    else:
        span = f"{_day(s['date_from'])} – {_day(s['date_to'])}" if s.get("date_from") else ""
        text = tr(
            shop,
            f"✅ Saved {_qty(result['sales'])} sales over {s['days']} days ({span}); "
            f"{result['duplicates']} duplicates skipped.",
            f"✅ {s['days']} दिन ({span}) की {_qty(result['sales'])} बिक्री सेव; "
            f"{result['duplicates']} डुप्लीकेट छोड़े।",
        )
    if result["skipped_names"]:
        names = ", ".join(escape(n) for n in result["skipped_names"][:8])
        text += tr(shop, f"\nSkipped (unknown): {names}", f"\nछोड़े (पहचान नहीं): {names}")
    return text
