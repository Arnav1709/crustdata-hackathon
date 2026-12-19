"""Priya Medical Store, Nagpur: the demo catalogue, suppliers, signals and seeded sales."""

import math
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

SEED = 67
HISTORY_DAYS = 90

SHOP = {
    "name": "Priya Medical Store",
    "shop_type": "pharmacy",
    "phone": "+915550000067",  # 55… is not an Indian mobile series, so no real person
    "city": "Nagpur",
    "lat": 21.1458,
    "lng": 79.0882,
    "language": "hi",
    "timezone": "Asia/Kolkata",
}


@dataclass(frozen=True)
class Item:
    name: str
    category: str
    unit: str
    cost: float
    price: float
    per_day: float  # mean daily sales before weekday pattern and trend
    aliases: list[str] = field(default_factory=list)


CATALOG: list[Item] = [
    Item("Paracetamol 500mg", "fever_pain", "strip", 14.0, 20.0, 14,
         ["PCM", "PCM 500", "Para 500", "Calpol 500", "पीसीएम", "पैरासिटामोल", "पेरासिटामोल"]),
    Item("Dolo 650", "fever_pain", "strip", 26.0, 33.0, 9, ["Dolo", "डोलो"]),
    Item("Combiflam", "fever_pain", "strip", 38.0, 47.0, 4, ["कॉम्बिफ्लेम"]),
    Item("Saridon", "fever_pain", "strip", 36.0, 45.0, 3, ["सैरिडॉन"]),
    Item("Volini gel 30g", "fever_pain", "tube", 118.0, 150.0, 2, ["Volini", "वोलिनी"]),
    Item("Vicks VapoRub 50ml", "cold_cough", "bottle", 128.0, 160.0, 3, ["Vicks", "विक्स"]),
    Item("Benadryl cough syrup 100ml", "cold_cough", "bottle", 105.0, 130.0, 3,
         ["Benadryl", "बेनाड्रिल"]),
    Item("Honitus syrup 100ml", "cold_cough", "bottle", 82.0, 104.0, 2, ["Honitus", "हॉनिटस"]),
    Item("Sinarest", "cold_cough", "strip", 46.0, 58.0, 3, ["साइनारेस्ट"]),
    Item("Strepsils", "cold_cough", "strip", 30.0, 40.0, 3, ["स्ट्रेप्सिल्स"]),
    Item("ORS sachets", "ors_hydration", "sachet", 18.0, 22.0, 12,
         ["ORS", "Electral", "O.R.S.", "ओआरएस", "ओवारेस", "इलेक्ट्रल"]),
    Item("Glucon-D 500g", "ors_hydration", "pack", 175.0, 215.0, 1, ["Glucon D", "ग्लूकॉन डी"]),
    Item("ORSL 200ml", "ors_hydration", "bottle", 30.0, 38.0, 4, ["ORSL tetra", "ओआरएसएल"]),
    Item("Amoxicillin 500mg", "antibiotics", "strip", 62.0, 82.0, 2,
         ["Amox", "Mox 500", "अमोक्सिसिलिन"]),
    Item("Azithromycin 500mg", "antibiotics", "strip", 92.0, 119.0, 2,
         ["Azee", "Azithral", "एज़िथ्रोमाइसिन"]),
    Item("Ciprofloxacin 500mg", "antibiotics", "strip", 38.0, 52.0, 1, ["Cipro", "सिप्रो"]),
    Item("Cetirizine 10mg", "antiallergy", "strip", 12.0, 18.0, 8,
         ["Cetrizine", "Cetzine", "Okacet", "सेट्रीज़ीन", "सिट्रीज़िन", "सित्रीजिन"]),
    Item("Allegra 120mg", "antiallergy", "strip", 178.0, 220.0, 1, ["Allegra", "एलेग्रा"]),
    Item("Digene gel 200ml", "digestive", "bottle", 138.0, 170.0, 1, ["Digene", "डाइजीन"]),
    Item("Eno sachet", "digestive", "sachet", 7.0, 9.0, 8, ["ईनो"]),
    Item("Pantoprazole 40mg", "digestive", "strip", 118.0, 155.0, 3, ["Pan 40", "Pantop", "पैन 40"]),
    Item("Metformin 500mg", "diabetes", "strip", 20.0, 30.0, 6, ["Glycomet", "मेटफॉर्मिन"]),
    Item("Glimepiride 1mg", "diabetes", "strip", 58.0, 78.0, 2, ["Amaryl", "ग्लिमेपिराइड"]),
    Item("Accu-Chek Active strips 50", "diabetes", "box", 860.0, 999.0, 0.3,
         ["Accu Chek", "glucometer strips", "शुगर स्ट्रिप"]),
    Item("Amlodipine 5mg", "cardiac_bp", "strip", 18.0, 28.0, 5, ["Amlong", "Amlo 5", "एम्लोडिपिन"]),
    Item("Telmisartan 40mg", "cardiac_bp", "strip", 55.0, 75.0, 3, ["Telma 40", "टेल्मा"]),
    Item("Ecosprin 75", "cardiac_bp", "strip", 4.5, 6.5, 6, ["Ecosprin", "इकोस्प्रिन"]),
    Item("Vitamin C 500mg", "vitamins", "strip", 20.0, 25.0, 5, ["Limcee", "Vit C", "लिम्सी"]),
    Item("Becosules", "vitamins", "strip", 38.0, 48.0, 3, ["Becosule", "बीकोस्यूल्स"]),
    Item("Shelcal 500", "vitamins", "strip", 95.0, 122.0, 2, ["Shelcal", "शेलकैल"]),
    Item("Zincovit", "vitamins", "strip", 84.0, 105.0, 2, ["ज़िंकोविट"]),
    Item("Betadine ointment 20g", "first_aid", "tube", 92.0, 118.0, 1, ["Betadine", "बीटाडीन"]),
    Item("Band-Aid 10s", "first_aid", "pack", 18.0, 25.0, 3, ["Band Aid", "bandaid", "बैंडेड"]),
    Item("Dettol antiseptic 125ml", "first_aid", "bottle", 64.0, 80.0, 2, ["Dettol", "डेटॉल"]),
    Item("Cotton roll 100g", "first_aid", "pack", 38.0, 55.0, 1, ["Cotton", "रुई"]),
    Item("Boroline 20g", "skin_care", "tube", 36.0, 46.0, 2, ["Boroline", "बोरोलीन"]),
    Item("Candid cream 20g", "skin_care", "tube", 108.0, 138.0, 1, ["Candid", "कैंडिड"]),
    Item("Johnson's baby powder 200g", "baby_care", "pack", 138.0, 175.0, 1,
         ["baby powder", "जॉनसन पाउडर"]),
    Item("Odomos cream 50g", "mosquito_repellent", "tube", 74.0, 95.0, 3, ["Odomos", "ओडोमॉस"]),
    Item("Good Knight refill", "mosquito_repellent", "piece", 68.0, 89.0, 4,
         ["Good Knight", "गुड नाइट"]),
]  # fmt: skip

