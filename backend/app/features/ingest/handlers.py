from html import escape

from app import matching
from app.agent.registry import action, expect, handler
from app.agent.types import Ctx, NotFound, Reply
from app.features.ingest import extract, service
from app.features.ingest.rows import KINDS
from app.models import Product, Upload


@handler(name="ingest.files", kinds={"document", "photo"}, priority=30)
def on_file(ctx: Ctx) -> list[Reply] | None:
    stored = ctx.inbound.file
    if stored is None:
        return None
    ftype = extract.sniff_path(stored.path, stored.filename)
    if ftype is None:
        return [
            Reply(
                ctx.t(
                    "I can read PDF, Excel (xlsx, xls) and CSV files, and photos of pages.",
                    "मैं PDF, Excel (xlsx, xls), CSV फ़ाइलें और पन्नों की फ़ोटो पढ़ सकता हूँ।",
                )
            )
        ]
    return service.receive(ctx, stored, ftype)


def _review_upload(ctx: Ctx, args: list[str]) -> tuple[Upload | None, list[Reply]]:
    """The upload when it's waiting for review, else the reply explaining why not."""
    upload = service.batch_primary(ctx.db, ctx.owned(Upload, args[0] if args else ""))
    if upload.status == "review":
        return upload, []
    text = {
        "confirmed": ("Already saved ✓", "पहले ही सेव हो चुका ✓"),
        "cancelled": ("This file was cancelled.", "यह फ़ाइल रद्द हो चुकी है।"),
        "failed": ("I couldn't read this file.", "यह फ़ाइल पढ़ी नहीं जा सकी।"),
    }.get(upload.status, ("Still reading this file…", "फ़ाइल अभी पढ़ रहा हूँ…"))
    return None, [Reply(ctx.t(*text))]


@action("ingest.confirm")
def confirm(ctx: Ctx, args: list[str]) -> list[Reply]:
    upload, replies = _review_upload(ctx, args)
    if upload is None:
        return replies
    if upload.kind not in KINDS:
        return [service.ask_kind(ctx.shop, upload)]
    service.clear_pending_name(ctx.shop, upload)
    return service.confirm(ctx.db, ctx.shop, upload, channel=ctx.inbound.channel)


@action("ingest.cancel")
def cancel(ctx: Ctx, args: list[str]) -> list[Reply]:
    upload = service.batch_primary(ctx.db, ctx.owned(Upload, args[0] if args else ""))
    if upload.status not in service.OPEN:
        return _review_upload(ctx, args)[1]
    service.clear_pending_name(ctx.shop, upload)
    service.cancel(ctx.db, ctx.shop, upload)
    name = escape(upload.filename or "")
    return [
        Reply(
            ctx.t(
                f"Cancelled. Nothing from <b>{name}</b> was saved.",
                f"रद्द किया। <b>{name}</b> से कुछ भी सेव नहीं हुआ।",
            )
        )
    ]


@action("ingest.kind")
def kind(ctx: Ctx, args: list[str]) -> list[Reply]:
    upload, replies = _review_upload(ctx, args)
    if upload is None:
        return replies
    if len(args) < 2 or args[1] not in KINDS:
        raise NotFound(f"kind {args[1:]}")
    return [service.set_kind(ctx.db, ctx.shop, upload, args[1])]


def _left(ctx: Ctx, upload: Upload) -> str:
    n = upload.summary["unclear_count"]
    if not n:
        return ctx.t(
            "All names sorted. Tap Confirm to save.", "सारे नाम तय। सेव करने के लिए पक्का करें दबाएँ।"
        )
    return ctx.t(f"{n} unclear left.", f"{n} नाम बाकी।")


@action("ingest.pick")
def pick(ctx: Ctx, args: list[str]) -> list[Reply]:
    upload, replies = _review_upload(ctx, args)
    if upload is None:
        return replies
    try:
        row, choice = int(args[1]), args[2]
        upload.parsed["rows"][row]
    except (IndexError, ValueError) as exc:
        raise NotFound(f"pick {args}") from exc
    if choice not in ("new", "skip"):
        product = ctx.owned(Product, choice)
        text = service.pick(ctx.db, ctx.shop, upload, row, product.id)
        msg = ctx.t(
            f"✓ {escape(text)} → <b>{escape(product.name)}</b>. I'll remember this name.",
            f"✓ {escape(text)} → <b>{escape(product.name)}</b>। यह नाम याद रखूँगा।",
        )
    elif choice == "skip":
        text = service.pick(ctx.db, ctx.shop, upload, row, "skip")
        msg = ctx.t(f"{escape(text)} will be skipped.", f"{escape(text)} छोड़ दिया जाएगा।")
    else:
        text = service.pick(ctx.db, ctx.shop, upload, row, "new")
        ctx.expect("ingest.new_product", {"upload_id": upload.id, "row": row})
        msg = ctx.t(
            f"{escape(text)} will be added as a new product. "
            "To name it differently, type the name now.",
            f"{escape(text)} नए सामान के रूप में जुड़ेगा। दूसरा नाम देना हो तो अभी लिखें।",
        )
    return [Reply(f"{msg}\n{_left(ctx, upload)}", buttons=[service.confirm_row(ctx.shop, upload)])]


@expect("ingest.new_product")
def new_product_name(ctx: Ctx, data: dict) -> list[Reply] | None:
    text = (ctx.inbound.text or "").strip() if ctx.inbound.kind == "text" else ""
    upload = ctx.db.get(Upload, data.get("upload_id") or 0)
    if not text or upload is None or upload.shop_id != ctx.shop.id or upload.status != "review":
        return None
    ctx.clear_expect()
    row, text = data.get("row", 0), text[:120]
    product = service.confident(matching.match_product(ctx.db, ctx.shop.id, text), text)
    if product:
        original = service.pick(ctx.db, ctx.shop, upload, row, product.id)
        msg = ctx.t(
            f"✓ {escape(original)} → <b>{escape(product.name)}</b>. I'll remember this name.",
            f"✓ {escape(original)} → <b>{escape(product.name)}</b>। यह नाम याद रखूँगा।",
        )
    else:
        service.name_new(upload, row, text)
        msg = ctx.t(
            f"✓ New product: <b>{escape(text)}</b>.", f"✓ नया सामान: <b>{escape(text)}</b>।"
        )
    return [Reply(f"{msg}\n{_left(ctx, upload)}", buttons=[service.confirm_row(ctx.shop, upload)])]
