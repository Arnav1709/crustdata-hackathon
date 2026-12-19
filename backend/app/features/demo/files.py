"""Writes the demo files into DATA_DIR/demo: PDFs, XLSX, voice notes, images and recorded.json."""

import hashlib
import json
import logging
import shutil
import subprocess
import tempfile
import textwrap
from datetime import date, datetime
from pathlib import Path

import numpy as np
from openpyxl import Workbook
from openpyxl.styles import Font
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.categories import CATEGORIES
from app.config import settings
from app.features.demo import catalog

log = logging.getLogger(__name__)

# name → (kind, label); the tray in the Live demo lists them in this order.
FILES = {
    "01_inventory.pdf": ("inventory", "Stock list (PDF)"),
    "02_sales_90d.xlsx": ("sales_history", "90-day sales (Excel)"),
    "02b_sales_90d_billing.pdf": ("sales_history", "90-day bills (PDF)"),
    "03_billing_today.pdf": ("daily_sales", "Today's bills (PDF)"),
    "04_voice_sold.ogg": ("voice", "Voice: PCM 12, ORS 8, Cetirizine 5 sold"),
    "05_voice_received.ogg": ("voice", "Voice: 20 ORS received"),
    "06_voice_question.ogg": ("voice", "Voice: how much ORS?"),
    "07_register_page.jpg": ("daily_sales", "Register page (photo)"),
    "08_vendor_reply.png": ("vendor_reply", "Vendor reply (screenshot)"),
}

# name → (spoken by `say`, what speech-to-text returns). Number-first phrasing is what Groq
# Whisper heard best from the Lekha voice; "सेट्रीज़ीन पाँच" came back as "से 35".
VOICE = {
    "04_voice_sold.ogg": (
        "आज बारह पत्ते पीसीएम, आठ पैकेट ओआरएस, और पाँच पत्ते सिट्रीज़िन बिके",
        "आज PCM 12, ORS 8 और सिट्रीज़िन 5 बिके",
    ),
    "05_voice_received.ogg": ("बीस पैकेट ओआरएस आए हैं", "20 पैकेट ORS आए हैं"),
    "06_voice_question.ogg": ("ओआरएस का कितना स्टॉक है", "ओआरएस का कितना स्टॉक है?"),
}
SAY_RATE = {"05_voice_received.ogg": 150}  # words per minute; slower made "ORS" clear

# (as written in the register, catalogue name, qty)
REGISTER = [
    ("PCM 500", "Paracetamol 500mg", 10),
    ("Dolo 650", "Dolo 650", 4),
    ("ORS", "ORS sachets", 6),
    ("Cetrizine", "Cetirizine 10mg", 5),
    ("Vicks", "Vicks VapoRub 50ml", 1),
    ("Eno", "Eno sachet", 3),
    ("Combiflam", "Combiflam", 2),
]

VENDOR = catalog.SUPPLIERS[0]
VENDOR_ASK = (
    "Namaste Rakesh ji, Paracetamol 500mg 200 strip chahiye. "
    "Rate aur delivery batayein? - Priya Medical Store"
)
VENDOR_REPLY = "PCM 500 ₹14.5/strip, kal tak delivery"

BILLS_PER_PAGE = 48  # fits page 1 under the title too
FONT_DIRS = [
    Path("/System/Library/Fonts"),
    Path("/System/Library/Fonts/Supplemental"),
    Path("/usr/share/fonts/truetype/dejavu"),
]
STYLES = getSampleStyleSheet()
GRID = TableStyle(
    [
        ("FONT", (0, 0), (-1, -1), "Helvetica", 8),
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f1ee")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#7a8a85")),
        ("ALIGN", (-3, 1), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]
)


def demo_dir() -> Path:
    return settings.DATA_DIR / "demo"


