"""Loads sales and signals, runs the engine per product, writes forecasts + product cache."""

import logging
import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app import jobs
from app.config import settings
from app.db import utcnow
from app.events import emit
from app.features.forecasting import engine, reorder
from app.models import Forecast, Product, ProductBatch, Sale, Shop, Signal, iso

log = logging.getLogger(__name__)

HISTORY_WINDOW = 365
SIGNAL_DAYS = 7  # effect window when a signal has no `ends`
MULT_MIN, MULT_MAX = 0.25, 2.0


@dataclass
class Inputs:
    today: date
    products: list[Product]  # every product of the shop (category profiles need peers)
    series: dict[int, tuple[date, np.ndarray]]  # product_id → (first day, daily qty to yesterday)
    signals: list[Signal]


@dataclass
class Result:
    fit: engine.Fit
    history_days: int
    days: list[date]
    likely: list[float]
    low: list[float]
    high: list[float]
    multipliers: list[float]
    reasons: list[list[dict]]


def local_today(shop: Shop | None) -> date:
    """The shop's calendar date; the server clock may be UTC."""
    tz = (shop.timezone if shop else None) or settings.TIMEZONE
    return datetime.now(ZoneInfo(tz)).date()


def load_inputs(db: Session, shop_id: int, today: date | None = None) -> Inputs:
    today = today or local_today(db.get(Shop, shop_id))
    products = list(db.scalars(select(Product).where(Product.shop_id == shop_id)))
    rows = db.execute(
        select(Sale.product_id, Sale.day, func.sum(Sale.qty))
        .where(
            Sale.shop_id == shop_id,
            Sale.day >= today - timedelta(days=HISTORY_WINDOW),
            Sale.day < today,
        )
        .group_by(Sale.product_id, Sale.day)
    ).all()
    by_product: dict[int, dict[date, float]] = {}
    for product_id, day, qty in rows:
        by_product.setdefault(product_id, {})[day] = max(0.0, float(qty or 0))
    series = {}
    for product_id, days in by_product.items():
        start = min(days)
        n = (today - start).days
        values = np.zeros(n)
        for day, qty in days.items():
            values[(day - start).days] = qty
        series[product_id] = (start, values)
    # The signals job re-saves still-active signals every day: only the latest day counts.
    latest = db.scalar(select(func.max(Signal.day)).where(Signal.shop_id == shop_id))
    signals = list(
        db.scalars(select(Signal).where(Signal.shop_id == shop_id, Signal.day == latest))
    )
    return Inputs(today, products, series, signals)


def signal_effects(signals: list[Signal], category: str, days: list[date]):
    """Per day: (combined multiplier capped at MULT_MAX, reasons) from active signals."""
    out = []
    for day in days:
        mult, reasons = 1.0, []
        for s in signals:
            start = s.starts or s.day
            end = s.ends or start + timedelta(days=SIGNAL_DAYS - 1)
            if not (start <= day <= end) or category not in (s.categories or []):
                continue
            try:
                m = min(MULT_MAX, max(MULT_MIN, float(s.multiplier)))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(m):
                continue
            mult *= m
            reasons.append({"signal_id": s.id, "text": s.title, "multiplier": round(m, 3)})
        out.append((min(MULT_MAX, max(MULT_MIN, mult)), reasons))
    return out


def _profiles(inputs: Inputs, trim: int = 0) -> dict[str, list[float]]:
    """Weekday profile per category from products with enough history; '*' = whole shop.
    `trim` drops each series' last days (priors must not see the scored window)."""
    pooled: dict[str, list] = {}
    for p in inputs.products:
        start, series = inputs.series.get(p.id, (None, np.zeros(0)))
        if len(series) - trim >= engine.MIN_HISTORY:
            entry = (start, series[: len(series) - trim])
            pooled.setdefault(p.category, []).append(entry)
            pooled.setdefault("*", []).append(entry)
    return {category: engine.weekday_profile(entries) for category, entries in pooled.items()}