WEEKDAY = [1.15, 1.0, 0.95, 0.95, 1.0, 1.2, 0.8]  # Mon..Sun
# Extra demand reached on the last history day, ramped in over the last 30 days.
TRENDING = {"Dolo 650": 0.6, "Odomos cream 50g": 0.8, "ORS sachets": 0.4}
# Days of cover at preload: Dolo alerts at once; the demo voice note (PCM 12) tips Paracetamol.
STOCK_DAYS = {"Paracetamol 500mg": 3.1, "Dolo 650": 2.5}
# Sold this morning, above today's forecast: the forecaster nets today's sales against day 0,
# so stock lasts about 1 + 3.1 days and the voice note's −12 takes it under lead time + 1.
MORNING_SOLD = {"Paracetamol 500mg": 1.25}  # × today's expected demand
# name → (qty, days to expiry) of a second, near-expiry batch.
NEAR_EXPIRY = {
    "Digene gel 200ml": (3, 9),
    "Benadryl cough syrup 100ml": (6, 12),
    "Amoxicillin 500mg": (5, 20),
    "Vitamin C 500mg": (10, 26),
}

SUPPLIERS = [
    {
        "name": "Shree Ganesh Medical Agencies",
        "city": "Nagpur",
        "address": "Itwari Main Road, Nagpur 440002",
        "distance_km": 3.2,
        "contact_name": "Rakesh Agrawal",
        "contact_title": "Proprietor",
        "phone": "+915550001001",
        "upi_vpa": "shreeganesh@demo",  # no such UPI handle, so no real payee
        "lead_time_days": 1,
        "categories": [
            "fever_pain", "cold_cough", "ors_hydration", "antibiotics", "antiallergy",
            "digestive", "first_aid",
        ],
    },
    {
        "name": "Vidarbha Pharma Distributors",
        "city": "Nagpur",
        "address": "Gandhibagh, Nagpur 440032",
        "distance_km": 5.8,
        "contact_name": "Sunita Deshmukh",
        "contact_title": "Sales Manager",
        "phone": "+915550001002",
        "upi_vpa": "vidarbhapharma@demo",
        "lead_time_days": 2,
        "categories": [
            "diabetes", "cardiac_bp", "vitamins", "skin_care", "baby_care",
            "mosquito_repellent", "personal_care",
        ],
    },
]  # fmt: skip

