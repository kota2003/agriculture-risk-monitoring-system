"""Tests for src/models/evt_stationary.py (Phase 05, Step 03). Synthetic data."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from src.indicators._base import RegionAggregator  # noqa: E402
from src.models import evt  # noqa: E402
from src.models import evt_stationary as es  # noqa: E402
from src.models.block_maxima import BLOCK_VARIABLES  # noqa: E402

TXX, TNN = BLOCK_VARIABLES["txx_sep_oct"], BLOCK_VARIABLES["tnn_aug_oct"]
CDD = BLOCK_VARIABLES["cdd_apr_oct"]
LAT = np.linspace(-36, -30, 13)
LON = np.array([145.0, 146.0, 147.0, 148.0])


@pytest.fixture
def cells():
    la, lo = (a.ravel() for a in np.meshgrid(LAT, LON, indexing="ij"))
    return pd.DataFrame(
        {"lat": la, "lon": lo, "aagis_code": np.where(lo < 147, "123", "521")}
    )


def _sample(n_blocks, n_cells, xi=-0.2, seed=0, rho=0.0):
    from scipy.stats import norm

    rng = np.random.default_rng(seed)
    z = np.sqrt(rho) * rng.standard_normal((n_blocks, 1))
    z = z + np.sqrt(1 - rho) * rng.standard_normal((n_blocks, n_cells))
    return evt.gev_quantile(norm.cdf(z), 32.0, 2.0, xi)


def test_region_stats_equal_the_shared_aggregator(cells):
    index = es.RegionIndex(cells, np.ones(len(cells), bool))
    grid = np.random.default_rng(1).normal(size=(LAT.size, LON.size))
    out = index.stats(grid.ravel())
    ref = RegionAggregator(cells, LAT, LON).summarise(grid, stats=es.CELL_STATS)
    assert index.regions == [r["aagis_code"] for r in ref]
    for i, stat in enumerate(es.CELL_STATS):
        np.testing.assert_allclose(out[i], [r[stat] for r in ref])


def test_ineligible_cells_are_left_out(cells):
    x = _sample(64, len(cells))
    x[:, 0] = 1e6
    eligible = np.ones(len(cells), bool)
    eligible[0] = False
    index = es.RegionIndex(cells, eligible)
    fit = es.fit_cells(x, index, np.zeros(2, bool))
    assert np.isnan(fit.xi[0]) and np.isfinite(fit.xi[1:]).all()
    assert index.mean(x).max() < 100


def test_shared_and_own_shapes(cells):
    x = _sample(64, len(cells))
    index = es.RegionIndex(cells, np.ones(len(cells), bool))
    fit = es.fit_cells(x, index, np.array([False, True]))
    a, b = index.members
    assert np.unique(fit.xi[a]).size == 1 and np.unique(fit.xi[b]).size == b.size
    assert fit.xi[a][0] == fit.xi_region[0] == pytest.approx(-0.2, abs=0.08)
    np.testing.assert_allclose(
        fit.xi[b], evt.xi_from_t3(evt.sample_lmoments(x[:, b]).t3)
    )


def test_minima_are_reported_on_the_physical_scale():
    # -T_min ~ GEV(1, 2, -0.2): the 20-season level is a low temperature
    z = es.levels([10, 20], np.array([1.0]), np.array([2.0]), np.array([-0.2]), TNN)
    assert z[1, 0] < z[0, 0] < -1.0
    p = es.exceedance(
        [z[1, 0]], np.array([1.0]), np.array([2.0]), np.array([-0.2]), TNN
    )
    assert p[0, 0] == pytest.approx(0.05)


def test_dry_spell_levels_stop_at_the_window_length():
    z = es.levels([10, 50], np.array([150.0]), np.array([40.0]), np.array([0.1]), CDD)
    assert z.max() == 214.0


def test_analysis_is_reproducible_and_consistent(cells):
    x = _sample(64, len(cells), rho=0.8)
    index = es.RegionIndex(cells, np.ones(len(cells), bool))
    own = np.array([False, True])
    a, b = (es.stationary_analysis(x, index, own, TXX, [3], n_boot=40) for _ in "ab")
    for k in a.estimate:
        np.testing.assert_array_equal(a.low[k], b.low[k])
        assert (a.low[k] <= a.high[k]).all()
    level = a.estimate["season_level"]
    assert (np.diff(level, axis=0) > 0).all()
    # the named season's probability follows from the region-season fit
    lm = evt.sample_lmoments(a.season_series)
    xi = evt.xi_from_t3(lm.t3)
    par = evt.gev_from_lmoments(lm.l1, lm.l2, xi)
    t = evt.return_period(a.season_series[3], *par, xi)
    np.testing.assert_allclose(1 / a.estimate["event_prob"][0], t)


def test_year_bootstrap_carries_spatial_dependence(cells):
    """Intervals must widen when cells share their seasons."""
    index = es.RegionIndex(cells, np.ones(len(cells), bool))
    width = []
    for rho in (0.0, 0.95):
        r = es.stationary_analysis(
            _sample(64, len(cells), rho=rho), index, np.zeros(2, bool), TXX, [0], 200
        )
        width.append((r.high["cell_level"] - r.low["cell_level"])[0, 1].mean())
    assert width[1] > 2 * width[0]


def test_interval_coverage_of_the_twenty_season_level(cells):
    """Rough check: 95% intervals should cover the truth most of the time."""
    truth = evt.return_level(20, 32.0, 2.0, -0.2)
    index = es.RegionIndex(cells, np.ones(len(cells), bool))
    hits = []
    for s in range(40):
        x = _sample(64, len(cells), seed=s, rho=0.9)
        r = es.stationary_analysis(x, index, np.zeros(2, bool), TXX, [0], n_boot=100)
        hits.append(r.low["cell_level"][0, 1] <= truth)
        hits.append(r.high["cell_level"][0, 1] >= truth)
    assert np.mean(hits) > 0.9


def test_gumbel_residuals_are_standard(cells):
    x = _sample(2000, len(cells))
    index = es.RegionIndex(cells, np.ones(len(cells), bool))
    r = es.gumbel_residuals(x, es.fit_cells(x, index, np.zeros(2, bool)))
    assert np.nanmean(r) == pytest.approx(np.euler_gamma, abs=0.03)
