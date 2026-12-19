"""python -m app.features.forecasting.backtest --shop <id>: holdout WAPE vs the MA baseline.

Read-only: computes the same fits as forecast.refresh without writing anything.
"""

import argparse
import time

from app import db as database
from app.features.forecasting import service


def _fmt(wape: float | None) -> str:
    return "     —" if wape is None else f"{wape * 100:5.1f}%"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shop", type=int, required=True)
    args = parser.parse_args()
    database.init_db()
    started = time.perf_counter()
    with database.session() as db:
        inputs, results = service.compute(db, args.shop)
    ms = (time.perf_counter() - started) * 1000
    names = {p.id: p.name for p in inputs.products}
    print(f"{'product':<32} {'model':<16} {'days':>4} {'WAPE':>7} {'MA':>7}")
    abs_err = base_err = actual = 0.0
    for pid, res in sorted(results.items(), key=lambda kv: names[kv[0]]):
        fit = res.fit
        print(
            f"{names[pid][:32]:<32} {fit.model:<16} {res.history_days:>4} "
            f"{_fmt(fit.wape):>7} {_fmt(fit.baseline_wape):>7}"
        )
        if fit.wape is not None:
            abs_err += fit.abs_err
            base_err += fit.baseline_abs_err
            actual += fit.actual_sum
    shop = abs_err / actual if actual else None
    baseline = base_err / actual if actual else None
    print(
        f"\nshop WAPE {_fmt(shop)} (accuracy {service.pct(shop)}%) vs MA baseline {_fmt(baseline)}"
        f" (accuracy {service.pct(baseline)}%) · {len(results)} products in {ms:.0f} ms"
    )


if __name__ == "__main__":
    main()
