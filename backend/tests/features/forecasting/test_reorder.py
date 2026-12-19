from datetime import date, timedelta

import pytest

from app.features.forecasting import reorder

TODAY = date(2026, 12, 19)


def in_days(n):
    return TODAY + timedelta(days=n)


def make_plan(stock, likely=10.0, batches=(), lead=3, review=7, sigma=0.0, moq=1, sold_today=0):
    return reorder.plan(
        stock=stock,
        batches=list(batches),
        likely=[likely] * 42,
        today=TODAY,
        lead_time=lead,
        review_period=review,
        service_level=0.95,
        sigma=sigma,
        moq=moq,
        sold_today=sold_today,
    )


@pytest.mark.parametrize(
    "kw, expect",
    [
        # plenty of stock
        ({"stock": 150}, {"reorder_point": 30, "order_qty": 0, "status": "ok"}),
        # above ROP but below order-up-to: reorder within the review period
        ({"stock": 80}, {"order_qty": 0, "status": "soon"}),
        # at/below ROP: order up to demand over L+R
        ({"stock": 25}, {"order_qty": 75, "status": "order_now", "usable_qty": 25}),
        ({"stock": 30}, {"order_qty": 70, "status": "order_now"}),
        # MOQ rounds the order up to whole packs
        ({"stock": 25, "moq": 20}, {"order_qty": 80}),
        ({"stock": 20, "moq": 20}, {"order_qty": 80}),
        # safety stock = z·σ·√L = 1.645 · 4 · 2
        ({"stock": 150, "sigma": 4, "lead": 4}, {"safety_stock": 13.16, "reorder_point": 53.16}),
        # nothing sells, nothing on hand: nothing to do
        ({"stock": 0, "likely": 0}, {"order_qty": 0, "status": "ok", "days_to_stockout": 0}),
    ],
)
def test_plan_rules(kw, expect):
    plan = make_plan(**kw)
    for field, value in expect.items():
        assert getattr(plan, field) == pytest.approx(value, abs=0.01), field


def test_stock_that_expires_next_week_triggers_an_order():
    # 50 on hand looks like 25 days of cover, but all of it expires in 6 days.
    plan = make_plan(50, likely=2, batches=[(50, in_days(6))])
    assert plan.expiring_qty == 50 and plan.usable_qty == 0
    assert plan.status == "order_now" and plan.order_qty == 20
    assert plan.days_to_stockout == 7
    fresh = make_plan(50, likely=2, batches=[(50, in_days(200))])
    assert fresh.status == "ok" and fresh.days_to_stockout == 25


def test_batches_beyond_stock_and_untracked_stock():
    lots = reorder.stock_lots(30, [(20, in_days(90)), (25, in_days(5)), (5, None)])
    assert lots == [(25, in_days(5)), (5, in_days(90))]
    assert reorder.stock_lots(40, [(10, in_days(5))]) == [(10, in_days(5)), (30, None)]


@pytest.mark.parametrize(
    "stock, likely, sold_today, expect",
    [
        (25, 10, 0, 2.5),
        (25, 10, 4, 2.9),  # today's 4 sold already: 6 more today
        (0, 10, 0, 0),
        (100, 1, 0, 100),  # past the 42-day horizon: extrapolated
        (5, 0, 0, 365),
    ],
)
def test_days_to_stockout(stock, likely, sold_today, expect):
    lots = reorder.stock_lots(stock, [])
    got = reorder.days_to_stockout(lots, [likely] * 42, TODAY, sold_today)
    assert got == pytest.approx(expect)


def test_round_up_and_demand_past_horizon():
    assert reorder.round_up(0, 10) == 0
    assert reorder.round_up(10, 10) == 10
    assert reorder.round_up(10.5, 0) == 11
    assert reorder.demand([1.0] * 42, 50) == 50
