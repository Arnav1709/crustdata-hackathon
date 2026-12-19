"""Local seed for manual checks and screenshots (T7 owns the real demo data).

DATA_DIR=/tmp/x uv run python tests/features/forecasting/seed_shop.py  → a pharmacy with 90 days of
noisy weekday-pattern sales, near-expiry batches, two signals and a saved supplier, then a refresh.
"""

from datetime import date, timedelta

import numpy as np

from app import db as database
from app import stock
from app.features.forecasting import service
from app.models import Sale, Shop, Signal, Vendor

WEEKLY = [1.15, 1.0, 0.95, 1.0, 1.05, 1.2, 0.65]  # Mon..Sun
# name, category, unit, cost, price, daily base, stock
CATALOG = [
    ("Paracetamol 500mg", "fever_pain", "strip", 10, 15, 14, 30),
    ("Dolo 650", "fever_pain", "strip", 28, 34, 9, 234),
    ("Crocin Advance", "fever_pain", "strip", 18, 24, 6, 156),
    ("Combiflam", "fever_pain", "strip", 32, 42, 4, 26),
    ("ORS sachets", "ors_hydration", "sachet", 18, 22, 11, 28),
    ("Electral powder", "ors_hydration", "sachet", 20, 25, 5, 130),
    ("Cetirizine 10mg", "antiallergy", "strip", 14, 20, 7, 182),
    ("Allegra 120", "antiallergy", "strip", 160, 190, 1.2, 31),
    ("Benadryl syrup", "cold_cough", "bottle", 95, 120, 2.5, 6),
    ("Vicks Vaporub", "cold_cough", "jar", 85, 105, 2, 52),
    ("Honitus syrup", "cold_cough", "bottle", 90, 115, 1.8, 47),
    ("Azithromycin 500", "antibiotics", "strip", 70, 95, 2.2, 8),
    ("Amoxicillin 500", "antibiotics", "strip", 55, 75, 1.6, 42),
    ("Pantoprazole 40", "digestive", "strip", 45, 60, 5, 130),
    ("Digene gel", "digestive", "bottle", 120, 150, 1.1, 29),
    ("Eno sachet", "digestive", "sachet", 8, 10, 6, 156),
    ("Metformin 500", "diabetes", "strip", 22, 30, 6, 156),
    ("Glimepiride 2mg", "diabetes", "strip", 40, 55, 2.5, 65),
    ("Amlodipine 5mg", "cardiac_bp", "strip", 25, 35, 4.5, 117),
    ("Telmisartan 40", "cardiac_bp", "strip", 60, 80, 3, 78),
    ("Becosules", "vitamins", "strip", 38, 50, 3.5, 91),
    ("Limcee 500", "vitamins", "strip", 20, 26, 4, 104),
    ("Dettol antiseptic", "first_aid", "bottle", 95, 120, 1.4, 36),
    ("Band-Aid strips", "first_aid", "pack", 35, 45, 2, 52),
    ("Good Knight refill", "mosquito_repellent", "pcs", 70, 89, 3.2, 12),
    ("Odomos cream", "mosquito_repellent", "tube", 55, 70, 2.1, 20),
    ("Johnson baby powder", "baby_care", "pcs", 120, 150, 0.9, 23),
    ("Moov spray", "fever_pain", "can", 160, 199, 0.8, 7),
]


def seed(today: date | None = None, seed: int = 7) -> int:
    today = today or date.today()
    rng = np.random.default_rng(seed)
    database.init_db()
    with database.write_session() as db:
        shop = Shop(
            name="Priya Medical Store",
            shop_type="pharmacy",
            phone="+919800000099",
            city="Nagpur",
            lat=21.1458,
            lng=79.0882,
            language="en",
            onboarding_step="done",
            is_demo=True,
        )
        db.add(shop)
        db.flush()
        for i, (name, category, unit, cost, price, base, qty) in enumerate(CATALOG):
            p = stock.create_product(
                db,
                shop.id,
                name,
                category=category,
                unit=unit,
                unit_cost=cost,
                sell_price=price,
                stock_qty=qty,
                lead_time_days=2 + i % 3,
                min_order_qty=[1, 5, 10][i % 3],
            )
            history = 8 if name == "Moov spray" else 90
            trend = 1 + rng.uniform(-0.15, 0.25)
            for d in range(history, 0, -1):
                day = today - timedelta(days=d)
                lam = base * WEEKLY[day.weekday()] * (1 + (trend - 1) * (history - d) / history)
                sold = int(rng.poisson(lam))
                if sold:
                    db.add(Sale(shop_id=shop.id, product_id=p.id, day=day, qty=sold, source="demo"))
            if name in ("Benadryl syrup", "Vicks Vaporub", "Electral powder"):
                stock.add_batch(
                    db, p, min(qty, 12), expiry=today + timedelta(days=9), batch_no="B1"
                )
        db.add_all(
            [
                Signal(
                    shop_id=shop.id,
                    day=today,
                    kind="news",
                    title="Dengue cases rising in Nagpur",
                    detail="Municipal health dept reports a jump in dengue cases this week.",
                    categories=["fever_pain", "mosquito_repellent", "ors_hydration"],
                    multiplier=1.3,
                    starts=today,
                    ends=today + timedelta(days=10),
                ),
                Signal(
                    shop_id=shop.id,
                    day=today,
                    kind="weather",
                    title="Heavy rain on 3 days",
                    categories=["ors_hydration", "cold_cough", "mosquito_repellent"],
                    multiplier=1.2,
                    starts=today + timedelta(days=1),
                    ends=today + timedelta(days=6),
                ),
                Vendor(
                    shop_id=shop.id,
                    name="Shree Ganesh Pharma Distributors",
                    city="Nagpur",
                    is_supplier=True,
                    source="saved",
                    categories=["fever_pain", "ors_hydration", "cold_cough", "antibiotics"],
                ),
            ]
        )
        db.commit()
        service.refresh(db, shop.id)
        db.commit()
        return shop.id


if __name__ == "__main__":
    print("seeded shop", seed())