def write_files(today: date | None = None, *, audio: bool = True) -> list[Path]:
    """Deterministic for a given date. Audio is only (re)made when missing or its text changed."""
    today = today or date.today()
    out = demo_dir()
    out.mkdir(parents=True, exist_ok=True)
    history = catalog.sales_history(today)
    _inventory_pdf(out / "01_inventory.pdf", today, history)
    _sales_xlsx(out / "02_sales_90d.xlsx", today, history)
    _sales_billing_pdf(out / "02b_sales_90d_billing.pdf", history)
    _billing_today_pdf(out / "03_billing_today.pdf", today)
    for name, (spoken, _) in VOICE.items():
        _voice(out / name, spoken, rate=SAY_RATE.get(name), enabled=audio)
    _register_jpg(out / "07_register_page.jpg", today)
    _vendor_png(out / "08_vendor_reply.png")
    (out / "08_vendor_reply.txt").write_text(vendor_text() + "\n", encoding="utf-8")
    _recorded_json(out, today)
    return [out / name for name in FILES if (out / name).exists()]


def vendor_text() -> str:
    return f"{VENDOR['name']}: {VENDOR_REPLY}"


def register_rows(today: date) -> list[dict]:
    items = catalog.by_name()
    return [
        {"product_text": text, "qty": qty, "day": today.isoformat(), "amount": qty * items[n].price}
        for text, n, qty in REGISTER
    ]


def _recorded_json(out: Path, today: date) -> None:
    """sha256 of each file's bytes → what STT / vision would return (llm DEMO_MODE fallback)."""
    payloads = {name: {"transcript": heard} for name, (_, heard) in VOICE.items()}
    payloads["07_register_page.jpg"] = {"vision": {"rows": register_rows(today)}}
    payloads["08_vendor_reply.png"] = {"vision": {"text": vendor_text()}}
    recorded = {}
    for name, payload in payloads.items():
        path = out / name
        if path.exists():
            recorded[hashlib.sha256(path.read_bytes()).hexdigest()] = {"file": name, **payload}
    text = json.dumps(recorded, ensure_ascii=False, indent=2, sort_keys=True)
    (out / "recorded.json").write_text(text + "\n", encoding="utf-8")


def _pdf(path: Path, title: str, subtitle: str, story: list) -> None:
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=title,
        author=catalog.SHOP["name"],
        invariant=1,  # fixed IDs and dates, so regenerating gives the same bytes
    )
    head = [
        Paragraph(f"{catalog.SHOP['name']}, {catalog.SHOP['city']}", STYLES["Title"]),
        Paragraph(subtitle, STYLES["Heading3"]),
        Spacer(1, 4 * mm),
    ]
    doc.build(head + story)


def _table(header: list[str], rows: list[list], widths: list[float]) -> Table:
    table = Table([header, *rows], colWidths=[w * mm for w in widths], repeatRows=1)
    table.setStyle(GRID)
    return table


def _money(value: float) -> str:
    return f"{value:,.2f}"


def _inventory_pdf(path: Path, today: date, history) -> None:
    opening = catalog.opening_stock(today, history)
    rows, value = [], 0.0
    for n, item in enumerate(catalog.CATALOG, 1):
        batches = opening[item.name]
        qty = sum(b.qty for b in batches)
        value += qty * item.cost
        rows.append(
            [
                n,
                item.name,
                CATEGORIES[item.category]["en"],
                item.unit,
                batches[0].batch_no,
                f"{batches[0].expiry:%m/%Y}",
                qty,
                _money(item.cost),
                _money(item.price),
            ]
        )
    header = ["S.No", "Item Name", "Category", "Unit", "Batch", "Expiry", "Qty", "Cost", "MRP"]
    story = [
        _table(header, rows, [10, 52, 30, 14, 18, 16, 14, 16, 16]),
        Spacer(1, 4 * mm),
        Paragraph(f"{len(rows)} items. Stock value at cost: Rs. {_money(value)}", STYLES["Normal"]),
    ]
    _pdf(path, "Stock statement", "Stock Statement (item-wise)", story)


def _sales_xlsx(path: Path, today: date, history) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["Date", "Item Name", "Category", "Qty", "Rate", "Amount"])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for day, item, qty in history:
        ws.append(
            [day, item.name, CATEGORIES[item.category]["en"], qty, item.price, qty * item.price]
        )
        ws.cell(ws.max_row, 1).number_format = "DD-MM-YYYY"
    for col, width in zip("ABCDEF", (12, 30, 18, 8, 10, 12), strict=True):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    stamp = datetime(today.year, today.month, today.day)
    wb.properties.created = wb.properties.modified = stamp
    wb.properties.creator = catalog.SHOP["name"]
    wb.save(path)


