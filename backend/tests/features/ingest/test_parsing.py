import io
import time
import zipfile
from datetime import date, datetime, timedelta

import pytest
from PIL import Image

from app.features.ingest import extract, rows


def _pdf_records(data: bytes):
    pages, _ = extract.pdf_pages(data)
    lines = [line for _, page, _ in pages for line in page or []]
    return rows.records(lines)


def test_stock_pdf_golden_rows(stock_pdf):
    recs, found = _pdf_records(stock_pdf())
    assert found
    assert [
        (r["product_text"], r["qty"], r["unit"], r["cost"], r["price"], r["batch"], r["expiry"])
        for r in recs
    ] == [
        ("Paracetamol 500mg", 45, "strip", 10.5, 15.0, "PC2311", "2027-03-31"),
        ("ORS sachets", 60, "sachet", 18, 22, "OR44", "2026-11-30"),
        ("Cetirizine 10mg", 40, "strip", 12, 18, None, "2027-08-31"),
        ("Dolo 650", 30, "strip", 25, 32, "DL9", "2027-01-31"),
    ]
    assert all(r["day"] is None for r in recs)  # "Stock as on <date>" is not a sale date
    assert rows.detect_kind(recs) == "inventory"


def test_billing_pdf_golden_rows(billing_pdf):
    d1, d2 = date(2026, 12, 17), date(2026, 12, 18)
    data = billing_pdf(
        [
            ("1001", d1, [("Paracetamol 500mg", 2, 15.0), ("ORS sachets", 3, 22.0)]),
            ("1002", d2, [("Dolo 650", 1, 32.0)]),
        ]
    )
    recs, _ = _pdf_records(data)
    assert [
        (r["product_text"], r["qty"], r["price"], r["amount"], r["day"], r["bill_no"]) for r in recs
    ] == [
        ("Paracetamol 500mg", 2, 15.0, 30.0, "2026-12-17", "1001"),
        ("ORS sachets", 3, 22.0, 66.0, "2026-12-17", "1001"),
        ("Dolo 650", 1, 32.0, 32.0, "2026-12-18", "1002"),
    ]
    assert rows.detect_kind(recs) == "sales_history"
    assert rows.detect_kind(recs[:2]) == "daily_sales"


def test_xlsx_golden_rows(sales_xlsx):
    recs, found = rows.records(extract.xlsx_lines(sales_xlsx(days=3)))
    start = date.today() - timedelta(days=3)
    assert found
    assert [(r["day"], r["bill_no"], r["product_text"], r["qty"], r["amount"]) for r in recs] == [
        (start.isoformat(), "B0000", "Paracetamol 500mg", 2, 30.0),
        (start.isoformat(), "B0001", "ORS sachets", 3, 66.0),
        ((start + timedelta(days=1)).isoformat(), "B0010", "Paracetamol 500mg", 3, 45.0),
        ((start + timedelta(days=1)).isoformat(), "B0011", "ORS sachets", 4, 88.0),
        ((start + timedelta(days=2)).isoformat(), "B0020", "Paracetamol 500mg", 4, 60.0),
        ((start + timedelta(days=2)).isoformat(), "B0021", "ORS sachets", 5, 110.0),
    ]


def test_csv_golden_rows():
    data = (
        "\ufeffSr.;Product Name;Stock Qty;MRP (₹);Exp. Date;Customer Name\n"
        "1;PCM 500;12;₹15.00;12/27;x\n"
        "2;Cetrizine;८;1,234.50;Dec-2026;y\n"
        "3;Grand Total;20;;;\n"
        "4;Vicks;;5;;\n"
    ).encode()
    recs, found = rows.records(extract.csv_lines(data))
    assert found
    assert [(r["product_text"], r["qty"], r["price"], r["expiry"]) for r in recs] == [
        ("PCM 500", 12, 15.0, "2027-12-31"),
        ("Cetrizine", 8, 1234.5, "2026-12-31"),
    ]


@pytest.mark.parametrize(
    "header,field",
    [
        ("Item Name", "product"),
        ("Bill Date", "day"),
        ("Bill No.", "bill_no"),
        ("Bill Amount", "amount"),
        ("Exp. Date", "expiry"),
        ("Closing Stock", "qty"),
        ("Purchase Rate", "cost"),
        ("MRP", "price"),
        ("Customer Name", None),
        ("GST Amount", None),
        ("S.No", None),
        ("दवा", "product"),
    ],
)
def test_header_fields(header, field):
    assert rows.header_field(header) == field


