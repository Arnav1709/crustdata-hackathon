"""Ingest fixtures: PDFs, workbooks and photos generated in the test (no committed binaries)."""

import io
from datetime import date, datetime, timedelta

import openpyxl
import pytest
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

from app import storage

STOCK_ROWS = [
    ["Paracetamol 500mg", "Fever & pain", "45", "strip", "10.50", "15.00", "PC2311", "03/2027"],
    ["ORS sachets", "ORS", "60", "sachet", "18", "22", "OR44", "11/2026"],
    ["Cetirizine 10mg", "Anti-allergy", "40", "strip", "12", "18", "", "08/2027"],
    ["Dolo 650", "", "30", "strip", "25", "32", "DL9", "01/2027"],
]


@pytest.fixture
def stock_pdf():
    def make(rows=STOCK_ROWS):
        buf = io.BytesIO()
        header = ["Item Name", "Category", "Qty", "Unit", "Cost", "MRP", "Batch", "Expiry"]
        table = Table([header, *rows])
        table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
        title = Paragraph(
            "Priya Medical Store - Stock as on 19-12-2026", getSampleStyleSheet()["Title"]
        )
        SimpleDocTemplate(buf, pagesize=A4).build([title, table])
        return buf.getvalue()

    return make


@pytest.fixture
def billing_pdf():
    """Billing-app print: a "Bill No / Date" line, then item lines, per bill."""

    def make(bills, *, title="Sales register"):
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        c.drawString(40, 810, title)
        y = 780
        for bill_no, day, items in bills:
            if y < 120:
                c.showPage()
                y = 800
            c.drawString(40, y, f"Bill No: {bill_no}")
            c.drawString(300, y, f"Date: {day:%d-%m-%Y}")
            y -= 18
            for x, h in zip((40, 300, 380, 460), ("Item", "Qty", "Rate", "Amount"), strict=True):
                c.drawString(x, y, h)
            y -= 16
            total = 0
            for name, qty, rate in items:
                c.drawString(40, y, name)
                c.drawRightString(330, y, str(qty))
                c.drawRightString(420, y, f"{rate:.2f}")
                c.drawRightString(510, y, f"{qty * rate:.2f}")
                total += qty * rate
                y -= 14
            c.drawString(40, y, "Total")
            c.drawRightString(510, y, f"{total:.2f}")
            y -= 24
        c.save()
        return buf.getvalue()

    return make


@pytest.fixture
def sales_xlsx():
    """Date | Bill No | Product | Qty | Amount, one row per product per day (dates as cells)."""

    def make(days=30, products=(("Paracetamol 500mg", 15.0), ("ORS sachets", 22.0)), bills=True):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Sales export"])
        ws.append(
            ["Date", "Bill No", "Product", "Qty", "Amount"]
            if bills
            else ["Date", "Product", "Qty", "Amount"]
        )
        start = date.today() - timedelta(days=days)
        for i in range(days):
            day = datetime.combine(start + timedelta(days=i), datetime.min.time())
            for j, (name, price) in enumerate(products):
                qty = 2 + (i + j) % 5
                row = [day, f"B{i:03d}{j}", name, qty, qty * price]
                ws.append(row if bills else row[:1] + row[2:])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    return make


@pytest.fixture
def photo():
    def make(i=0):
        buf = io.BytesIO()
        Image.new("RGB", (40, 30), (i * 7 % 256, 80, 120)).save(buf, "JPEG")
        return buf.getvalue()

    return make


@pytest.fixture
def send_file(chat, inbound):
    """Sends bytes as a web document/photo through the agent; returns the handler's messages."""

    def send(data: bytes, filename: str, *, kind="document", **kw):
        stored = storage.save_upload(data, filename)
        return chat(inbound(kind, file=stored, **kw))

    return send


@pytest.fixture
def bot_texts(events_of):
    def get() -> list[str]:
        return [p["text"] for p in events_of("chat.message") if p["direction"] == "out"]

    return get


@pytest.fixture
def last_buttons(events_of):
    def get() -> list[str]:
        out = [p for p in events_of("chat.message") if p["direction"] == "out"]
        return [b.get("action") for row in out[-1]["buttons"] for b in row]

    return get
