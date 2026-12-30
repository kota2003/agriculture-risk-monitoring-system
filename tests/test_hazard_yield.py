"""Tests for src/models/hazard_yield.py (Phase 06, Step 07). Synthetic data only."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from test_yield_model import BETA, panel  # noqa: E402

from src.models import hazard_yield as hy  # noqa: E402
from src.models import yield_model as ym  # noqa: E402

YEARS = np.arange(1962, 2025)
SLOPES = {"spi12_oct": -0.01, "spi3_oct": -0.005, ym.HEAT: 0.08}


def climate(noise=0.5, seed=0, regions=8):
    rng = np.random.default_rng(seed)
    return {
        k: b * (YEARS[:, None] - 1990) + noise * rng.standard_normal((63, regions))
        for k, b in SLOPES.items()
    }


def test_moved_seasons_differ_by_the_trend_and_keep_their_departures():
    v = climate()[ym.HEAT]
    a, b = hy.moved_seasons(v, YEARS, np.ones(63))
    np.testing.assert_allclose(np.ptp(b - a, axis=0), 0, atol=1e-9)
    slope = np.polyfit(YEARS, v, 1)[0]
    np.testing.assert_allclose((b - a)[0], 62 * slope)
    assert np.polyfit(YEARS, a, 1)[0] == pytest.approx(np.zeros(8), abs=1e-9)


def test_linear_model_gives_coefficient_times_change():
    est, _ = hy.translate(panel(), climate(noise=0), YEARS, ym.MAIN, n_draws=2)
    heat = BETA[ym.HEAT] * 62 * SLOPES[ym.HEAT]
    water = 62 * sum(BETA[k] * SLOPES[k] for k in ym.WATER)
    np.testing.assert_allclose(est, np.tile([heat, water, heat + water], (8, 1)))


def test_one_sided_response_counts_only_the_dry_side():
    v = {"spi12_oct": np.array([[-1.0], [2.0]])}
    b = hy.basis(v, ("spi12_oct", "spi12_oct_over-1", "spi12_oct_over0"))
    np.testing.assert_allclose(b[:, 0], [[-1, 0, 0], [2, 3, 2]])
    # slope 0.5 below zero and none above
    y = b[:, 0] @ [0.5, 0.0, -0.5]
    np.testing.assert_allclose(y, [-0.5, 0.0])


def test_piecewise_and_linear_agree_when_the_response_is_linear():
    p, v = panel(), climate()
    a, _ = hy.translate(p, v, YEARS, ym.MAIN, n_draws=2)
    b, _ = hy.translate(p, v, YEARS, ym.CHECKS["C4"], n_draws=2)
    np.testing.assert_allclose(a, b, atol=1e-8)


def test_draws_are_centred_and_add_up():
    p, v = panel(noise=0.2), climate(seed=1)
    est, draws = hy.translate(p, v, YEARS, ym.MAIN, n_draws=300)
    assert set(draws) == {"season", "block2"}
    for d in draws.values():
        assert d.shape == (300, 8, 3)
        np.testing.assert_allclose(d[..., 0] + d[..., 1], d[..., 2])
        gap = d.mean(axis=(0, 1)) - est.mean(axis=0)
        assert (np.abs(gap) < 0.25 * d.mean(axis=1).std(axis=0)).all()


def test_incomplete_climate_series_are_refused():
    rows = [
        {"aagis_code": "a", "season_year": y, "spi12_oct": 0.0, "spi3_oct": 0.0}
        for y in YEARS
    ]
    f = pd.DataFrame(rows).assign(**{ym.HEAT: 1.0})
    f.loc[3, "spi3_oct"] = np.nan
    with pytest.raises(ValueError):
        hy.climate_values(f.set_index(["aagis_code", "season_year"]), ["a"])
