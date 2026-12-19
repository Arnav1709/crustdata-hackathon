"""Live voice/text latency + accuracy bench through the HTTP API: real Groq, temp DB, own uvicorn,
macOS `say -v Lekha` notes. Each voice note costs 2 Groq requests (100/day per model).
Run: cd backend && uv run python -m scripts.latency_bench [--runs 1 --voice 3 --pause 4]"""

import argparse
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from functools import partial
from pathlib import Path

import httpx

from app import db as database
from app import stock
from app.config import settings
from app.features import load_features
from app.matching import save_alias
from app.models import Sale, Shop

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


def run_one(api: httpx.Client, send, expected, voice: bool) -> dict:
    # the inbound voice message is logged after STT, so bound stock changes by the last event id
    marker = max((e["id"] for e in api.get("/events", params={"limit": 1}).json()), default=0)
    started = time.perf_counter()
    resp = send()
    wall = (time.perf_counter() - started) * 1000
    resp.raise_for_status()
    messages = resp.json()["messages"]
    replies = [m["payload"] for m in messages if m["payload"]["direction"] == "out"]
    last_id = max(m["id"] for m in messages)
    moved = api.get("/events", params={"types": "stock.changed", "limit": 50}).json()
    got: dict[str, float] = {}
    for e in moved:
        if marker < e["id"] < last_id:
            name = e["payload"]["name"]
            got[name] = round(got.get(name, 0) + e["payload"]["delta"], 2)
    api.post("/chat/messages", json={"text": "/cancel"})  # drop any pending question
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
        "stt_failed": voice and not heard,
        "latency": first.get("latency_ms", round(wall)),
        "wall": round(wall),
        "timings": first.get("timings") or {},
        "transcript": heard,
        "reply": text,
    }


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def serve(tmp: str, port: int) -> subprocess.Popen:
    env = {**os.environ, "DATA_DIR": tmp, "DATABASE_URL": "", "DEMO_MODE": "false"}
    env["TELEGRAM_BOT_TOKEN"] = ""  # never a second Telegram poller
    cmd = [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level"]
    proc = subprocess.Popen(cmd + ["warning"], env=env, cwd=Path(__file__).resolve().parents[1])
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=1).is_success:
                return proc
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    proc.kill()
    sys.exit("uvicorn did not start")


def pct(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)] if ordered else 0


def report(label: str, rows: list[dict]) -> None:
    failed = sum(r["stt_failed"] for r in rows)
    rows = [r for r in rows if not r["stt_failed"]]  # Groq 429s say nothing about accuracy
    lat = [r["latency"] for r in rows]
    ok = sum(r["ok"] for r in rows)
    safe = sum(r["safe"] for r in rows)
    wall = [r["wall"] for r in rows]
    print(
        f"\n{label}: n={len(rows)} (+{failed} STT failures excluded) exact {ok}/{len(rows)}, "
        f"asked-not-written {safe}, wrong {len(rows) - ok - safe}  "
        f"p50 {pct(lat, 0.5):.0f} ms  p95 {pct(lat, 0.95):.0f} ms  max {max(lat, default=0):.0f} ms"
        f"  (HTTP round trip p50 {pct(wall, 0.5):.0f} ms  p95 {pct(wall, 0.95):.0f} ms)"
    )
    for stage in ("stt", "llm", "db"):
        vals = [r["timings"][stage] for r in rows if stage in r["timings"]]
        if vals:
            print(f"  {stage:>4}: p50 {pct(vals, 0.5):.0f} ms  p95 {pct(vals, 0.95):.0f} ms")


def bench(api: httpx.Client, notes: list[Path], voice_cases: list, args) -> tuple[list, list]:
    voice_rows, text_rows = [], []
    for run in range(args.runs):
        for path, (spoken, expected) in zip(notes, voice_cases, strict=True):
            files = {"file": (path.name, path.read_bytes(), "audio/ogg")}
            send = partial(api.post, "/chat/upload", files=files, data={"as_voice": "true"})
            row = run_one(api, send, expected, voice=True)
            voice_rows.append(row)
            time.sleep(args.pause)  # Groq free tier: ~20 STT requests per minute
            if run == 0 or not row["ok"]:
                mark = "ok " if row["ok"] else "ASK" if row["safe"] else "BAD"
                print(f"[voice {mark}] {row['latency']:>5} ms {row['timings']}")
                print(f"    said:  {spoken}\n    heard: {row['transcript']}")
                print("    reply: " + row["reply"].replace("\n", " / "))
        for message, expected in TEXT:
            send = partial(api.post, "/chat/messages", json={"text": message})
            row = run_one(api, send, expected, voice=False)
            text_rows.append(row)
            if "llm" in row["timings"]:
                time.sleep(args.pause)
            if run == 0 or not row["ok"]:
                mark = "ok " if row["ok"] else "ASK" if row["safe"] else "BAD"
                print(f"[text  {mark}] {row['latency']:>5} ms {row['timings']} {message}")
                print("    reply: " + row["reply"].replace("\n", " / "))
    return voice_rows, text_rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--voice", type=int, default=len(VOICE), help="voice cases per run")
    parser.add_argument("--pause", type=float, default=4.0, help="seconds between Groq calls")
    args = parser.parse_args()
    if not settings.GROQ_API_KEY:
        sys.exit("GROQ_API_KEY is not set in .env")
    if args.voice and not (shutil.which("say") and shutil.which("ffmpeg")):
        sys.exit("voice notes need macOS `say` and ffmpeg (or pass --voice 0)")

    with tempfile.TemporaryDirectory() as tmp:
        settings.DATA_DIR, settings.DATABASE_URL, settings.DEMO_MODE = Path(tmp), "", False
        database.dispose_engine()
        database.init_db()
        load_features()
        shop_id = seed()
        database.dispose_engine()
        voice_cases = VOICE[: args.voice]
        notes = [make_voice(t, Path(tmp) / f"note{i}.ogg") for i, (t, _) in enumerate(voice_cases)]
        port = free_port()
        server = serve(tmp, port)
        headers = {"X-Shop-Id": str(shop_id)}
        try:
            base = f"http://127.0.0.1:{port}/api"
            with httpx.Client(base_url=base, headers=headers, timeout=30) as api:
                voice_rows, text_rows = bench(api, notes, voice_cases, args)
        finally:
            server.terminate()
            server.wait(10)
        if voice_rows:
            report("voice", voice_rows)
        report("text", text_rows)


if __name__ == "__main__":
    main()