def forecast_product(
    product: Product, inputs: Inputs, profiles: dict | None = None, priors: dict | None = None
) -> Result:
    start, series = inputs.series.get(product.id, (inputs.today, np.zeros(0)))
    if len(series) >= engine.MIN_HISTORY:
        priors = priors if priors is not None else _profiles(inputs, trim=engine.HOLDOUT)
        by_weekday = priors.get(product.category) or priors.get("*")
        # engine profiles are positional: index i % 7 from the series start
        prior = [by_weekday[(start.weekday() + j) % 7] for j in range(7)] if by_weekday else None
        fit = engine.fit_series(series, prior)
    else:
        profiles = profiles if profiles is not None else _profiles(inputs)
        profile = profiles.get(product.category) or profiles.get("*") or [1.0] * 7
        fit = engine.profile_fit(series, profile, inputs.today)
    days = [inputs.today + timedelta(days=i) for i in range(engine.HORIZON)]
    effects = signal_effects(inputs.signals, product.category, days)
    mults = [m for m, _ in effects]
    return Result(
        fit=fit,
        history_days=len(series),
        days=days,
        likely=[round(float(v) * m, 2) for v, m in zip(fit.likely, mults, strict=True)],
        low=[round(float(v) * m, 2) for v, m in zip(fit.low, mults, strict=True)],
        high=[round(float(v) * m, 2) for v, m in zip(fit.high, mults, strict=True)],
        multipliers=[round(m, 3) for m in mults],
        reasons=[r for _, r in effects],
    )


def compute(
    db: Session, shop_id: int, product_ids: list[int] | None = None, today: date | None = None
):
    """Read everything, release the lock, then do the maths: (inputs, {product_id: Result})."""
    inputs = load_inputs(db, shop_id, today)
    db.commit()
    wanted = set(product_ids) if product_ids is not None else None
    targets = [p for p in inputs.products if wanted is None or p.id in wanted]
    profiles = _profiles(inputs)
    priors = _profiles(inputs, trim=engine.HOLDOUT)
    return inputs, {p.id: forecast_product(p, inputs, profiles, priors) for p in targets}


def _unique_reasons(reasons: list[list[dict]]) -> list[dict]:
    seen = {}
    for day in reasons:
        for r in day:
            seen.setdefault(r["signal_id"], r)
    return list(seen.values())


def _r(value: float | None, nd: int = 2) -> float | None:
    return None if value is None else round(float(value), nd)


