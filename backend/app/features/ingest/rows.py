"""Lines of cells → clean records: header mapping, values, bill/date context, kind detection."""

import calendar
import math
import re
from datetime import date, datetime, timedelta

MAX_QTY = 100_000
MAX_MONEY = 10_000_000
FIELDS = (
    "product",
    "category",
    "qty",
    "unit",
    "cost",
    "price",
    "expiry",
    "batch",
    "day",
    "bill_no",
    "amount",
)
KINDS = ("inventory", "sales_history", "daily_sales", "stock_received")

# Exact header text → field; generic words ("name", "item") only count as an exact match.
_EXACT = {
    "item": "product",
    "items": "product",
    "name": "product",
    "product": "product",
    "description": "product",
    "particulars": "product",
    "medicine": "product",
    "drug": "product",
    "sku": "product",
    "article": "product",
    "दवा": "product",
    "सामान": "product",
    "नाम": "product",
    "type": "category",
    "group": "category",
    "class": "category",
    "stock": "qty",
    "balance": "qty",
    "units": "qty",
    "nos": "qty",
    "sold": "qty",
    "मात्रा": "qty",
    "स्टॉक": "qty",
    "pack": "unit",
    "packing": "unit",
    "rate": "price",
    "sp": "price",
    "cp": "cost",
    "ptr": "cost",
    "exp": "expiry",
    "lot": "batch",
    "date": "day",
    "day": "day",
    "dt": "day",
    "दिनांक": "day",
    "तारीख": "day",
    "bill": "bill_no",
    "invoice": "bill_no",
    "voucher": "bill_no",
    "receipt": "bill_no",
    "total": "amount",
    "value": "amount",
    "amt": "amount",
    "net": "amount",
    "राशि": "amount",
}
# Phrases searched inside longer headers, longest first ("bill date" → day, "bill amount" → amount).
_PHRASES = sorted(
    {
        "item name": "product",
        "product name": "product",
        "medicine name": "product",
        "item description": "product",
        "product description": "product",
        "category": "category",
        "item group": "category",
        "department": "category",
        "qty": "qty",
        "quantity": "qty",
        "closing stock": "qty",
        "closing qty": "qty",
        "stock qty": "qty",
        "current stock": "qty",
        "in stock": "qty",
        "sold qty": "qty",
        "sale qty": "qty",
        "qty sold": "qty",
        "received qty": "qty",
        "bal qty": "qty",
        "unit": "unit",
        "uom": "unit",
        "pack size": "unit",
        "cost": "cost",
        "purchase rate": "cost",
        "purchase price": "cost",
        "pur rate": "cost",
        "p rate": "cost",
        "buy price": "cost",
        "mrp": "price",
        "price": "price",
        "selling price": "price",
        "sale price": "price",
        "sale rate": "price",
        "s rate": "price",
        "unit price": "price",
        "expiry": "expiry",
        "exp date": "expiry",
        "expiry date": "expiry",
        "expires": "expiry",
        "best before": "expiry",
        "use by": "expiry",
        "batch": "batch",
        "lot no": "batch",
        "date": "day",
        "bill date": "day",
        "invoice date": "day",
        "sale date": "day",
        "txn date": "day",
        "bill no": "bill_no",
        "bill number": "bill_no",
        "invoice no": "bill_no",
        "invoice number": "bill_no",
        "inv no": "bill_no",
        "voucher no": "bill_no",
        "receipt no": "bill_no",
        "amount": "amount",
        "net amount": "amount",
        "line total": "amount",
        "bill amount": "amount",
        "stock value": "amount",
        "total amount": "amount",
        "value": "amount",
    }.items(),
    key=lambda kv: -len(kv[0]),
)
_NOT_A_FIELD = re.compile(
    r"\b(customer|party|supplier|patient|doctor|hsn|gst|cgst|sgst|igst|tax|disc|discount|"
    r"mobile|phone|sr|s no|sl|sno|margin|scheme)\b"
)
_SKIP_PRODUCT = re.compile(
    r"^(sub ?total|grand total|net total|total|page \d|continued|s\.? ?no|bill no|invoice|"
    r"date\b|amount|thank)",
    re.I,
)
_BILL = re.compile(
    r"\b(?:bill|invoice|inv|receipt|voucher)\s*(?:no\.?|number|#)?\s*[:#.\-]?\s*"
    r"([A-Za-z]{0,6}[-/]?\d[\w/\-]{0,20})",
    re.I,
)
_DATE_LABEL = re.compile(r"\b(date|dated|dt)\b|दिनांक|तारीख", re.I)
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUM = re.compile(r"-?\d+(?:\.\d+)?")
_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
_DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b"), ("y", "m", "d")),
    (re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})\b"), ("d", "m", "y")),
    (
        re.compile(rf"\b(\d{{1,2}})[\s\-/.]*{_MON}[\s\-/.,']*(\d{{4}}|\d{{2}})\b", re.I),
        ("d", "b", "y"),
    ),
    (re.compile(rf"\b{_MON}\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.I), ("b", "d", "y")),
]
_MONTH_PATTERNS = [
    (re.compile(r"^\s*(\d{1,2})\s*[-/.]\s*(\d{4}|\d{2})\s*$"), ("m", "y")),
    (re.compile(rf"^\s*{_MON}[\s\-/.,']*(\d{{4}}|\d{{2}})\s*$", re.I), ("b", "y")),
]
_SUPPLIER = re.compile(
    r"\b(purchase|supplier|distributor|goods received|grn|ptr|debit note)\b", re.I
)
_CAPTION_KIND = [
    (
        re.compile(r"receiv|purchase|supplier|aaya|aaye|mila|आया|आए|खरीद|माल", re.I),
        "stock_received",
    ),
    (re.compile(r"sale|sold|bikri|bika|बिक्री|बिका|bill", re.I), "sales"),
    (re.compile(r"stock|inventory|स्टॉक|maal list", re.I), "inventory"),
]


def _norm_header(value) -> str:
    text = str(value or "").lower().translate(_DEVANAGARI_DIGITS)
    return " ".join(re.sub(r"[^\w\s\u0900-\u097f]|_", " ", text).split())


def header_field(value) -> str | None:
    key = _norm_header(value)
    if not key or len(key) > 40 or _NOT_A_FIELD.search(key):
        return None
    if key in _EXACT:
        return _EXACT[key]
    for phrase, field in _PHRASES:
        if re.search(rf"\b{re.escape(phrase)}\b", key):
            return field
    return None


def map_header(cells: list) -> dict[str, int] | None:
    """{field: column} when the row looks like a header (a product column plus one more)."""
    mapping: dict[str, int] = {}
    for i, cell in enumerate(cells):
        if not isinstance(cell, str):
            continue
        field = header_field(cell)
        if field and field not in mapping:
            mapping[field] = i
    return mapping if "product" in mapping and len(mapping) >= 2 else None


def to_number(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return None if math.isnan(value) or math.isinf(value) else float(value)
    text = str(value).translate(_DEVANAGARI_DIGITS).replace(",", "")
    m = _NUM.search(text)
    return float(m.group()) if m else None


def _clamp(value, top: float) -> float | None:
    n = to_number(value)
    return n if n is not None and 0 <= n <= top else None


def _year(y: str) -> int:
    n = int(y)
    return n + 2000 if n < 100 else n


def _build(parts: dict, *, month_end: bool = False) -> date | None:
    try:
        y = _year(parts["y"])
        m = _MONTHS[parts["b"][:3].lower()] if "b" in parts else int(parts["m"])
        d = calendar.monthrange(y, m)[1] if month_end else int(parts["d"])
        out = date(y, m, d)
    except (KeyError, ValueError):
        return None
    return out if 2000 <= out.year <= 2100 else None


def to_date(value) -> date | None:
    """Day-first Indian dates, Excel serials, datetimes; MM/YY expiry → last day of that month."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.date() if 2000 <= value.year <= 2100 else None
    if isinstance(value, date):
        return value if 2000 <= value.year <= 2100 else None
    if isinstance(value, int | float):
        if 36526 <= value <= 73050:  # Excel serials for 2000–2100
            return date(1899, 12, 30) + timedelta(days=int(value))
        return None
    text = str(value).translate(_DEVANAGARI_DIGITS).strip()
    if not text or len(text) > 60:
        return None
    for pattern, order in _MONTH_PATTERNS:
        if m := pattern.match(text):
            return _build(dict(zip(order, m.groups(), strict=True)), month_end=True)
    for pattern, order in _DATE_PATTERNS:
        if m := pattern.search(text):
            return _build(dict(zip(order, m.groups(), strict=True)))
    return None


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return " ".join(str(value).split())


def clean(raw: dict) -> dict | None:
    """Validated record from mapped cells or LLM/vision output; None for a non-product line."""
    product = _text(raw.get("product") or raw.get("product_text"))[:120]
    if not product or not re.search(r"[^\W\d_]", product) or _SKIP_PRODUCT.match(product):
        return None
    qty = to_number(raw.get("qty"))
    if qty is not None and not 0 <= qty <= MAX_QTY:  # 0 = out of stock in a stock list
        return None
    day, expiry = to_date(raw.get("day")), to_date(raw.get("expiry"))
    bill = _text(raw.get("bill_no"))[:40] or None
    return {
        "product_text": product,
        "qty": qty,
        "unit": _text(raw.get("unit"))[:20] or None,
        "category": _text(raw.get("category"))[:60] or None,
        "cost": _clamp(raw.get("cost"), MAX_MONEY),
        "price": _clamp(raw.get("price"), MAX_MONEY),
        "amount": _clamp(raw.get("amount"), MAX_MONEY),
        "expiry": expiry.isoformat() if expiry else None,
        "batch": _text(raw.get("batch"))[:40] or None,
        "day": day.isoformat() if day else None,
        "bill_no": bill,
    }


def _context(cells: list, ctx: dict) -> None:
    """A non-row line like "Bill No: 1023  Date: 18-12-2026" sets bill/date for the rows below."""
    line = " ".join(_text(c) for c in cells)
    if m := _BILL.search(line):
        ctx["bill_no"] = m.group(1)
    # "Stock as on 19-12-2026" above a stock list is not a sale date.
    if (m or _DATE_LABEL.search(line)) and (day := to_date(line)):
        ctx["day"] = day.isoformat()


def _is_number(value) -> bool:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return True
    return bool(re.fullmatch(r"[₹rs.\s]*-?[\d,]+(\.\d+)?\s*", str(value or "").lower()))


def _headerless(cells: list) -> dict | None:
    """Billing-text line "<name> | qty | [rate] | amount" with no header row at all."""
    cells = [c for c in cells if _text(c)]
    if len(cells) < 2 or _is_number(cells[0]) or not all(_is_number(c) for c in cells[1:4]):
        return None
    nums = [to_number(c) for c in cells[1:4]]
    raw = {"product": cells[0], "qty": nums[0]}
    if len(nums) == 3:
        raw["price"], raw["amount"] = nums[1], nums[2]
    elif len(nums) == 2:
        raw["amount"] = nums[1]
    return raw


def records(lines: list[list | None], *, mapping: dict | None = None) -> tuple[list[dict], bool]:
    """(records, header_found). None in `lines` starts a new sheet (header looked up again)."""
    initial, found = mapping, mapping is not None
    out: list[dict] = []
    loose: list[dict] = []
    ctx: dict = {}
    for cells in lines:
        if cells is None:
            mapping, ctx = initial, {}
            continue
        if not any(_text(c) for c in cells):
            continue
        if m := map_header(cells):
            mapping, found = m, True
            continue
        raw = None
        if mapping:
            raw = {field: cells[col] for field, col in mapping.items() if col < len(cells)}
        elif not found:
            raw = _headerless(cells)
        rec = clean(raw) if raw else None
        if rec is None or (mapping and "qty" in mapping and rec["qty"] is None):
            _context(cells, ctx)
            continue
        rec["day"] = rec["day"] or ctx.get("day")
        rec["bill_no"] = rec["bill_no"] or ctx.get("bill_no")
        (out if mapping else loose).append(rec)
    return (out if found else loose), found


def detect_kind(
    rows: list[dict], *, text: str = "", caption: str | None = None, hint: str | None = None
) -> str:
    """inventory / sales_history / daily_sales / stock_received, or "unknown" to ask."""
    days = {r["day"] for r in rows if r.get("day")}
    by_caption = next((k for p, k in _CAPTION_KIND if caption and p.search(caption)), None)
    if by_caption == "stock_received" or (_SUPPLIER.search(text or "") and len(days) <= 1):
        return "stock_received"
    if by_caption == "inventory" and not days:
        return "inventory"
    if days:
        return "daily_sales" if len(days) == 1 else "sales_history"
    if any(r.get("qty") is not None for r in rows) and by_caption != "sales":
        return "inventory"
    if hint == "stock":
        return "inventory"
    return "unknown"
