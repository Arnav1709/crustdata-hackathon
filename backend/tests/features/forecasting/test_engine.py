from datetime import date, timedelta

import numpy as np
import pytest

from app.features.forecasting import engine

WEEKLY = [0.6, 0.8, 0.9, 1.0, 1.1, 1.6, 2.0]


def weekly_series(days, base=20, noise=0.0, seed=0):
    rng = np.random.default_rng(seed)
    values = np.array([base * WEEKLY[i % 7] for i in range(days)])
    return np.clip(values + rng.normal(0, noise, days), 0, None).round()


def test_wape_maths():
    actual, forecast = np.array([10.0, 0.0, 5.0]), np.array([8.0, 2.0, 5.0])
    assert engine.wape(actual, forecast) == pytest.approx(4 / 15)
    assert engine.wape(np.zeros(3), forecast) is None


def test_holdout_without_sales_falls_back_to_moving_average():
    series = np.concatenate([np.full(76, 5.0), np.zeros(14)])
    fit = engine.fit_series(series)
    assert fit.model == "moving_avg" and fit.wape is None and fit.actual_sum == 0


def test_weekday_pattern_beats_moving_average():
    fit = engine.fit_series(weekly_series(90, noise=1.5))
    assert fit.model in ("seasonal_naive", "holt_winters")
    assert fit.wape < fit.baseline_wape
    assert len(fit.likely) == engine.HORIZON and len(fit.backtest) == engine.HOLDOUT


def test_flat_series_keeps_moving_average_on_ties():
    fit = engine.fit_series(np.full(60, 10.0))
    assert fit.model == "moving_avg" and fit.wape == 0
    assert np.allclose(fit.likely, 10) and np.allclose(fit.low, 10) and np.allclose(fit.high, 10)


def test_holt_winters_needs_28_days():
    assert "holt_winters" not in engine.candidates_for(27)
    assert "holt_winters" in engine.candidates_for(28)
    assert engine.fit_series(weekly_series(20)).model != "holt_winters"


def test_range_covers_about_80_percent_of_a_noisy_holdout():
    hits = total = 0
    for seed in range(8):
        rng = np.random.default_rng(seed)
        lam = np.array([12 * WEEKLY[i % 7] for i in range(90 + 28)])
        series = rng.poisson(lam).astype(float)
        fit = engine.fit_series(series[:90])
        future = series[90:]
        hits += int(np.sum((future >= fit.low[:28]) & (future <= fit.high[:28])))
        total += 28
        assert np.all(fit.low <= fit.likely) and np.all(fit.likely <= fit.high)
        assert np.all(fit.low >= 0)
    assert 0.65 <= hits / total <= 0.95


def test_weekday_profile_and_short_history_fallback():
    monday = date(2026, 11, 30)
    peers = [(monday, weekly_series(28)), (monday, weekly_series(28, base=5))]
    profile = engine.weekday_profile(peers)
    assert np.mean(profile) == pytest.approx(1)
    assert profile[6] > profile[0]
    fit = engine.profile_fit(np.full(5, 4.0), profile, monday)
    assert fit.model == "category_profile" and fit.wape is None
    assert fit.likely[0] == pytest.approx(4 * profile[0])
    assert fit.likely[6] == pytest.approx(4 * profile[6])
    assert engine.weekday_profile([]) == [1.0] * 7
    assert np.allclose(engine.profile_fit(np.zeros(0), profile, monday).likely, 0)
    assert monday + timedelta(days=6) == date(2026, 12, 6)


def test_model_is_chosen_before_the_scored_window():
    # Weekly pattern until the last 14 days, then flat at the same mean: selection still
    # picks a seasonal model, and the honest score can lose to the average.
    pattern = weekly_series(76)
    series = np.concatenate([pattern, np.full(14, round(pattern[-28:].mean()))])
    fit = engine.fit_series(series)
    assert fit.model in ("seasonal_naive", "holt_winters")
    assert fit.wape > fit.baseline_wape
    assert engine.choose_model(series[:-14]) == fit.model


def test_weekday_level_scales_the_28_day_level_by_weekday_shares():
    series = weekly_series(56)
    out = engine.weekday_level(series, 7)
    level = series[-28:].mean()
    # 8 weeks per weekday against SHRINK=4 flat pseudo-observations
    own = np.array(WEEKLY) / np.mean(WEEKLY)
    expected = (8 * own + 4) / 12
    expected = level * expected / expected.mean()
    assert np.allclose(out, expected)  # 56 days: position 56 % 7 = 0 is Monday again


def test_weekday_level_leans_on_the_prior_when_history_is_thin():
    flat = np.full(7, 10.0)
    prior = [2.0, 1, 1, 1, 1, 1, 0.0]
    out = engine.weekday_level(flat, 7, prior)
    assert out[0] > 10 > out[6]
    assert engine.weekday_level(flat, 7).tolist() == [10.0] * 7


def test_ensemble_is_the_mean_of_its_parts():
    short, long = weekly_series(20), weekly_series(60)
    assert np.allclose(
        engine.ensemble(short, 7),
        (engine.moving_average(short, 7) + engine.weekday_level(short, 7)) / 2,
    )
    parts = [engine.moving_average(long, 7), engine.weekday_level(long, 7)]
    parts.append(engine.holt_winters(long, 7))
    assert np.allclose(engine.ensemble(long, 7), np.mean(parts, axis=0))
    assert {"weekday_level", "ensemble"} <= set(engine.candidates_for(14))


@pytest.mark.parametrize("challenger, expect", [(8.1, "moving_avg"), (8.3, "challenger")])
def test_switching_from_moving_average_needs_a_10_percent_margin(monkeypatch, challenger, expect):
    # Selection window actuals are 10/day: MA (8) has WAPE 0.20; 8.1 → 0.19 (5 % better),
    # 8.3 → 0.17 (15 % better).
    monkeypatch.setitem(engine.CANDIDATES, "moving_avg", lambda t, h, p=None: np.full(h, 8.0))
    monkeypatch.setitem(
        engine.CANDIDATES, "challenger", lambda t, h, p=None: np.full(h, challenger)
    )
    monkeypatch.setattr(engine, "candidates_for", lambda n: ["moving_avg", "challenger"])
    assert engine.choose_model(np.full(40, 10.0)) == expect
