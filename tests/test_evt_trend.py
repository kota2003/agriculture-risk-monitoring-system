"""Tests for src/models/evt_trend.py (Phase 05, Step 04a). Synthetic data."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from scipy.stats import norm  # noqa: E402

from src.models import evt  # noqa: E402
from src.models import evt_trend as tr  # noqa: E402
from src.models.block_maxima import BLOCK_VARIABLES  # noqa: E402

TXX, TNN = BLOCK_VARIABLES["txx_sep_oct"], BLOCK_VARIABLES["tnn_aug_oct"]
CDD = BLOCK_VARIABLES["cdd_apr_oct"]
YEARS = np.arange(1961, 2025)
T = tr.season_time(YEARS)


def _region(shift, m=30, rho=0.8, xi=-0.2, growth=0.0, seed=0, t=T):
    """Cells with their own level and spread; location moves by `shift` x scale."""
    rng = np.random.default_rng(seed)
    z = np.sqrt(rho) * rng.standard_normal((t.size, 1))
    z = z + np.sqrt(1 - rho) * rng.standard_normal((t.size, m))
    base = evt.gev_quantile(
        norm.cdf(z), shift * t[:, None], np.exp(growth * t)[:, None], xi
    )
    level, spread = np.linspace(28, 36, m), np.linspace(1.5, 2.5, m)
    lat, lon = np.linspace(-36, -30, m), np.linspace(143, 147, m)
    return level + spread * base, lat, lon, np.full(m, 1 / m), spread


def _name(var, q):
    return tr.quantity_names(var).index(q)


def test_time_axis():
    assert T[0] == -1 and T[-1] == 1
    assert T[np.flatnonzero(YEARS == 1992)[0]] == pytest.approx(-1 / 63)


def test_known_change_is_recovered():
    t = tr.season_time(np.arange(3000))
    x, lat, lon, w, spread = _region(0.4, m=10, t=t)
    none = np.empty((0, t.size), dtype=int)
    with np.errstate(invalid="ignore"), pytest.warns(RuntimeWarning):
        r = tr.region_trend(x, lat, lon, w, t, none, TXX)
    truth = 2 * 0.4 * spread.mean()
    q = _name(TXX, "level20_change")
    np.testing.assert_allclose(r.estimate[:, q], truth, rtol=0.12)
    z = evt.return_level(20, -0.4, 1.0, -0.2)
    p = 1 - evt.gev_cdf(z, 0.4, 1.0, -0.2)
    assert r.estimate[0, _name(TXX, "prob_last")] == pytest.approx(p, abs=0.02)


def test_scale_change_is_seen_only_by_the_second_model():
    t = tr.season_time(np.arange(3000))
    x, *_ = _region(0.0, m=5, growth=0.3, t=t)
    lm = evt.sample_lmoments(x)
    y = (x - lm.l1) / lm.l2
    assert tr.fit_trend(y, t, "location").b[1] == 0
    assert tr.fit_trend(y, t, "location+scale").b[1] == pytest.approx(0.3, abs=0.05)


def test_minima_have_physical_signs():
    # warming: -T_min falls, so the 20-season cold night gets warmer
    x, lat, lon, w, _ = _region(-0.5, seed=1)
    x = x - 32
    r = tr.region_trend(x, lat, lon, w, T, tr.resampled_seasons(64, 3), TNN)
    e = dict(zip(tr.quantity_names(TNN), r.estimate[0]))
    assert e["level20_change"] > 0 and e["prob_last"] < 0.05
    assert e["pchange_0"] < 0 and e["pfirst_2"] >= e["pfirst_0"]
    assert e["level20_change"] == pytest.approx(e["level20_last"] - e["level20_first"])


def test_no_trend_gives_intervals_that_cover_zero():
    q = _name(CDD, "level20_change")
    hits = []
    for s in range(20):
        x, lat, lon, w, _ = _region(0.0, seed=s, m=20)
        r = tr.region_trend(x, lat, lon, w, T, tr.resampled_seasons(64, 60), CDD)
        lo, hi = tr.interval(r.draws)[:, 0, q]
        hits.append(lo <= 0 <= hi)
        assert r.failed.max() <= tr.MAX_FAILED
    assert np.mean(hits) >= 0.8


def test_seasons_keep_their_year_and_are_shared():
    a, b = tr.resampled_seasons(64, 5), tr.resampled_seasons(64, 5)
    np.testing.assert_array_equal(a, b)
    x, lat, lon, w, _ = _region(0.6, m=8)
    r = tr.region_trend(x, lat, lon, w, T, a, TXX)
    direct = tr.region_trend(x[a[2]], lat, lon, w, T[a[2]], a[:1], TXX)
    np.testing.assert_allclose(r.draws[2], direct.estimate)


def test_residuals_are_standard_gumbel_under_the_model():
    t = tr.season_time(np.arange(1500))
    x, lat, lon, w, _ = _region(0.5, m=6, t=t)
    r = tr.region_trend(x, lat, lon, w, t, tr.resampled_seasons(1500, 1), TXX)
    z = r.residuals
    assert z.mean() == pytest.approx(np.euler_gamma, abs=0.06)
    assert z[:500].mean() == pytest.approx(z[-500:].mean(), abs=0.15)


def test_at_most_one_hundred_cells_are_fitted():
    x, lat, lon, w, _ = _region(0.0, m=400)
    r = tr.region_trend(x, lat, lon, w, T, tr.resampled_seasons(64, 1), CDD)
    assert 30 <= r.residuals.shape[1] <= tr.MAX_CELLS
