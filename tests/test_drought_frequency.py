"""Tests for src/models/drought_frequency.py (Phase 05, Step 04b). Synthetic data."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import xarray as xr  # noqa: E402
from reference_loglogistic import loglogistic_fit  # noqa: E402
from scipy import stats  # noqa: E402

from src.indicators.drought import _thom_gamma_fit  # noqa: E402
from src.models import drought_frequency as df  # noqa: E402
from src.models.evt_stationary import RegionIndex  # noqa: E402

BASE = np.arange(63) < 29  # SPI-12: 1962-1990 out of 1962-2024
LATE = ~BASE


def test_monthly_cells_and_october_totals():
    def loader(variable, year):
        time = pd.date_range(f"{year}-01-01", f"{year}-12-31")
        values = np.ones((time.size, 1, 2)) * (year - 2000)
        if year == 2002:
            values[time.month == 9, 0, 1] = np.nan
        return xr.DataArray(
            values,
            dims=("time", "lat", "lon"),
            coords={"time": time, "lat": [0.0], "lon": [0.0, 1.0]},
        )

    monthly = {y: df.monthly_cells("x", y, np.arange(2), loader) for y in (2001, 2002)}
    assert monthly[2001][1, 0] == 28
    three = df.october_totals(monthly, 3, 2001, 2002)
    np.testing.assert_allclose(three, [[92, 92], [184, np.nan]])
    twelve = df.october_totals(monthly, 12, 2002, 2002)
    assert twelve[0, 0] == 61 + 2 * (365 - 61)  # Nov-Dec 2001, Jan-Oct 2002


def test_fits_match_the_index_code():
    rng = np.random.default_rng(1)
    x = rng.gamma(4, 30, (30, 6))
    x[:3, 2] = 0
    shape, scale, zero = df.gamma_fit(x)
    for j in range(6):
        assert (shape[j], scale[j]) == pytest.approx(_thom_gamma_fit(x[:, j]))
    assert zero[2] == pytest.approx(0.1) and zero[0] == 0


def test_logistic_level_matches_the_spei_code_and_extends_it():
    d = np.random.default_rng(1).gamma(1, 30, (30, 6)) - 100
    alpha, beta, origin = np.array([loglogistic_fit(c) for c in d.T]).T
    odds = df.EVENT_PROB / (1 - df.EVENT_PROB)
    former = df.logistic_fit(d, "plotting-position")
    np.testing.assert_allclose(
        df.logistic_quantile(df.EVENT_PROB, *former),
        origin + alpha * odds ** (1 / beta),
    )
    level = df.logistic_quantile(df.EVENT_PROB, *df.logistic_fit(d))
    np.testing.assert_allclose(df.drought_level(d, "logistic"), level)
    assert np.isnan(loglogistic_fit(-d[:, 0])[0])  # negative skewness
    t3, l2, mean = df.logistic_fit(-d)
    mirrored = df.logistic_quantile(0.3, t3, l2, mean)
    t3, l2, mean = df.logistic_fit(np.random.default_rng(2).normal(size=(5000, 1)))
    assert np.isfinite(mirrored).all() and abs(t3[0]) < 0.02
    # Zero skewness: the logistic distribution, scale equal to the L-scale.
    assert df.logistic_quantile(0.9, np.zeros(1), 2.0, 5.0)[0] == pytest.approx(
        5 + 2 * np.log(9)
    )


def test_level_is_where_the_index_equals_the_event_level():
    rng = np.random.default_rng(2)
    x = rng.gamma(4, 30, (40, 3))
    x[0, 1] = 0  # 2.5% zeros
    x[:4, 2] = 0  # 10% zeros: more likely than the event itself
    level = df.drought_level(x, "gamma")
    shape, scale, zero = df.gamma_fit(x)
    h = zero + (1 - zero) * stats.gamma.cdf(level, shape, scale=scale)
    np.testing.assert_allclose(stats.norm.ppf(h[:2]), df.EVENT_LEVEL)
    assert level[2] == -np.inf


def test_total_below_the_support_is_a_drought():
    x = np.random.default_rng(3).gamma(1, 30, (40, 1))
    x[-1] = -1000
    base = np.arange(40) < 30
    origin = loglogistic_fit(x[base, 0])[2]
    assert x[-1, 0] < origin
    assert df.drought_events(x, base, "logistic")[-1, 0] == 1


def test_missing_total_is_not_counted_as_no_drought():
    x = np.random.default_rng(4).gamma(4, 30, (40, 2))
    x[35, 0] = np.nan
    e = df.drought_events(x, np.arange(40) < 30, "gamma")
    assert np.isnan(e[35, 0]) and np.isfinite(e[:, 1]).all()


def test_expected_share_is_above_nominal_outside_the_baseline_only():
    early, late = df.expected_shares(np.array([4.0, 40.0]), BASE, LATE, "gamma")
    assert (late > df.EVENT_PROB + 0.005).all() and (late < 0.09).all()
    assert (early < late).all()


@pytest.fixture(scope="module")
def region():
    """Two regions of 20 cells that share their seasons (correlation 0.8)."""
    cells = pd.DataFrame(
        {
            "lat": np.tile(np.linspace(-35, -33, 20), 2),
            "lon": np.linspace(140, 150, 40),
            "aagis_code": np.repeat([1, 2], 20),
        }
    )
    index = RegionIndex(cells, np.ones(40, bool))
    rng = np.random.default_rng(5)
    z = np.sqrt(0.8) * rng.standard_normal((63, 1))
    z = z + np.sqrt(0.2) * rng.standard_normal((63, 40))
    return index, stats.gamma.ppf(stats.norm.cdf(z), 8, scale=50)


def test_reordered_seasons_agree_with_the_simulation(region):
    index, _ = region
    rng = np.random.default_rng(6)
    x = rng.gamma(8, 50, (63, 40))  # independent cells: little noise in the mean
    draws, failed = df.reordered_shares(x, BASE, LATE, "gamma", index, 400)
    assert failed == 0 and draws.shape == (400, 2, 2)
    expected = df.expected_shares(np.array([8.0]), BASE, LATE, "gamma")
    np.testing.assert_allclose(draws.mean(axis=(0, 2)), expected[:, 0], atol=0.01)


def test_a_drier_late_period_lies_outside_the_reordered_range(region):
    index, x = region
    drier = np.where(LATE[:, None], 0.6 * x, x)
    draws, _ = df.reordered_shares(drier, BASE, LATE, "gamma", index, 200)
    share = index.mean(df.period_shares(df.drought_events(drier, BASE, "gamma"), LATE))
    assert (share[1] > np.quantile(draws[:, 1], 0.975, axis=0)).all()


def test_bootstrap_resamples_within_periods():
    season = np.where(LATE, 0.3, 0.1)[:, None] * np.ones((1, 2))
    draws = df.bootstrap_shares(season, LATE, 50)
    np.testing.assert_allclose(draws[:, 0], 0.1)
    np.testing.assert_allclose(draws[:, 1], 0.3)
