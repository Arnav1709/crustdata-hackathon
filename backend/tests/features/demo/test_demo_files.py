import hashlib
import json
from datetime import date

import pdfplumber
from openpyxl import load_workbook

from app import matching
from app.features.demo import catalog
from app.features.demo.files import (
    BILLS_PER_PAGE,
    FILES,
    REGISTER,
    VOICE,
    demo_dir,
    vendor_text,
    write_files,
)

TODAY = date(2026, 12, 19)


def _rows(path, pages=None):
    with pdfplumber.open(path) as pdf:
        picked = [pdf.pages[i] for i in pages] if pages else pdf.pages
        rows = [row for page in picked for table in page.extract_tables() for row in table]
    return [r for r in rows if r[0] not in ("S.No", "Bill No")]


def test_files_parse_into_catalog_rows():
    paths = write_files(TODAY, audio=False)
    assert [p.name for p in paths] == [n for n in FILES if not n.endswith(".ogg")]
    history = catalog.sales_history(TODAY)
    opening = catalog.opening_stock(TODAY, history)

    inventory = _rows(demo_dir() / "01_inventory.pdf")
    assert [(r[1], int(r[6])) for r in inventory] == [
        (item.name, sum(b.qty for b in opening[item.name])) for item in catalog.CATALOG
    ]

    billing = _rows(demo_dir() / "02b_sales_90d_billing.pdf", pages=[0, -1])
    expected = [(f"{d:%d-%m-%Y}", item.name, qty) for d, item, qty in history]
    tail = len(history) % BILLS_PER_PAGE or BILLS_PER_PAGE
    assert [(r[1], r[2], int(r[3])) for r in billing] == expected[:BILLS_PER_PAGE] + expected[
        -tail:
    ]
    assert len({(r[0], r[2]) for r in billing}) == len(billing)

    today = _rows(demo_dir() / "03_billing_today.pdf")
    names = {item.name for item in catalog.CATALOG}
    assert len({r[0] for r in today}) == 38 and {r[1] for r in today} == {"19-12-2026"}
    serial = int(billing[-1][0].rsplit("-", 1)[1])  # today's bills continue the register
    assert (
        today[0][0] == f"PMS-2612-{serial + 1:05d}"
        and today[-1][0] == f"PMS-2612-{serial + 38:05d}"
    )
    assert {r[3] for r in today} <= names and len({(r[0], r[3]) for r in today}) == len(today)

    sheet = load_workbook(demo_dir() / "02_sales_90d.xlsx").active
    xlsx = [(r[0].date(), r[1], r[3]) for r in sheet.iter_rows(min_row=2, values_only=True)]
    assert xlsx == [(d, item.name, qty) for d, item, qty in history]


def test_history_has_weekday_pattern_and_trend():
    history = catalog.sales_history(TODAY)
    assert {d for d, _, _ in history} == {
        date.fromordinal(TODAY.toordinal() - n) for n in range(1, 91)
    }
    dolo = [(d, q) for d, item, q in history if item.name == "Dolo 650"]
    first, last = sum(q for _, q in dolo[:30]), sum(q for _, q in dolo[-30:])
    assert last > first * 1.2
    by_weekday = [0] * 7
    for d, _, q in history:
        by_weekday[d.weekday()] += q
    assert by_weekday[5] > by_weekday[6] * 1.3  # Saturday rush, quiet Sunday


def test_recorded_json_matches_files():
    write_files(TODAY, audio=False)
    for name, (spoken, _) in VOICE.items():  # stand-ins for the macOS-only audio
        (demo_dir() / name).write_bytes(spoken.encode())
    write_files(TODAY, audio=False)
    recorded = json.loads((demo_dir() / "recorded.json").read_text("utf-8"))
    by_file = {entry["file"]: (sha, entry) for sha, entry in recorded.items()}
    assert set(by_file) == {n for n in FILES if n.endswith((".ogg", ".jpg", ".png"))}
    for name, (sha, _) in by_file.items():
        assert hashlib.sha256((demo_dir() / name).read_bytes()).hexdigest() == sha
    assert by_file["04_voice_sold.ogg"][1]["transcript"] == VOICE["04_voice_sold.ogg"][1]
    rows = by_file["07_register_page.jpg"][1]["vision"]["rows"]
    assert rows[0] == {"product_text": "PCM 500", "qty": 10, "day": "2026-12-19", "amount": 200.0}
    assert by_file["08_vendor_reply.png"][1]["vision"] == {"text": vendor_text()}
    assert "₹14.5" in (demo_dir() / "08_vendor_reply.txt").read_text("utf-8")


def test_regenerating_gives_identical_bytes():
    write_files(TODAY, audio=False)
    first = {p.name: p.read_bytes() for p in demo_dir().iterdir()}
    write_files(TODAY, audio=False)
    assert {p.name: p.read_bytes() for p in demo_dir().iterdir()} == first


def test_aliases_are_unambiguous():
    names = {matching.normalize(item.name) for item in catalog.CATALOG}
    assert len(names) == len(catalog.CATALOG)
    owner = {}
    for item in catalog.CATALOG:
        for alias in item.aliases:
            norm = matching.normalize(alias)
            assert owner.setdefault(norm, item.name) == item.name, alias
            assert norm not in names or norm == matching.normalize(item.name), alias
    assert {n for _, n, _ in REGISTER} <= {item.name for item in catalog.CATALOG}