@pytest.mark.parametrize(
    "value,expected",
    [
        ("18-12-2026", date(2026, 12, 18)),
        ("18/12/26", date(2026, 12, 18)),
        ("2026-12-18", date(2026, 12, 18)),
        ("18 Dec 2026", date(2026, 12, 18)),
        ("Dec 18, 2026", date(2026, 12, 18)),
        ("१८-१२-२०२६", date(2026, 12, 18)),
        ("03/2027", date(2027, 3, 31)),
        ("Feb-28", date(2028, 2, 29)),
        (datetime(2026, 12, 18, 10, 30), date(2026, 12, 18)),
        (46374, date(2026, 12, 18)),
        ("31-02-2026", None),
        ("hello", None),
        (12, None),
    ],
)
def test_dates(value, expected):
    assert rows.to_date(value) == expected


def test_clean_validates_numbers():
    assert rows.clean({"product": "ORS", "qty": "₹1,200"})["qty"] == 1200
    assert rows.clean({"product": "ORS", "qty": "500000"}) is None
    assert rows.clean({"product": "ORS", "qty": "-3"}) is None
    assert rows.clean({"product": "ORS", "qty": "0"})["qty"] == 0
    assert rows.clean({"product": "12345", "qty": 1}) is None
    assert rows.clean({"product_text": "ORS", "qty": 2, "price": -5, "amount": 1e12}) | {} == {
        **rows.clean({"product_text": "ORS", "qty": 2}),
    }


def test_headerless_billing_lines():
    lines = [
        ["Shree Medical", "GSTIN 27ABCDE"],
        ["Invoice No: INV-77", "Dated 05/11/2026"],
        ["Azithromycin 500", "1", "120", "120"],
        ["Benadryl syrup", "2", "190.00"],
        ["Total", "310"],
    ]
    recs, found = rows.records(lines)
    assert not found
    assert [
        (r["product_text"], r["qty"], r["price"], r["amount"], r["day"], r["bill_no"]) for r in recs
    ] == [
        ("Azithromycin 500", 1, 120, 120, "2026-11-05", "INV-77"),
        ("Benadryl syrup", 2, None, 190, "2026-11-05", "INV-77"),
    ]


def test_detect_kind():
    inv = [{"qty": 3, "day": None}]
    one = [{"qty": 3, "day": "2026-12-18"}]
    assert rows.detect_kind(inv) == "inventory"
    assert rows.detect_kind(one, caption="maal aaya aaj") == "stock_received"
    assert rows.detect_kind(one, text="Shree Pharma Distributor\nTax invoice") == "stock_received"
    assert rows.detect_kind(inv, caption="aaj ki bikri") == "unknown"
    assert rows.detect_kind([{"qty": None, "day": None}]) == "unknown"
    assert rows.detect_kind([{"qty": None, "day": None}], hint="stock") == "inventory"


def test_sniff():
    assert extract.sniff(b"%PDF-1.7", "x.bin") == "pdf"
    assert extract.sniff(b"PK\x03\x04", "stock.xlsx") == "xlsx"
    assert extract.sniff(b"PK\x03\x04", "archive.zip") is None
    assert extract.sniff(b"\xd0\xcf\x11\xe0", "old.xls") == "xls"
    assert extract.sniff(b"\xff\xd8\xff\xe0", "page.jpg") == "image"
    assert extract.sniff(b"Item,Qty", "list.csv") == "csv"
    assert extract.sniff(b"MZ\x90\x00", "run.exe") is None


def test_zip_bomb_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b"0" * (30 * 1024 * 1024))
    with pytest.raises(extract.Unreadable, match="too_big"):
        extract.xlsx_lines(buf.getvalue())


def test_image_guards():
    with pytest.raises(extract.Unreadable, match="not_image"):
        extract.prepare_image(b"\xff\xd8\xffnot really a jpeg")
    buf = io.BytesIO()
    Image.new("1", (8000, 6000)).save(buf, "PNG")
    with pytest.raises(extract.Unreadable, match="too_big"):
        extract.prepare_image(buf.getvalue())
    small = io.BytesIO()
    Image.new("RGB", (20, 10)).save(small, "JPEG")
    assert extract.prepare_image(small.getvalue()) == (small.getvalue(), "image/jpeg")


def test_huge_pdf_page_renders_small():
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(14400, 14400))  # PDF maximum: 3 GB at a fixed 150 dpi
    c.rect(10, 10, 100, 100)
    c.save()
    started = time.perf_counter()
    image = Image.open(io.BytesIO(extract.pdf_page_image(buf.getvalue(), 0)))
    assert max(image.size) <= 2000
    assert time.perf_counter() - started < 5


def test_big_xlsx_parses_fast(sales_xlsx):
    products = tuple((f"Product {i}", 10.0 + i) for i in range(50))
    data = sales_xlsx(days=100, products=products)
    started = time.perf_counter()
    recs, _ = rows.records(extract.xlsx_lines(data))
    assert len(recs) == 5000
    assert time.perf_counter() - started < 5
