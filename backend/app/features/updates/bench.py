"""Live latency + accuracy bench for voice notes and text updates (real Groq, temp database).

    cd backend && uv run python -m app.features.updates.bench [--runs 3]

Voice notes are generated with macOS `say -v Lekha` + ffmpeg (libopus 24k), like Telegram's.
"""

import argparse
import math
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import func, select

from app import db as database
from app import stock, storage
from app.agent import core
from app.agent.types import Inbound
from app.config import settings
from app.features import load_features
from app.matching import save_alias
from app.models import Product, Sale, Shop, StockMovement

CATALOG = [  # name, unit, stock, usual daily sale, aliases
    ("Paracetamol 500mg", "strip", 300, 10, ["PCM", "पीसीएम"]),
    ("ORS sachets", "sachet", 300, 8, ["ओआरएस"]),
    ("Cetirizine 10mg", "strip", 200, 5, ["cetrizine"]),
    ("Dolo 650", "strip", 200, 6, []),
    ("Azithromycin 500mg", "strip", 60, 2, []),
    ("Vitamin C 500mg", "strip", 120, 4, []),
    ("Pantoprazole 40mg", "strip", 120, 5, ["Pan 40"]),
    ("Digene", "bottle", 60, 3, []),
    ("Vicks VapoRub", "pcs", 60, 2, []),
    ("Band-Aid", "pack", 100, 6, []),
    ("Odomos", "tube", 60, 3, []),
    ("Volini spray", "pcs", 30, 1, []),
]
VOICE = [
    (
        "आज पीसीएम बारह, ओआरएस आठ, और सेट्रीज़ीन पाँच बिका",
        {"Paracetamol 500mg": -12, "ORS sachets": -8, "Cetirizine 10mg": -5},
    ),
    ("बीस स्ट्रिप ओआरएस आए", {"ORS sachets": 20}),
    ("डोलो के दस पत्ते और विक्स दो बिके", {"Dolo 650": -10, "Vicks VapoRub": -2}),
    ("पचास स्ट्रिप एज़िथ्रोमाइसिन और तीस ओडोमॉस आए", {"Azithromycin 500mg": 50, "Odomos": 30}),
    ("पैन चालीस के तीन पत्ते और डाइजीन चार बिका", {"Pantoprazole 40mg": -3, "Digene": -4}),
    ("विटामिन सी पंद्रह और बैंड एड छह बिके", {"Vitamin C 500mg": -15, "Band-Aid": -6}),
    ("ओआरएस का कितना स्टॉक है", "ORS sachets:"),
    ("क्या खत्म होने वाला है", "सबसे पहले खत्म"),
    ("आज की बिक्री कितनी हुई", "आज की बिक्री"),
]
TEXT = [
    ("PCM 12, ORS 8 bika", {"Paracetamol 500mg": -12, "ORS sachets": -8}),
    ("20 strips ORS aaye", {"ORS sachets": 20}),
    ("dolo 650 ke 5 patte aur pan 40 ke 2 bike", {"Dolo 650": -5, "Pantoprazole 40mg": -2}),
    ("ORS ka kitna stock hai?", "ORS sachets:"),
    ("kya khatam hone wala hai?", "सबसे पहले खत्म"),
    ("aaj do vicks aur teen digene bike", {"Vicks VapoRub": -2, "Digene": -3}),
    ("volini ek aur odomos chaar aaye", {"Volini spray": 1, "Odomos": 4}),
]


def make_voice(text: str, out: Path) -> Path:
    aiff = out.with_suffix(".aiff")
    subprocess.run(["say", "-v", "Lekha", "-o", str(aiff), text], check=True)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(aiff), "-c:a", "libopus", "-b:a", "24k"]
        + [str(out)],
        check=True,
    )
    return out


def seed() -> int:
    with database.write_session() as db:
        shop = Shop(name="Bench Pharmacy", shop_type="pharmacy", city="Nagpur", language="hi")
        shop.onboarding_step = "done"
        db.add(shop)
        db.flush()
        today = date.today()
        for name, unit, qty, daily, aliases in CATALOG:
            product = stock.create_product(db, shop.id, name, unit=unit, stock_qty=qty)
            for alias in aliases:
                save_alias(db, shop.id, alias, product.id)
            db.add_all(
                Sale(
                    shop_id=shop.id,
                    product_id=product.id,
                    day=today - timedelta(days=i),
                    qty=daily,
                    source="demo",
                )
                for i in range(1, 15)
            )
        db.commit()
        return shop.id