def _bills_of_history(history) -> list[list]:
    """Groups each day's item totals into bills of up to 3 lines, numbered across the period."""
    rows, n = [], 1
    by_day: dict[date, list] = {}
    for day, item, qty in history:
        by_day.setdefault(day, []).append((item, qty))
    for day, lines in by_day.items():
        for i, (item, qty) in enumerate(lines):
            if i and i % 3 == 0:
                n += 1
            bill = f"PMS-{day:%y%m}-{n:05d}"
            rows.append(
                [
                    bill,
                    f"{day:%d-%m-%Y}",
                    item.name,
                    qty,
                    _money(item.price),
                    _money(qty * item.price),
                ]
            )
        n += 1
    return rows


def _sales_billing_pdf(path: Path, history) -> None:
    rows = _bills_of_history(history)
    header = ["Bill No", "Date", "Item", "Qty", "Rate", "Amount"]
    # One table per page: reportlab re-splits one 3,000-row table page by page (slow).
    story = []
    for i in range(0, len(rows), BILLS_PER_PAGE):
        story += [
            _table(header, rows[i : i + BILLS_PER_PAGE], [32, 24, 62, 14, 20, 24]),
            PageBreak(),
        ]
    story.pop()
    total = sum(qty * item.price for _, item, qty in history)
    story.append(
        Paragraph(f"{len(rows)} lines. Total sales: Rs. {_money(total)}", STYLES["Normal"])
    )
    _pdf(path, "Sales register", "Sales Register: last 90 days (bill-wise)", story)


def _billing_today_pdf(path: Path, today: date) -> None:
    bills = catalog.todays_bills(today)
    rows = [
        [
            b["bill_no"],
            f"{today:%d-%m-%Y}",
            b["time"],
            b["item"].name,
            b["qty"],
            _money(b["item"].price),
            _money(b["qty"] * b["item"].price),
        ]
        for b in bills
    ]
    total = sum(b["qty"] * b["item"].price for b in bills)
    count = len({b["bill_no"] for b in bills})
    header = ["Bill No", "Date", "Time", "Item", "Qty", "Rate", "Amount"]
    story = [
        _table(header, rows, [30, 22, 14, 60, 12, 20, 24]),
        Spacer(1, 4 * mm),
        Paragraph(
            f"{count} bills, {len(rows)} items. Total: Rs. {_money(total)}", STYLES["Normal"]
        ),
    ]
    _pdf(path, "Day book", f"Day Book: {today:%d-%m-%Y}", story)


def _voice(path: Path, spoken: str, *, rate: int | None, enabled: bool) -> None:
    txt = path.with_suffix(".txt")
    if not enabled or (path.exists() and txt.exists() and txt.read_text("utf-8").strip() == spoken):
        return
    if not (shutil.which("say") and shutil.which("ffmpeg")):
        log.warning("skipping %s: needs macOS `say` and ffmpeg", path.name)
        return
    with tempfile.TemporaryDirectory() as tmp:
        aiff = Path(tmp) / "voice.aiff"
        speed = ["-r", str(rate)] if rate else []
        subprocess.run(
            ["say", "-v", "Lekha", *speed, "-o", str(aiff), spoken], check=True, timeout=60
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(aiff), "-c:a", "libopus",
             "-b:a", "24k", "-ac", "1", "-ar", "48000", "-map_metadata", "-1",
             "-fflags", "+bitexact", str(path)],
            check=True,
            timeout=60,
        )  # fmt: skip
    txt.write_text(spoken + "\n", encoding="utf-8")


def _font(size: int, *names: str) -> ImageFont.FreeTypeFont:
    for name in names:
        for folder in FONT_DIRS:
            if (folder / name).exists():
                try:
                    return ImageFont.truetype(str(folder / name), size)
                except OSError:
                    continue
    return ImageFont.load_default(size)


