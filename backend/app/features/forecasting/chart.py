"""Forecast graph PNG for chat and the dashboard: top products' stock vs next-14-day demand."""

from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from io import BytesIO
from pathlib import Path

import reportlab
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.forecasting import service
from app.models import Forecast, Product, Shop

DAYS = 14
TOP = 5
SCALE = 2  # drawn at 2x and downsampled, since Pillow shapes are not antialiased
WIDTH, PAD, CARD_H, GAP = 1080, 48, 236, 30

# Bazaar Pop light palette (frontend/src/styles/index.css).
PAPER = (255, 248, 236)
SURFACE = (255, 255, 255)
INK = (26, 20, 16)
MUTED = (107, 94, 82)
MARIGOLD = (255, 182, 39)
JADE, JADE_STRONG, JADE_SOFT = (14, 159, 110), (10, 118, 82), (209, 243, 228)
CHILI, CHILI_STRONG, CHILI_SOFT = (228, 87, 46), (180, 56, 20), (253, 222, 210)

# shortcut: Vera (bundled with reportlab) has no Devanagari and Pillow here lacks raqm, so the
# chart is English-only; bundle Noto Sans Devanagari + raqm to localise it.
FONT_DIR = Path(reportlab.__file__).parent / "fonts"


@dataclass
class Line:
    product_id: int
    name: str
    unit: str
    stock: float
    daily: list[float]  # likely demand per day, today first
    runout: int | None  # day index (0 = today) the stock is used up; None = lasts the horizon

    @property
    def demand(self) -> float:
        return sum(self.daily)


def runout_day(stock: float, daily: list[float]) -> int | None:
    if stock <= 0:
        return 0
    left = stock
    for i, qty in enumerate(daily):
        left -= qty
        if left <= 1e-9:
            return i
    return None


def lines(db: Session, shop: Shop, days: int = DAYS) -> list[Line]:
    """Every product with a forecast, highest demand over the next `days` first."""
    today = service.local_today(shop)
    rows = db.execute(
        select(Forecast.product_id, Forecast.day, Forecast.likely).where(
            Forecast.shop_id == shop.id,
            Forecast.day >= today,
            Forecast.day < today + timedelta(days=days),
        )
    ).all()
    daily: dict[int, list[float]] = {}
    for pid, day, likely in rows:
        daily.setdefault(pid, [0.0] * days)[(day - today).days] = max(likely or 0.0, 0.0)
    products = db.scalars(select(Product).where(Product.id.in_(daily))) if daily else []
    out = [
        Line(
            p.id,
            p.name,
            p.unit or "",
            max(p.stock_qty or 0.0, 0.0),
            daily[p.id],
            runout_day(max(p.stock_qty or 0.0, 0.0), daily[p.id]),
        )
        for p in products
    ]
    return sorted(out, key=lambda line: (-line.demand, line.name))


@cache
def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / ("VeraBd.ttf" if bold else "Vera.ttf")), size * SCALE)


def _qty(value: float) -> str:
    return f"{value:,.0f}" if value >= 10 or value == round(value) else f"{value:.1f}"