SIGNALS = [
    {
        "kind": "news",
        "title": "Dengue cases rising in Nagpur",
        "detail": "Nagpur Municipal Corporation reports a jump in dengue cases this week.",
        "categories": ["fever_pain", "mosquito_repellent", "ors_hydration"],
        "multiplier": 1.3,
        "days": 14,
        "source_text": "Demo fixture: local news on dengue cases in Nagpur",
    },
    {
        "kind": "weather",
        "title": "Heavy rain forecast",  # T5's weather title, so a real run updates this row
        "detail": "Over 10 mm of rain forecast on 3 of the next 4 days.",
        "categories": ["ors_hydration", "cold_cough", "mosquito_repellent", "rainwear"],
        "multiplier": 1.2,
        "days": 4,
        "source_text": "Demo fixture: Open-Meteo 7-day forecast",
    },
]

SIGNAL_CAP = 2.0


def by_name() -> dict[str, Item]:
    return {item.name: item for item in CATALOG}


def signal_multiplier(category: str) -> float:
    mult = math.prod(s["multiplier"] for s in SIGNALS if category in s["categories"])
    return min(SIGNAL_CAP, mult)


def sales_history(today: date, days: int = HISTORY_DAYS) -> list[tuple[date, Item, int]]:
    """Seeded daily sales for the `days` days before today (Poisson around a weekday pattern)."""
    rng = np.random.default_rng(SEED)
    rows = []
    for back in range(days, 0, -1):
        day = today - timedelta(days=back)
        ramp = max(0.0, (30 - back) / 30)
        for item in CATALOG:
            mean = item.per_day * WEEKDAY[day.weekday()] * (1 + TRENDING.get(item.name, 0) * ramp)
            qty = int(rng.poisson(mean))
            if qty:
                rows.append((day, item, qty))
    return rows


@dataclass
class Batch:
    batch_no: str
    qty: int
    expiry: date


def daily_demand(today: date, history: list[tuple[date, Item, int]]) -> dict[str, float]:
    """14-day average × today's signal multiplier, per product name."""
    recent = {item.name: 0 for item in CATALOG}
    for day, item, qty in history:
        if (today - day).days <= 14:
            recent[item.name] += qty
    return {
        item.name: recent[item.name] / 14 * signal_multiplier(item.category) for item in CATALOG
    }


def morning_sales(today: date, history: list[tuple[date, Item, int]]) -> dict[str, int]:
    demand = daily_demand(today, history)
    factor = WEEKDAY[today.weekday()]
    return {name: math.ceil(demand[name] * factor * x) for name, x in MORNING_SOLD.items()}


def opening_stock(today: date, history: list[tuple[date, Item, int]]) -> dict[str, list[Batch]]:
    """Batches per product (nearest expiry first); totals give each product its days of cover."""
    rng = np.random.default_rng(SEED + 1)
    demand = daily_demand(today, history)
    stock = {}
    for i, item in enumerate(CATALOG):
        cover = STOCK_DAYS.get(item.name) or float(rng.integers(10, 30))
        total = max(4, math.ceil(demand[item.name] * cover))
        main_expiry = today + timedelta(days=int(rng.integers(150, 700)))
        batches = []
        if item.name in NEAR_EXPIRY:
            qty, days = NEAR_EXPIRY[item.name]
            batches.append(Batch(f"NX{2400 + i}", qty, today + timedelta(days=days)))
            total = max(total, qty + 4)
        batches.append(Batch(f"B{7100 + i * 7}", total - sum(b.qty for b in batches), main_expiry))
        stock[item.name] = batches
    return stock


def bill_no(day: date, serial: int) -> str:
    return f"PMS-{day:%y%m}-{serial:05d}"


def history_bills(history: list[tuple[date, Item, int]]) -> list[tuple[str, date, Item, int]]:
    """Each day's item totals as bills of up to 3 lines, one serial across the period."""
    rows, n = [], 1
    by_day: dict[date, list] = {}
    for day, item, qty in history:
        by_day.setdefault(day, []).append((item, qty))
    for day, lines in by_day.items():
        for i, (item, qty) in enumerate(lines):
            if i and i % 3 == 0:
                n += 1
            rows.append((bill_no(day, n), day, item, qty))
        n += 1
    return rows


def todays_bills(today: date) -> list[dict]:
    """A morning of counter bills (09:05–13:30), continuing the history's bill serial."""
    last = history_bills(sales_history(today))[-1][0]
    first = int(last.rsplit("-", 1)[1]) + 1
    rng = np.random.default_rng(SEED + 2)
    weights = np.array([item.per_day for item in CATALOG])
    weights = weights / weights.sum()
    bills = []
    for n in range(38):
        minutes = 9 * 60 + 5 + n * 7 + int(rng.integers(0, 5))
        count = int(rng.integers(1, 5))
        picks = rng.choice(len(CATALOG), size=count, replace=False, p=weights)
        for idx in sorted(picks):
            item = CATALOG[idx]
            bills.append(
                {
                    "bill_no": bill_no(today, first + n),
                    "time": f"{minutes // 60:02d}:{minutes % 60:02d}",
                    "item": item,
                    "qty": int(rng.integers(1, 3)),
                }
            )
    return bills
