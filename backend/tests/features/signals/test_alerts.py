from datetime import timedelta

from sqlalchemy import select

from app import jobs, stock
from app.db import utcnow
from app.features.signals import alerts
from app.features.signals.signals import local_today
from app.models import Forecast, Job, Product, Signal


def chat_out(events_of):
    return [e for e in events_of("chat.message") if e["direction"] == "out"]


def check(db, shop, product_ids=None, key=None):
    jobs.enqueue(db, shop.id, "alerts.check", key=key, payload={"product_ids": product_ids})
    db.commit()


def dengue(db, shop, day, categories=("fever_pain",)):
    s = Signal(
        shop_id=shop.id,
        day=day,
        kind="news",
        title="Dengue cases rising in Nagpur",
        categories=list(categories),
        multiplier=1.3,
        starts=day,
        ends=day + timedelta(days=7),
    )
    db.add(s)
    db.commit()
    return s


def test_stock_drop_raises_one_alert_per_product_per_day(
    db, shop, make_product, make_sales, run_jobs, events_of
):
    pcm = make_product(stock_qty=200, lead_time_days=3)
    make_sales(pcm, days=30, base=10)
    ors = make_product(name="ORS sachets", category="ors_hydration", stock_qty=500, unit="sachet")
    make_sales(ors, days=30, base=5)
    check(db, shop)
    run_jobs()
    assert events_of("alert.raised") == []

    stock.change_stock(db, pcm, -170, reason="sale", source="text")
    db.commit()
    for _ in range(3):
        check(db, shop, [pcm.id, ors.id])
        run_jobs()
    raised = events_of("alert.raised")
    assert [(a["kind"], a["product_id"]) for a in raised] == [("stockout", pcm.id)]
    assert raised[0]["text"].startswith("⚠️ <b>Paracetamol 500mg</b> ~3 दिन में")
    out = chat_out(events_of)[-1]
    assert out["text"] == raised[0]["text"]
    assert [b["action"] for b in out["buttons"][0]] == [
        f"vendors.find:{pcm.id}",
        f"alerts.snooze:{pcm.id}",
    ]


def test_alert_text_uses_forecast_reasons_and_order_qty(
    db, shop, make_product, run_jobs, events_of
):
    shop.language = "en"
    pcm = make_product(stock_qty=30, days_to_stockout=3.2, order_qty=220)
    day = local_today(shop)
    signal = dengue(db, shop, day)
    db.add(
        Forecast(
            shop_id=shop.id,
            product_id=pcm.id,
            day=day,
            likely=12,
            low=9,
            high=15,
            reasons=[{"signal_id": signal.id, "text": signal.title, "multiplier": 1.3}],
        )
    )
    db.commit()
    check(db, shop, [pcm.id])
    run_jobs()
    assert events_of("alert.raised")[0]["text"] == (
        "⚠️ <b>Paracetamol 500mg</b> runs out in ~3 days.\n"
        "Why: Dengue cases rising in Nagpur.\n"
        "Suggested order: 220 strip."
    )


def test_snooze_suppresses_until_tomorrow(
    db, shop, make_product, chat, inbound, run_jobs, events_of, monkeypatch
):
    pcm = make_product(stock_qty=5, days_to_stockout=1)
    replies = chat(inbound("callback", action=f"alerts.snooze:{pcm.id}"))
    assert "कल याद दिलाऊंगा" in replies[-1]["payload"]["text"]
    db.refresh(pcm)
    assert pcm.alert_snoozed_until > utcnow()

    check(db, shop, [pcm.id])
    run_jobs()
    assert events_of("alert.raised") == []

    tomorrow = local_today(shop) + timedelta(days=1)
    monkeypatch.setattr(alerts, "utcnow", lambda: pcm.alert_snoozed_until + timedelta(hours=3))
    check(db, shop, [pcm.id], key=tomorrow.isoformat())
    run_jobs()
    assert [a["kind"] for a in events_of("alert.raised")] == ["stockout"]


def test_snooze_rejects_foreign_product(chat, inbound, db, shop):
    from app.models import Shop

    other = Shop(name="Other", onboarding_step="done", phone="+919800000002")
    db.add(other)
    db.commit()
    foreign = stock.create_product(db, other.id, "Foreign")
    db.commit()
    reply = chat(inbound("callback", action=f"alerts.snooze:{foreign.id}"))[-1]["payload"]["text"]
    assert reply == "यह आइटम उपलब्ध नहीं है।"
    assert db.get(Product, foreign.id).alert_snoozed_until is None