def save(db: Session, shop_id: int, today: date, results: dict[int, Result]) -> list[int]:
    """Short write phase: fresh stock and batches, reorder plan, forecast rows, cache, events."""
    products = {
        p.id: p
        for p in db.scalars(
            select(Product)
            .where(Product.shop_id == shop_id, Product.id.in_(list(results)))
            .execution_options(populate_existing=True)
        )
    }
    ids = sorted(products)
    batches: dict[int, list] = {}
    for b in db.scalars(
        select(ProductBatch).where(ProductBatch.product_id.in_(ids), ProductBatch.qty > 0)
    ):
        batches.setdefault(b.product_id, []).append((b.qty, b.expiry))
    sold_today = dict(
        db.execute(
            select(Sale.product_id, func.sum(Sale.qty))
            .where(Sale.product_id.in_(ids), Sale.day == today)
            .group_by(Sale.product_id)
        ).all()
    )
    db.execute(delete(Forecast).where(Forecast.product_id.in_(ids)))
    rows = []
    now = iso(utcnow())
    for pid in ids:
        product, res = products[pid], results[pid]
        fit = res.fit
        plan = reorder.plan(
            stock=product.stock_qty or 0,
            batches=batches.get(pid, []),
            likely=res.likely,
            today=today,
            lead_time=product.lead_time_days,
            review_period=product.review_period_days,
            service_level=product.service_level,
            sigma=fit.sigma,
            moq=product.min_order_qty,
            sold_today=float(sold_today.get(pid) or 0),
        )
        for i, day in enumerate(res.days):
            rows.append(
                {
                    "shop_id": shop_id,
                    "product_id": pid,
                    "day": day,
                    "likely": res.likely[i],
                    "low": res.low[i],
                    "high": res.high[i],
                    "multiplier": res.multipliers[i],
                    "reasons": res.reasons[i],
                    "model": fit.model,
                    "wape": _r(fit.wape, 4),
                }
            )
        product.days_to_stockout = plan.days_to_stockout
        product.reorder_point = plan.reorder_point
        product.order_qty = plan.order_qty
        product.safety_stock = plan.safety_stock
        product.forecast_model = fit.model
        product.forecast_wape = _r(fit.wape, 4)
        first_backtest_day = today - timedelta(days=len(fit.backtest))
        product.meta["forecast"] = {
            "computed_at": now,
            "model": fit.model,
            "wape": _r(fit.wape, 4),
            "baseline_wape": _r(fit.baseline_wape, 4),
            "abs_err": _r(fit.abs_err),
            "actual_sum": _r(fit.actual_sum),
            "baseline_abs_err": _r(fit.baseline_abs_err),
            "history_days": res.history_days,
            "sigma": _r(fit.sigma, 3),
            "backtest": [
                {
                    "day": (first_backtest_day + timedelta(days=i)).isoformat(),
                    "actual": _r(a),
                    "forecast": _r(f),
                }
                for i, (a, f) in enumerate(fit.backtest)
            ],
            "next7": {k: _r(sum(getattr(res, k)[:7])) for k in ("likely", "low", "high")},
            "reasons": _unique_reasons(res.reasons[:7]),
            "usable_qty": plan.usable_qty,
            "expiring_qty": plan.expiring_qty,
            "order_up_to": plan.order_up_to,
            "status": plan.status,
        }
    if rows:
        db.execute(insert(Forecast), rows)
    shop_wape = accuracy(db.scalars(select(Product).where(Product.shop_id == shop_id)))["wape"]
    emit(db, shop_id, "forecast.updated", {"product_ids": ids, "shop_wape": shop_wape})
    jobs.enqueue(db, shop_id, "alerts.check", payload={"product_ids": ids})
    return ids


def refresh(
    db: Session, shop_id: int, product_ids: list[int] | None = None, today: date | None = None
) -> list[int]:
    """product_ids None = every product of the shop. The caller commits."""
    inputs, results = compute(db, shop_id, product_ids, today)
    if not results:
        return []
    ids = save(db, shop_id, inputs.today, results)
    log.info("forecast refreshed for shop %s: %d products", shop_id, len(ids))
    return ids


def accuracy(products) -> dict:
    """Volume-weighted shop WAPE over each product's last backtest, plus the MA baseline."""
    abs_err = base_err = actual = 0.0
    mix: dict[str, int] = {}
    last = None
    for p in products:
        fc = (p.meta or {}).get("forecast")
        if not fc:
            continue
        mix[fc["model"]] = mix.get(fc["model"], 0) + 1
        last = max(last or fc["computed_at"], fc["computed_at"])
        if fc.get("wape") is not None:
            abs_err += fc["abs_err"]
            base_err += fc["baseline_abs_err"]
            actual += fc["actual_sum"]
    wape = abs_err / actual if actual else None
    baseline = base_err / actual if actual else None
    return {
        "wape": _r(wape, 4),
        "baseline_wape": _r(baseline, 4),
        "accuracy_pct": pct(wape),
        "baseline_accuracy_pct": pct(baseline),
        "model_mix": mix,
        "last_forecast_at": last,
    }


def pct(wape: float | None) -> float | None:
    return None if wape is None else round(max(0.0, 100 * (1 - wape)), 1)
