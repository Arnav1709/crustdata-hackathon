"""Pure reorder maths: safety stock, reorder point, order-up-to, expiry-aware days to stockout."""

import math
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import NormalDist

MAX_DAYS = 365.0

Lot = tuple[float, date | None]  # (qty, expiry); None = no expiry known


@dataclass
class Plan:
    safety_stock: float
    reorder_point: float
    order_up_to: float
    order_qty: float
    usable_qty: float
    expiring_qty: float
    days_to_stockout: float
    status: str  # order_now / soon / ok


def stock_lots(stock: float, batches: list[Lot]) -> list[Lot]:
    """FEFO batches covering at most `stock`; the rest is untracked stock with no expiry."""
    lots, left = [], max(0.0, stock)
    for qty, expiry in sorted(batches, key=lambda b: (b[1] is None, b[1] or date.max)):
        take = min(qty, left)
        if take > 0:
            lots.append((take, expiry))
            left -= take
    if left > 0:
        lots.append((left, None))
    return lots


def demand(likely: list[float], days: int) -> float:
    """Forecast demand over `days`; beyond the horizon the last week's mean repeats."""
    extra = max(0, days - len(likely))
    tail = likely[-7:] or [0.0]
    return float(sum(likely[:days]) + extra * sum(tail) / len(tail))


def round_up(qty: float, moq: int) -> float:
    moq = max(1, moq)
    return float(math.ceil(qty / moq - 1e-9) * moq) if qty > 0 else 0.0


def days_to_stockout(
    lots: list[Lot], likely: list[float], today: date, sold_today: float = 0.0
) -> float:
    """Walk the daily forecast, selling FEFO and losing lots after their expiry date."""
    lots = [[q, e] for q, e in lots if q > 0]
    for i, need in enumerate(likely):
        day = today + timedelta(days=i)
        lots = [lot for lot in lots if lot[1] is None or lot[1] >= day]
        on_hand = sum(q for q, _ in lots)
        if on_hand <= 0:
            return float(i)
        if i == 0:
            need = max(0.0, need - sold_today)  # today's sales already left the shelf
        if need >= on_hand:
            return i + on_hand / need
        for lot in lots:
            take = min(lot[0], need)
            lot[0] -= take
            need -= take
    on_hand = sum(q for q, _ in lots)
    rate = sum(likely[-7:]) / 7 if likely else 0.0
    return min(MAX_DAYS, len(likely) + on_hand / rate) if rate > 0 else MAX_DAYS


def plan(
    *,
    stock: float,
    batches: list[Lot],
    likely: list[float],
    today: date,
    lead_time: int,
    review_period: int,
    service_level: float,
    sigma: float,
    moq: int,
    sold_today: float = 0.0,
) -> Plan:
    lead_time, review_period = max(0, lead_time), max(0, review_period)
    z = NormalDist().inv_cdf(min(0.999, max(0.5, service_level)))
    safety = z * max(0.0, sigma) * math.sqrt(lead_time)
    lots = stock_lots(stock, batches)
    horizon_end = today + timedelta(days=lead_time + review_period)
    expiring = sum(q for q, e in lots if e is not None and e <= horizon_end)
    usable = max(0.0, stock - expiring)
    rop = demand(likely, lead_time) + safety
    up_to = demand(likely, lead_time + review_period) + safety
    order = round_up(up_to - usable, moq) if usable <= rop else 0.0
    if order > 0:
        status = "order_now"
    elif 0 < up_to and usable <= up_to:
        status = "soon"
    else:
        status = "ok"
    return Plan(
        safety_stock=round(safety, 2),
        reorder_point=round(rop, 2),
        order_up_to=round(up_to, 2),
        order_qty=order,
        usable_qty=round(usable, 2),
        expiring_qty=round(expiring, 2),
        days_to_stockout=round(days_to_stockout(lots, likely, today, sold_today), 1),
        status=status,
    )
