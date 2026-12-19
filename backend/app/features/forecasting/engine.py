"""Pure maths on zero-filled daily series: candidates, holdout WAPE, model choice, ranges."""

import warnings
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
from statsmodels.tsa.holtwinters import ExponentialSmoothing

HOLDOUT = 14
HORIZON = 42
MIN_HISTORY = 14
HW_MIN_HISTORY = 28
MA_WINDOW = 28
PROFILE_WINDOW = 56
SWITCH_MARGIN = 0.10  # fixed up front: noisy selection windows otherwise beat MA by luck
SHRINK = 4  # pseudo-observations per weekday pulling a thin own profile to the category's
Z80 = 1.2816  # two-sided 80 % band for the no-backtest fallback


@dataclass
class Fit:
    model: str
    likely: np.ndarray  # HORIZON days starting the day after the series ends
    low: np.ndarray
    high: np.ndarray
    sigma: float  # daily forecast error std, for safety stock
    wape: float | None = None
    baseline_wape: float | None = None  # moving average on the same holdout
    abs_err: float = 0.0
    actual_sum: float = 0.0
    baseline_abs_err: float = 0.0
    backtest: list[tuple[float, float]] = field(default_factory=list)  # (actual, forecast)


def wape(actual: np.ndarray, forecast: np.ndarray) -> float | None:
    """Σ|a−f| / Σa; None when nothing was sold in the window."""
    total = float(np.sum(actual))
    if total <= 0:
        return None
    return float(np.sum(np.abs(actual - forecast)) / total)


def moving_average(train: np.ndarray, h: int, prior=None) -> np.ndarray:
    return np.full(h, float(train[-MA_WINDOW:].mean()))


def seasonal_naive(train: np.ndarray, h: int, prior=None) -> np.ndarray:
    last_week = train[-7:]
    return np.array([last_week[i % 7] for i in range(h)], dtype=float)


def holt_winters(train: np.ndarray, h: int, prior=None) -> np.ndarray:
    # Level + additive weekly season; a trend term costs 6x the fit time and drifts over 42 days.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ExponentialSmoothing(
            train, seasonal="add", seasonal_periods=7, initialization_method="estimated"
        ).fit()
        out = np.asarray(fit.forecast(h), dtype=float)
    if not np.all(np.isfinite(out)):
        raise ValueError("non-finite forecast")
    return np.clip(out, 0, None)


def weekday_level(train: np.ndarray, h: int, prior=None) -> np.ndarray:
    """28-day level × the product's weekday shares, shrunk toward `prior` (category shares by
    position mod 7 from the series start) when a weekday has few observations."""
    level = float(train[-MA_WINDOW:].mean())
    recent = train[-PROFILE_WINDOW:]
    offset = len(train) - len(recent)
    sums, counts = np.zeros(7), np.zeros(7)
    for i, value in enumerate(recent):
        sums[(offset + i) % 7] += value
        counts[(offset + i) % 7] += 1
    mean = float(recent.mean())
    own = np.divide(sums, counts * mean, out=np.ones(7), where=(counts > 0) & (mean > 0))
    base = np.asarray(prior if prior is not None else np.ones(7), dtype=float)
    shares = (counts * own + SHRINK * base) / (counts + SHRINK)
    shares = shares / shares.mean()
    return np.array([level * shares[(len(train) + t) % 7] for t in range(h)])


def ensemble(train: np.ndarray, h: int, prior=None) -> np.ndarray:
    """Mean of the 28-day average, weekday level and (when eligible) Holt-Winters."""
    parts = [moving_average(train, h), weekday_level(train, h, prior)]
    if len(train) >= HW_MIN_HISTORY:
        try:
            parts.append(holt_winters(train, h))
        except Exception:  # blend without it
            pass
    return np.mean(parts, axis=0)


CANDIDATES = {
    "moving_avg": moving_average,
    "seasonal_naive": seasonal_naive,
    "weekday_level": weekday_level,
    "ensemble": ensemble,
    "holt_winters": holt_winters,
}


