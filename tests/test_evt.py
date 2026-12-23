"""Tests for src/models/evt.py (Phase 05, Step 02). Synthetic data only."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from scipy import integrate, optimize, stats  # noqa: E402

from src.models import evt  # noqa: E402

XIS = [-0.4, -0.1, 0.0, 0.1, 0.3]


def _gev(xi, size, seed=0, loc=10.0, scale=2.0):
    # scipy's shape has the opposite sign to xi
    return stats.genextreme.rvs(-xi, loc, scale, size=size, random_state=seed)


@pytest.mark.parametrize("xi", XIS)
def test_cdf_and_quantile_match_scipy(xi):
    d = stats.genextreme(-xi, 10.0, 2.0)
    p = np.array([0.01, 0.5, 0.9, 0.98])
    np.testing.assert_allclose(evt.gev_quantile(p, 10.0, 2.0, xi), d.ppf(p))
    x = d.ppf(p)
    np.testing.assert_allclose(evt.gev_cdf(x, 10.0, 2.0, xi), p)


def test_return_level_and_period_are_inverse():
    level = evt.return_level(20, 30.0, 1.5, -0.2)
    assert evt.return_period(level, 30.0, 1.5, -0.2) == pytest.approx(20)
    # above the upper bound loc - scale / xi
    assert np.isinf(evt.return_period(30.0 + 1.5 / 0.2 + 1, 30.0, 1.5, -0.2))


def test_sample_lmoments_known_values():
    # 1..4: b0 = 2.5, b1 = 5/3, b2 = 1.25 -> l2 = 5/6, l3 = 0
    lm = evt.sample_lmoments(np.array([3.0, 1.0, 4.0, 2.0]))
    assert (float(lm.l1), float(lm.l2)) == pytest.approx((2.5, 5 / 6))
    assert float(lm.t3) == pytest.approx(0.0, abs=1e-12)


def test_sample_lmoments_ignores_missing_blocks_per_cell():
    a = _gev(0.1, (60, 3))
    b = a.copy()
    b[[5, 20, 41], 1] = np.nan
    lm = evt.sample_lmoments(b)
    ref = evt.sample_lmoments(np.delete(a[:, 1], [5, 20, 41]))
    assert lm.n.tolist() == [60, 57, 60]
    np.testing.assert_allclose([lm.l1[1], lm.l2[1], lm.t3[1]], ref[:3])


def test_constant_and_short_series_give_nan():
    x = np.column_stack([np.full(60, 7.3), np.r_[1.0, 2.0, np.full(58, np.nan)]])
    lm = evt.sample_lmoments(x)
    assert np.isnan(lm.t3).all()
    assert np.isnan(evt.ppcc(x, 0.0)[0])


@pytest.mark.parametrize("xi", XIS)
def test_population_lmoments_recover_parameters(xi):
    """Theoretical L-moments (by integration) must map back to the parameters."""
    q = stats.genextreme(-xi, 10.0, 2.0).ppf

    def beta(r):
        return integrate.quad(lambda u: q(u) * u**r, 0, 1, limit=200)[0]

    b0, b1, b2 = beta(0), beta(1), beta(2)
    l2, l3 = 2 * b1 - b0, 6 * b2 - 6 * b1 + b0
    xi_hat = evt.xi_from_t3(l3 / l2)
    loc, scale = evt.gev_from_lmoments(b0, l2, xi_hat)
    assert float(xi_hat) == pytest.approx(xi, abs=1e-4)
    assert (float(loc), float(scale)) == pytest.approx((10.0, 2.0), rel=1e-3)


def test_ppcc_matches_direct_correlation_and_ignores_loc_scale():
    x = _gev(0.1, 50)
    p = (np.arange(1, 51) - 0.44) / 50.12
    r = np.corrcoef(np.sort(x), stats.genextreme(-0.1).ppf(p))[0, 1]
    assert float(evt.ppcc(x, 0.1)) == pytest.approx(r)
    assert float(evt.ppcc(3 * x - 7, 0.1)) == pytest.approx(r)


def test_ppcc_critical_value_has_the_stated_size():
    crit = np.interp(-0.2, evt.PPCC_XI_GRID, evt.ppcc_critical_values(64))
    x = _gev(-0.2, (64, 4000), seed=9)
    r = evt.ppcc(x, evt.xi_from_t3(evt.sample_lmoments(x).t3))
    assert (r < crit).mean() == pytest.approx(0.05, abs=0.02)


def test_ppcc_rejects_a_bimodal_series():
    rng = np.random.default_rng(1)
    x = np.where(rng.random((64, 300)) < 0.5, 0.0, 10.0) + rng.normal(size=(64, 300))
    xi = evt.xi_from_t3(evt.sample_lmoments(x).t3)
    crit = np.interp(xi, evt.PPCC_XI_GRID, evt.ppcc_critical_values(64))
    assert (evt.ppcc(x, xi) < crit).mean() > 0.9


def test_thin_cells_is_even_and_capped():
    g = np.arange(0, 2, 0.05)
    lat, lon = (a.ravel() for a in np.meshgrid(-35 + g, 145 + g, indexing="ij"))
    idx = evt.thin_cells(lat, lon, 20)
    assert 9 <= idx.size <= 20 and np.unique(idx).size == idx.size
    assert np.ptp(lat[idx]) > 1.0 and np.ptp(lon[idx]) > 1.0
    assert evt.thin_cells(lat[:5], lon[:5], 20).tolist() == [0, 1, 2, 3, 4]


def _correlated_gev(xi, rho, n, m, rng):
    z = np.sqrt(rho) * rng.standard_normal((n, 1))
    z = z + np.sqrt(1 - rho) * rng.standard_normal((n, m))
    return evt.gev_quantile(stats.norm.cdf(z), 0.0, 1.0, xi)


def test_homogeneity_null_and_alternative():
    rng = np.random.default_rng(3)
    same = [
        evt.shape_homogeneity(_correlated_gev(-0.1, 0.8, 64, 15, rng), n_sim=200)
        for _ in range(30)
    ]
    # Under dependence the independent null expects too much spread.
    assert np.mean([h.h_indep for h in same]) < -1
    assert abs(np.mean([h.h_dep for h in same])) < 0.7
    assert np.mean([h.h_dep > 2 for h in same]) <= 0.2

    mixed = np.r_[np.full(8, -0.5), np.full(7, 0.4)]
    h = evt.shape_homogeneity(_correlated_gev(mixed, 0.8, 64, 15, rng), n_sim=200)
    assert h.h_dep > 2


def test_nll_matches_scipy_and_gradient_is_exact():
    x = _gev(0.1, 200)
    t = np.linspace(-1, 1, 200)
    z = np.column_stack([np.ones(200), t])
    for xi in (-0.05, 0.0, 0.2):  # all of x inside the support
        theta = np.array([10.0, 0.3, 0.9, -0.1, xi])
        f, g = evt.gev_nll(theta, x, z, z)
        ref = -stats.genextreme.logpdf(x, -xi, z @ theta[:2], np.exp(z @ theta[2:4]))
        assert f == pytest.approx(ref.mean())
        num = optimize.approx_fprime(theta, lambda q: evt.gev_nll(q, x, z, z)[0], 2e-5)
        np.testing.assert_allclose(g, num, atol=2e-4)


@pytest.mark.parametrize("xi", [-0.25, 0.0, 0.2])
def test_ml_fit_matches_scipy(xi):
    x = _gev(xi, 300, seed=4, loc=400.0, scale=30.0)
    fit = evt.fit_gev_ml(x)
    c, loc, scale = stats.genextreme.fit(x, -xi, loc=400, scale=30)
    assert fit.converged
    assert fit.nll <= -stats.genextreme.logpdf(x, c, loc, scale).sum() + 1e-3
    assert fit.xi == pytest.approx(-c, abs=0.01)
    assert fit.loc_coef[0] == pytest.approx(loc, abs=0.5)


def test_ml_fit_recovers_trends():
    n = 4000
    t = np.linspace(-1, 1, n)
    z = np.column_stack([np.ones(n), t])
    x = 30 + 1.5 * t + np.exp(0.5 + 0.2 * t) * _gev(-0.15, n, 5, 0.0, 1.0)
    fit = evt.fit_gev_ml(x, z, z)
    assert fit.converged
    np.testing.assert_allclose(fit.loc_coef, [30, 1.5], atol=0.15)
    np.testing.assert_allclose(fit.log_scale_coef, [0.5, 0.2], atol=0.08)
    assert fit.xi == pytest.approx(-0.15, abs=0.04)
    assert fit.nll < evt.fit_gev_ml(x).nll


def test_ml_fit_skips_missing_and_rejects_constant():
    x = _gev(0.1, 100)
    y = np.r_[x, np.nan, np.nan]
    assert evt.fit_gev_ml(y).nll == pytest.approx(evt.fit_gev_ml(x).nll)
    with pytest.raises(ValueError):
        evt.fit_gev_ml(np.ones(50))


def test_ml_fit_without_a_maximum_is_not_reported_as_converged():
    """Short, strongly bounded samples can slide to xi < -1, where there is none."""
    fits = [evt.fit_gev_ml(_gev(-0.6, 40, seed)) for seed in range(300)]
    good = [f for f in fits if f.converged]
    assert 0.8 < len(good) / 300 < 1.0
    assert min(f.xi for f in good) > evt.XI_MIN
