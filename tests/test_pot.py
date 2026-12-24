"""Tests for src/models/pot.py (Phase 05, Step 04c). Synthetic data."""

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
from scipy.stats import genpareto  # noqa: E402

from src.models import evt, pot  # noqa: E402
from src.models.block_maxima import BLOCK_VARIABLES  # noqa: E402


def test_dry_spells_stop_at_wet_days_and_season_ends():
    rain = np.array([[0, 0.9, 1.0, 0, 5], [0, 0, 0, 0, 0], [3, 3, 3, 3, 0]])
    length, season = pot.dry_spells(rain)
    np.testing.assert_array_equal(length, [2, 1, 5, 1])
    np.testing.assert_array_equal(season, [0, 0, 1, 2])


def test_days_closer_than_three_are_one_event():
    x = np.zeros((2, 20))
    x[0, [2, 4, 7]] = [5, 9, 6]  # 2 and 4 together; 7 is three days after 4
    x[0, 19] = 7
    x[1, 0] = 8  # the next season is always a new event
    ev = pot.threshold_events(x, 50)
    np.testing.assert_allclose(ev.excess + ev.threshold, [6, 7, 8, 9])
    np.testing.assert_array_equal(ev.season, [0, 0, 1, 0])


def test_spell_threshold_lies_between_whole_days():
    rng = np.random.default_rng(0)
    ev = pot.spell_events(rng.choice([0, 5], (30, 200), p=[0.8, 0.2]), 95)
    assert ev.threshold % 1 == 0.5
    assert ev.excess.min() >= 0.5


def test_minima_are_negated():
    daily = np.random.default_rng(1).normal(5, 3, (40, 92))
    ev = pot.cell_events("tnn_aug_oct", daily, 95)
    assert -(ev.threshold + ev.excess[-1]) == pytest.approx(daily.min())


@pytest.mark.parametrize("xi", [-0.3, 0.0, 0.2])
def test_fit_recovers_known_parameters(xi):
    x = np.sort(genpareto.rvs(xi, scale=2, size=200_000, random_state=2))
    fit = pot.fit_gpd(x, 1000)
    assert fit.xi[0] == pytest.approx(xi, abs=0.02)
    assert fit.scale[0] == pytest.approx(2, rel=0.02)
    assert fit.rate[0] == 200


def test_counts_equal_repeated_values():
    rng = np.random.default_rng(3)
    x = np.sort(rng.exponential(size=30))
    counts = rng.integers(0, 4, (5, 30))
    many = pot.fit_gpd(x, 10, counts)
    for i, c in enumerate(counts):
        one = pot.fit_gpd(np.repeat(x, c), 10)
        np.testing.assert_allclose([v[i] for v in many], [v[0] for v in one])


@pytest.mark.parametrize("xi", [-0.2, 0.0, 0.15])
def test_level_equals_the_gev_level_of_the_season_maximum(xi):
    """Poisson events with GPD excesses have GEV season maxima."""
    rate, scale, u = 3.0, 2.0, 30.0
    fit = pot.GpdFit(*(np.array([v]) for v in (rate, scale, xi)))
    gev_scale = scale * rate**xi
    loc = u + (scale * np.log(rate) if xi == 0 else (gev_scale - scale) / xi)
    np.testing.assert_allclose(
        pot.gpd_level(20, u, fit), evt.return_level(20, loc, gev_scale, xi)
    )


def test_level_is_held_at_the_window_length():
    var = BLOCK_VARIABLES["cdd_apr_oct"]
    assert pot.physical_level(np.array([500.0]), var)[0] == 214
    assert pot.physical_level(np.array([3.0]), BLOCK_VARIABLES["tnn_aug_oct"])[0] == -3


def test_residuals_are_unit_exponential():
    x = np.sort(genpareto.rvs(-0.2, scale=3, size=50_000, random_state=4))
    ev = pot.Events(10.0, x, np.zeros(x.size, int))
    r = pot.exponential_residuals(ev, pot.fit_gpd(x, 1))
    assert r.mean() == pytest.approx(1, abs=0.02)
    assert np.median(r) == pytest.approx(np.log(2), abs=0.02)


def test_dispersion():
    rng = np.random.default_rng(5)
    even = np.repeat(np.arange(2000), rng.poisson(2, 2000))
    assert pot.dispersion(even, 2000) == pytest.approx(1, abs=0.1)
    assert pot.dispersion(np.repeat([0, 1], 50), 100) > 10


def test_sample_and_window():
    cells = pd.DataFrame(
        {
            "lat": np.tile(np.linspace(-35, -33, 40), 2),
            "lon": np.linspace(140, 150, 80),
            "aagis_code": np.repeat([1, 2], 40),
        }
    )
    use = np.arange(80) != 0
    s = pot.sample_cells(cells, use, {"1", "2"})
    assert 0 not in s and np.unique(s).size == s.size
    assert (np.bincount(s // 40) <= pot.CELLS_PER_REGION).all()

    def loader(variable, year):
        time = pd.date_range(f"{year}-01-01", f"{year}-12-31")
        v = np.repeat(time.month.to_numpy(float), 2).reshape(-1, 1, 2)
        return xr.DataArray(
            v,
            dims=("time", "lat", "lon"),
            coords={"time": time, "lat": [0.0], "lon": [0.0, 1.0]},
        )

    d = pot.window_days("txx_sep_oct", 2000, np.arange(2), loader)
    assert d.shape == (61, 2) and set(np.unique(d)) == {9, 10}


def test_mean_excess_is_flat_for_exponential_values():
    v = np.random.default_rng(6).exponential(2, 200_000)
    np.testing.assert_allclose(pot.mean_excess(v, np.array([50, 80, 95])), 2, rtol=0.03)