def _fit(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> str:
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text.rstrip() + "…"


class _Canvas:
    """Coordinates in 1x pixels; everything is drawn at SCALE."""

    def __init__(self, height: int):
        self.image = Image.new("RGB", (WIDTH * SCALE, height * SCALE), PAPER)
        self.draw = ImageDraw.Draw(self.image)

    def box(self, x0, y0, x1, y1, *, fill, outline=INK, width=3, radius=14, shadow=0):
        s = SCALE
        if shadow:
            self.draw.rounded_rectangle(
                ((x0 + shadow) * s, (y0 + shadow) * s, (x1 + shadow) * s, (y1 + shadow) * s),
                radius=radius * s,
                fill=INK,
            )
        self.draw.rounded_rectangle(
            (x0 * s, y0 * s, x1 * s, y1 * s),
            radius=radius * s,
            fill=fill,
            outline=outline,
            width=width * s,
        )

    def text(self, xy, text, *, size, bold=False, fill=INK, anchor="la", max_width=None):
        font = _font(size, bold)
        if max_width:
            text = _fit(self.draw, text, font, max_width * SCALE)
        self.draw.text((xy[0] * SCALE, xy[1] * SCALE), text, font=font, fill=fill, anchor=anchor)
        return self.draw.textlength(text, font=font) / SCALE

    def line(self, points, *, fill, width):
        pts = [(x * SCALE, y * SCALE) for x, y in points]
        self.draw.line(pts, fill=fill, width=width * SCALE, joint="curve")

    def polygon(self, points, *, fill):
        self.draw.polygon([(x * SCALE, y * SCALE) for x, y in points], fill=fill)

    def dot(self, x, y, r, *, fill, outline=INK, width=3):
        s = SCALE
        box = ((x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s)
        self.draw.ellipse(box, fill=fill, outline=outline, width=width * s)

    def png(self) -> bytes:
        size = (self.image.width // SCALE, self.image.height // SCALE)
        buf = BytesIO()
        small = self.image.resize(size, Image.Resampling.LANCZOS)
        palette = small.quantize(128, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
        palette.save(buf, format="PNG")  # a quarter of the RGB size
        return buf.getvalue()


def _when(runout: int) -> str:
    return {0: "Out today", 1: "Out tomorrow"}.get(runout, f"Out in {runout} days")


def _card(c: _Canvas, y: int, line: Line, days: int) -> None:
    x0, x1 = PAD, WIDTH - PAD
    c.box(x0, y, x1, y + CARD_H, fill=SURFACE, shadow=6)
    inner0, inner1 = x0 + 28, x1 - 28

    out = line.runout is not None
    pill = _when(line.runout) if out else f"Lasts {days}+ days"
    pill_w = c.draw.textlength(pill, font=_font(24, True)) / SCALE + 32
    c.box(inner1 - pill_w, y + 24, inner1, y + 70, fill=CHILI_SOFT if out else JADE_SOFT, width=2,
          radius=23)  # fmt: skip
    c.text((inner1 - pill_w / 2, y + 47), pill, size=24, bold=True, anchor="mm",
           fill=CHILI_STRONG if out else JADE_STRONG)  # fmt: skip
    c.text((inner0, y + 26), line.name, size=38, bold=True, max_width=inner1 - inner0 - pill_w - 20)
    unit = f" {line.unit}" if line.unit else ""
    per_day = line.demand / days
    c.text((inner0, y + 80), f"{_qty(line.stock)}{unit} in stock · sells ~{_qty(per_day)}/day",
           size=26, fill=MUTED, max_width=inner1 - inner0)  # fmt: skip

    top, base = y + 128, y + CARD_H - 50
    xs = [inner0 + (inner1 - inner0) * i / days for i in range(days + 1)]
    peak = max(line.stock, 1.0)
    left, levels = line.stock, [line.stock]
    for qty in line.daily:
        left -= qty
        levels.append(left)

    def py(level: float) -> float:
        return base - (base - top) * max(level, 0.0) / peak

    c.line([(inner0, base), (inner1, base)], fill=MUTED, width=2)
    cross = None
    pts = [(xs[0], py(levels[0]))]
    for i in range(days):
        if levels[i + 1] > 0:
            pts.append((xs[i + 1], py(levels[i + 1])))
            continue
        frac = levels[i] / (levels[i] - levels[i + 1]) if levels[i] > 0 else 0.0
        cross = (xs[i] + (xs[i + 1] - xs[i]) * frac, base)
        pts.append(cross)
        break
    c.polygon([*pts, (pts[-1][0], base), (inner0, base)], fill=JADE_SOFT)
    if len(pts) > 1:
        c.line(pts, fill=JADE, width=5)
    if cross is not None:
        c.line([cross, (inner1, base)], fill=CHILI, width=5)
        c.dot(cross[0], cross[1], 11, fill=CHILI)
    else:
        c.dot(pts[-1][0], pts[-1][1], 9, fill=JADE)
    for i, label in ((0, "Today"), (days // 2, f"+{days // 2}d"), (days, f"+{days}d")):
        anchor = "la" if i == 0 else "ra" if i == days else "ma"
        c.text((xs[i], base + 12), label, size=22, fill=MUTED, anchor=anchor)


def render(shop: Shop, rows: list[Line], *, today: date, days: int = DAYS, top: int = TOP) -> bytes:
    shown = rows[:top]
    header = 250
    height = header + max(len(shown), 1) * (CARD_H + GAP) + 70
    c = _Canvas(height)

    c.box(PAD, PAD, PAD + 44, PAD + 44, fill=MARIGOLD, radius=10)
    c.text((PAD + 22, PAD + 23), "S", size=28, bold=True, anchor="mm")
    c.text((PAD + 60, PAD + 6), "StockSense", size=30, bold=True)
    title = f"Next {days} days"
    title_w = c.draw.textlength(title, font=_font(60, True)) / SCALE
    c.box(PAD - 6, PAD + 108, PAD + title_w + 8, PAD + 138, fill=MARIGOLD, outline=MARIGOLD,
          width=1, radius=8)  # fmt: skip
    c.text((PAD, PAD + 70), title, size=60, bold=True)
    end = today + timedelta(days=days - 1)
    sub = f"{shop.name or 'Your shop'} · {today:%d %b} – {end:%d %b}"
    c.text((PAD, PAD + 154), sub, size=28, fill=MUTED, max_width=WIDTH - 2 * PAD)

    y = header
    if not shown:
        c.box(PAD, y, WIDTH - PAD, y + CARD_H, fill=SURFACE, shadow=6)
        c.text((WIDTH / 2, y + CARD_H / 2), "No forecast yet: send your sales first.", size=30,
               bold=True, anchor="mm", fill=MUTED)  # fmt: skip
    for line in shown:
        _card(c, y, line, days)
        y += CARD_H + GAP

    c.dot(PAD + 10, y + 22, 8, fill=JADE_SOFT, outline=JADE, width=3)
    legend = "Stock left if nothing new arrives"
    x = PAD + 28 + c.text((PAD + 28, y + 9), legend, size=22, fill=MUTED)
    c.dot(x + 32, y + 22, 8, fill=CHILI)
    c.text((x + 50, y + 9), "Runs out", size=22, fill=MUTED)
    return c.png()


def chart_png(db: Session, shop: Shop) -> bytes:
    return render(shop, lines(db, shop), today=service.local_today(shop))