def candidates_for(n: int) -> list[str]:
    """Models that can be fitted on a training window of n days."""
    names = ["moving_avg", "seasonal_naive", "weekday_level", "ensemble"]
    if n >= HW_MIN_HISTORY:
        names.append("holt_winters")
    return names


def _split(series: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    cut = max(7, len(series) - HOLDOUT)  # short series: keep one full week to learn from
    return series[:cut], series[cut:]


def choose_model(train: np.ndarray, prior=None) -> str:
    """MA unless another model's WAPE on the last HOLDOUT days of `train` is at least
    SWITCH_MARGIN lower (relative); MA if that window is short or empty."""
    if len(train) < MIN_HISTORY:
        return "moving_avg"
    inner, val = _split(train)
    scores = {}
    for name in candidates_for(len(inner)):
        try:
            scores[name] = wape(val, CANDIDATES[name](inner, len(val), prior))
        except Exception:  # a failed fit just drops the candidate
            continue
    if scores.get("moving_avg") is None:
        return "moving_avg"
    best = min(scores, key=lambda name: scores[name])
    return best if scores[best] <= scores["moving_avg"] * (1 - SWITCH_MARGIN) else "moving_avg"


def fit_series(series: np.ndarray, prior=None) -> Fit:
    """Needs ≥ MIN_HISTORY days. Rolling origin: the model is chosen on the window before the
    last HOLDOUT days and scored on them, so the reported WAPE is out of sample."""
    series = np.asarray(series, dtype=float)
    train, test = _split(series)
    chosen = choose_model(train, prior)
    baseline = moving_average(train, len(test))
    try:
        backtest = CANDIDATES[chosen](train, len(test), prior)
        likely = CANDIDATES[chosen](series, HORIZON, prior)
    except Exception:
        chosen, backtest = "moving_avg", baseline
        likely = moving_average(series, HORIZON)
    residuals = test - backtest
    q10, q90 = np.quantile(residuals, [0.1, 0.9])
    return Fit(
        model=chosen,
        likely=likely,
        low=np.minimum(np.clip(likely + q10, 0, None), likely),
        high=np.maximum(likely + q90, likely),
        sigma=float(np.std(residuals, ddof=1)) if len(residuals) > 1 else 0.0,
        wape=wape(test, backtest),
        baseline_wape=wape(test, baseline),
        abs_err=float(np.sum(np.abs(residuals))),
        actual_sum=float(np.sum(test)),
        baseline_abs_err=float(np.sum(np.abs(test - baseline))),
        backtest=[(float(a), float(f)) for a, f in zip(test, backtest, strict=True)],
    )


def weekday_profile(series_by_start: list[tuple[date, np.ndarray]]) -> list[float]:
    """Mean-1 weekday shares (Mon=0) pooled over several products; flat when there is no data."""
    sums, counts = np.zeros(7), np.zeros(7)
    for start, series in series_by_start:
        if not len(series) or series.mean() <= 0:
            continue
        scaled = series / series.mean()
        first = start.weekday()
        for i, value in enumerate(scaled):
            sums[(first + i) % 7] += value
            counts[(first + i) % 7] += 1
    if not counts.all():
        return [1.0] * 7
    shares = sums / counts
    return list(shares / shares.mean())


def profile_fit(series: np.ndarray, profile: list[float], start: date) -> Fit:
    """< MIN_HISTORY days: own mean shaped by the category weekday profile; Poisson-ish band."""
    mean = float(np.mean(series)) if len(series) else 0.0
    likely = np.array([mean * profile[(start + timedelta(i)).weekday()] for i in range(HORIZON)])
    spread = Z80 * np.sqrt(likely)
    return Fit(
        model="category_profile",
        likely=likely,
        low=np.clip(likely - spread, 0, None),
        high=likely + spread,
        sigma=float(np.sqrt(mean)),
    )