def _register_jpg(path: Path, today: date) -> None:
    rng = np.random.default_rng(catalog.SEED + 3)
    w, h = 900, 1200
    page = Image.new("RGB", (w, h), (250, 245, 228))
    draw = ImageDraw.Draw(page)
    for y in range(170, h - 40, 64):
        draw.line([(30, y), (w - 30, y)], fill=(170, 200, 225), width=2)
    draw.line([(110, 30), (110, h - 30)], fill=(220, 90, 90), width=3)
    hand = _font(46, "Bradley Hand Bold.ttf", "Noteworthy.ttc", "DejaVuSans.ttf")
    ink = (28, 48, 140)
    draw.text((140, 60), "Sale Register", font=hand, fill=ink)
    draw.text((600, 66), f"{today:%d/%m/%y}", font=hand, fill=ink)
    draw.text((140, 175), "Item", font=hand, fill=ink)
    draw.text((520, 175), "Qty", font=hand, fill=ink)
    draw.text((680, 175), "Amt", font=hand, fill=ink)
    for i, row in enumerate(register_rows(today)):
        y = 240 + i * 64 + int(rng.integers(-6, 4))
        dx = int(rng.integers(-8, 10))
        draw.text((140 + dx, y), row["product_text"], font=hand, fill=ink)
        draw.text((530 + dx, y), str(row["qty"]), font=hand, fill=ink)
        draw.text((680 + dx, y), f"{row['amount']:.0f}/-", font=hand, fill=ink)
    total = sum(r["amount"] for r in register_rows(today))
    y = 240 + len(REGISTER) * 64 + 20
    draw.line([(660, y), (840, y)], fill=ink, width=3)
    draw.text((560, y + 8), f"Total {total:.0f}/-", font=hand, fill=ink)
    # A slightly rotated page on a desk reads as a phone photo.
    photo = Image.new("RGB", (980, 1280), (92, 74, 60))
    photo.paste(page.rotate(1.2, expand=True, fillcolor=(92, 74, 60)), (20, 10))
    photo.save(path, "JPEG", quality=82, optimize=True)


def _bubble(draw, text: str, *, right: bool, top: int, font, small, stamp: str) -> int:
    lines = textwrap.wrap(text, 30)
    line_h = 34
    width = max(draw.textlength(line, font=font) for line in lines) + 40
    height = line_h * len(lines) + 46
    x0 = 540 - 24 - width if right else 24
    fill = (220, 248, 198) if right else (255, 255, 255)
    draw.rounded_rectangle([x0, top, x0 + width, top + height], radius=16, fill=fill)
    for i, line in enumerate(lines):
        draw.text((x0 + 18, top + 12 + i * line_h), line, font=font, fill=(17, 27, 33))
    draw.text((x0 + width - 62, top + height - 28), stamp, font=small, fill=(102, 119, 129))
    return top + height + 22


def _vendor_png(path: Path) -> None:
    img = Image.new("RGB", (540, 960), (236, 229, 221))
    draw = ImageDraw.Draw(img)
    names = ("Helvetica.ttc", "DejaVuSans.ttf")  # both have the ₹ glyph
    font, small, bold = _font(24, *names), _font(17, *names), _font(26, *names)
    draw.rectangle([0, 0, 540, 96], fill=(7, 94, 84))
    draw.ellipse([20, 22, 72, 74], fill=(200, 214, 210))
    draw.text((38, 34), VENDOR["name"][0], font=bold, fill=(7, 94, 84))
    draw.text((88, 22), VENDOR["name"], font=bold, fill="white")
    draw.text((88, 58), "online", font=small, fill=(210, 235, 230))
    draw.rounded_rectangle([225, 120, 315, 150], radius=8, fill=(225, 242, 250))
    draw.text((243, 124), "TODAY", font=small, fill=(84, 101, 111))
    top = _bubble(draw, VENDOR_ASK, right=True, top=176, font=font, small=small, stamp="10:41")
    _bubble(draw, VENDOR_REPLY, right=False, top=top, font=font, small=small, stamp="10:44")
    img.save(path, "PNG", optimize=True)