def run_one(shop_id: int, inbound: Inbound, expected) -> dict:
    with database.session() as db:
        last = db.scalar(select(func.max(StockMovement.id))) or 0
    started = time.perf_counter()
    messages = core.handle(inbound)
    wall = (time.perf_counter() - started) * 1000
    replies = [m["payload"] for m in messages if m["payload"]["direction"] == "out"]
    with database.write_session() as db:
        moved = db.execute(
            select(Product.name, func.sum(StockMovement.delta))
            .join(Product, Product.id == StockMovement.product_id)
            .where(StockMovement.id > last)
            .group_by(Product.name)
        ).all()
        db.get(Shop, shop_id).chat_state = {}  # drop any pending question between cases
        db.commit()
    got = {name: round(delta, 2) for name, delta in moved}
    text = "\n".join(r["text"] for r in replies)
    ok = got == expected if isinstance(expected, dict) else expected in text and not got
    # "safe": nothing wrong was written and the bot asked about the rest
    safe = not ok and isinstance(expected, dict) and "?" in text
    safe = safe and all(expected.get(name) == delta for name, delta in got.items())
    first = replies[0] if replies else {}
    heard = next((m["payload"].get("transcript") for m in messages), None)
    return {
        "ok": ok,
        "safe": safe,
        "stt_failed": inbound.kind == "voice" and not heard,
        "latency": first.get("latency_ms", round(wall)),
        "timings": first.get("timings") or {},
        "transcript": heard,
        "reply": text,
    }


def pct(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)] if ordered else 0


def report(label: str, rows: list[dict]) -> None:
    failed = sum(r["stt_failed"] for r in rows)
    rows = [r for r in rows if not r["stt_failed"]]  # Groq 429s say nothing about accuracy
    lat = [r["latency"] for r in rows]
    ok = sum(r["ok"] for r in rows)
    safe = sum(r["safe"] for r in rows)
    print(
        f"\n{label}: n={len(rows)} (+{failed} STT failures excluded) exact {ok}/{len(rows)}, "
        f"asked-not-written {safe}, wrong {len(rows) - ok - safe}  "
        f"p50 {pct(lat, 0.5):.0f} ms  p95 {pct(lat, 0.95):.0f} ms  max {max(lat):.0f} ms"
    )
    for stage in ("stt", "llm", "db"):
        vals = [r["timings"][stage] for r in rows if stage in r["timings"]]
        if vals:
            print(f"  {stage:>4}: p50 {pct(vals, 0.5):.0f} ms  p95 {pct(vals, 0.95):.0f} ms")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--pause", type=float, default=4.0, help="seconds between API calls")
    args = parser.parse_args()
    if not settings.GROQ_API_KEY:
        sys.exit("GROQ_API_KEY is not set in .env")
    if not (shutil.which("say") and shutil.which("ffmpeg")):
        sys.exit("needs macOS `say` and ffmpeg")

    with tempfile.TemporaryDirectory() as tmp:
        settings.DATA_DIR, settings.DATABASE_URL, settings.DEMO_MODE = Path(tmp), "", False
        database.dispose_engine()
        database.init_db()
        load_features()
        shop_id = seed()
        notes = [make_voice(text, Path(tmp) / f"note{i}.ogg") for i, (text, _) in enumerate(VOICE)]

        voice_rows, text_rows = [], []
        for run in range(args.runs):
            for path, (spoken, expected) in zip(notes, VOICE, strict=True):
                stored = storage.save_upload(path.read_bytes(), path.name)
                row = run_one(
                    shop_id, Inbound("web", "voice", shop_id=shop_id, file=stored), expected
                )
                voice_rows.append(row)
                time.sleep(args.pause)  # Groq free tier: ~20 STT requests per minute
                if run == 0 or not row["ok"]:
                    mark = "ok " if row["ok"] else "ASK" if row["safe"] else "BAD"
                    print(f"[voice {mark}] {row['latency']:>5} ms {row['timings']}")
                    print(f"    said:  {spoken}\n    heard: {row['transcript']}")
                    print("    reply: " + row["reply"].replace("\n", " / "))
            for message, expected in TEXT:
                inbound = Inbound("web", "text", shop_id=shop_id, text=message)
                row = run_one(shop_id, inbound, expected)
                text_rows.append(row)
                if "llm" in row["timings"]:
                    time.sleep(args.pause)
                if run == 0 or not row["ok"]:
                    mark = "ok " if row["ok"] else "ASK" if row["safe"] else "BAD"
                    print(f"[text  {mark}] {row['latency']:>5} ms {row['timings']} {message}")
                    print("    reply: " + row["reply"].replace("\n", " / "))
        report("voice", voice_rows)
        report("text", text_rows)
        database.dispose_engine()


if __name__ == "__main__":
    main()
