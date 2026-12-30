"""Tests for src/models/regional_effects.py (Phase 06, Step 05). Synthetic data only."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pytest  # noqa: E402
import statsmodels.api as sm  # noqa: E402
from test_yield_model import BETA, panel  # noqa: E402

from src.models import regional_effects as rg  # noqa: E402
from src.models import season_bootstrap as sb  # noqa: E402
from src.models import yield_model as ym  # noqa: E402


def noisy(seed: int, spread: float = 0.0):
    """Errors half shared within a season; SPI-12 effects differ by `spread`."""
    rng = np.random.default_rng(seed)
    p = panel(0.0, seed=seed)
    season = p["season_year"].to_numpy() - 1989
    region = p["aagis_code"].str[1:].astype(int).to_numpy()
    e = 0.2 * rng.standard_normal(35)[season] + 0.2 * rng.standard_normal(len(p))
    extra = spread * rng.standard_normal(8)[region] * p["spi12_oct"]
    return p.assign(log_yield=p["log_yield"] + e + extra)


def test_region_fits_agree_with_statsmodels():
    p = noisy(0)
    b, v = rg.region_fits(rg.split(p))
    g = p[p["aagis_code"] == "r3"]
    x = np.column_stack(
        [np.ones(35), g["season_year"], g[list(ym.MAIN.predictors)].to_numpy()]
    )
    ref = sm.OLS(g["log_yield"].to_numpy(), x).fit()
    np.testing.assert_allclose(b[3], ref.params[2:], rtol=1e-6)
    np.testing.assert_allclose(np.sqrt(v[3]), ref.bse[2:], rtol=1e-6)


def test_exact_data_give_the_common_effect_back():
    r = rg.split(panel())
    b, v = rg.region_fits(r)
    np.testing.assert_allclose(b, np.tile(list(BETA.values()), (8, 1)), atol=1e-8)
    np.testing.assert_allclose(rg.pool(b, v)["mean"], list(BETA.values()), atol=1e-8)


def test_pooling_limits():
    v = np.full((6, 1), 0.01)
    alike = rg.pool(np.full((6, 1), 0.3), v)
    assert alike["tau"][0] == 0 and np.allclose(alike["pooled"], 0.3)
    b = np.array([[-5.0], [-3.0], [-1.0], [1.0], [3.0], [5.0]])
    apart = rg.pool(b, v)
    np.testing.assert_allclose(apart["pooled"], b, atol=0.01)
    assert apart["tau"][0] == pytest.approx(b.std(ddof=1), rel=0.01)


def test_imprecise_region_moves_further_to_the_mean():
    b = np.array([[0.0], [0.4], [0.1], [0.5], [1.0], [1.0]])
    v = np.array([[0.01], [0.01], [0.01], [0.01], [0.01], [0.2]])
    out = rg.pool(b, v)
    assert abs(out["pooled"][5, 0] - 1) > abs(out["pooled"][4, 0] - 1)


def test_region_without_hot_days_gets_no_weight():
    p = noisy(1)
    p.loc[p["aagis_code"] == "r2", ym.HEAT] = 0.0
    b, v = rg.region_fits(rg.split(p))
    assert np.isinf(v[2, 2]) and np.isfinite(v[2, :2]).all()
    out = rg.pool(b, v)
    assert out["pooled"][2, 2] == pytest.approx(out["mean"][2])
    assert np.isfinite(out["pooled"]).all()


def test_draws_use_the_seasons_drawn():
    r = rg.split(noisy(2))
    ones = np.ones((1, 35))
    d = rg.pooled_draws(r, ones)
    np.testing.assert_allclose(d["pooled"][0], rg.pool(*rg.region_fits(r))["pooled"])


def test_q_has_the_right_size_and_the_interval_of_tau_does_not():
    """Regions that respond alike: Q rejects rarely, the interval often."""
    counts = sb.season_draws(100)
    q_rejects, tau_rejects = [], []
    for seed in range(25):
        p = noisy(seed)
        r = rg.split(p)
        q = rg.pool(*rg.region_fits(r))["q"]
        ref = rg.q_reference(p, r, n_draws=100)
        q_rejects.append((ref >= q).mean(axis=0) < 0.05)
        tau = rg.pooled_draws(r, counts)["tau"]
        tau_rejects.append(np.percentile(tau, 2.5, axis=0) > 0)
    assert np.mean(q_rejects) < 0.12
    assert np.mean(tau_rejects) > np.mean(q_rejects)


def test_q_finds_real_differences():
    found = []
    for seed in range(10):
        p = noisy(seed, spread=0.25)
        r = rg.split(p)
        q = rg.pool(*rg.region_fits(r))["q"][0]
        found.append((rg.q_reference(p, r, n_draws=100)[:, 0] >= q).mean() < 0.05)
    assert np.mean(found) >= 0.8