def test_expiry_alert_once_per_batch(db, shop, make_product, run_jobs, events_of):
    shop.language = "en"
    syrup = make_product(name="Cough syrup", category="cold_cough", stock_qty=12, unit="bottle")
    day = local_today(shop)
    stock.add_batch(db, syrup, 12, expiry=day + timedelta(days=20), batch_no="B12")
    stock.add_batch(db, syrup, 5, expiry=day + timedelta(days=200))
    db.commit()
    check(db, shop)
    check(db, shop)
    run_jobs()
    raised = events_of("alert.raised")
    assert [a["kind"] for a in raised] == ["expiry"]
    assert "(B12): 12 bottle expire on" in raised[0]["text"]
    assert raised[0]["text"].endswith("Suggestion: Return it to the supplier.")


def test_morning_summary_content_and_once_per_date(
    db, shop, make_product, make_sales, run_jobs, events_of
):
    shop.language = "en"
    day = local_today(shop)
    pcm = make_product(stock_qty=20, days_to_stockout=2.0, order_qty=220)
    make_product(name="ORS sachets", category="ors_hydration", stock_qty=40, days_to_stockout=5.4)
    make_product(name="Vitamin C", category="vitamins", stock_qty=90, days_to_stockout=40)
    syrup = make_product(name="Cough syrup", category="cold_cough", stock_qty=12, unit="bottle")
    stock.add_batch(db, syrup, 12, expiry=day + timedelta(days=10))
    dengue(db, shop, day)
    db.add(
        Signal(shop_id=shop.id, day=day, kind="festival", title="Christmas", categories=["snacks"])
    )
    db.commit()

    for key in (day.isoformat(), day.isoformat(), "other-key"):
        jobs.enqueue(db, shop.id, "alerts.morning", key=key)
        db.commit()
        run_jobs()
    raised = events_of("alert.raised")
    assert [a["kind"] for a in raised] == ["morning"]
    expiry = day + timedelta(days=10)
    assert raised[0]["text"] == (
        "☀️ <b>Good morning! Today's stock check</b>\n"
        "🔴 <b>Running low</b>\n"
        "• Paracetamol 500mg: ~2 days left, order 220\n"
        "• ORS sachets: ~5 days left\n"
        f"⏳ <b>Expiring in 30 days:</b> Cough syrup 12 ({expiry.day}/{expiry.month})\n"
        "📈 <b>Today's signals</b>\n"
        "• Dengue cases rising in Nagpur (×1.3)"
    )
    out = chat_out(events_of)[-1]
    assert out["buttons"][0][0]["action"] == f"vendors.find:{pcm.id}"

    jobs.enqueue(db, shop.id, "alerts.morning", key="manual-abc")
    db.commit()
    run_jobs()
    assert len(events_of("alert.raised")) == 2


def test_morning_summary_in_hindi_when_nothing_low(db, shop, make_product):
    make_product(stock_qty=500, days_to_stockout=50)
    reply = alerts.morning_summary(db, shop, local_today(shop))
    assert reply.text == "☀️ <b>सुप्रभात! आज का स्टॉक</b>\n✅ कुछ भी कम नहीं है।"
    assert reply.buttons == []


def test_alerts_check_job_is_scoped_to_shop(db, shop, make_product, run_jobs):
    pcm = make_product(stock_qty=1, days_to_stockout=0.5)
    check(db, shop, [pcm.id])
    run_jobs()
    keys = [j.key for j in db.scalars(select(Job).where(Job.job_type == "alerts.stockout"))]
    assert keys == [f"{pcm.id}:{local_today(shop)}"]


def test_alerts_off_until_first_daily_sales(
    db, shop, make_product, make_sales, run_jobs, events_of
):
    pcm = make_product(stock_qty=20, lead_time_days=3)
    make_sales(pcm, days=30, base=10)
    shop.meta = {"alerts_enabled": False}
    jobs.enqueue(db, shop.id, "alerts.morning", key="manual-1", payload={})
    check(db, shop)
    run_jobs()
    assert events_of("alert.raised") == []
    assert chat_out(events_of) == []

    shop.meta = {"alerts_enabled": True}
    check(db, shop, key="after-upload")
    run_jobs()
    assert [(a["kind"], a.get("product_id")) for a in events_of("alert.raised")] == [
        ("stockout", pcm.id)
    ]
