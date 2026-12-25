"""Tests for src/models/yield_tail.py (Phase 06, Step 04). Synthetic data only."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import statsmodels.api as sm  # noqa: E402
from test_yield_model import panel  # noqa: E402

from src.models import season_bootstrap as sb  # noqa: E402
from src.models import yield_model as ym  # noqa: E402
from src.models import yield_tail as yt  # noqa: E402


def data(n=400, seed=0):
    rng = np.random.default_rng(seed)
    x = np.column_stack([np.ones(n), rng.standard_normal((n, 2))])
    y = x @ [1.0, 0.5, -0.2] + (1 + 0.5 * (x[:, 1] > 0)) * rng.standard_normal(n)
    return x, y


@pytest.mark.parametrize("tau", [0.1, 0.5, 0.9])
def test_quantile_fit_agrees_with_statsmodels(tau):
    x, y = data()
    ref = sm.QuantReg(y, x).fit(q=tau, max_iter=5000, p_tol=1e-9).params
    mine = yt.quantile_fit(x, y, tau, np.ones(y.size))
    np.testing.assert_allclose(mine, ref, atol=2e-3)

    def loss(b):
        u = y - x @ b
        return np.sum(u * (tau - (u < 0)))

    assert loss(mine) <= loss(ref) + 1e-9


def test_quantile_weights_equal_repeated_rows():
    x, y = data(120)
    w = np.random.default_rng(1).integers(0, 4, y.size)
    rows = np.repeat(np.arange(y.size), w)
    a = yt.quantile_fit(x, y, 0.25, w.astype(float))
    b = yt.quantile_fit(x[rows], y[rows], 0.25, np.ones(rows.size))
    np.testing.assert_allclose(a, b, atol=1e-8)


def test_quantiles_separate_when_heat_acts_on_the_lower_tail():
    p = panel(noise=0.0)
    rng = np.random.default_rng(3)
    heat = p[ym.HEAT] / p[ym.HEAT].mean()
    p["log_yield"] += 0.15 * heat * np.minimum(rng.standard_normal(len(p)), 0)
    d = ym.design(p, ym.MAIN)
    b = yt.quantile_coefficients(d, d.weights)
    assert b.shape == (5, 3)
    assert b[0, 2] < b[2, 2] < 0


def test_poor_seasons_are_a_fifth_of_each_region():
    p = panel(noise=0.3)
    d = ym.design(p, ym.MAIN)
    region = p["aagis_code"].to_numpy()[d.rows]
    poor = yt.poor_seasons(d, region)
    share = pd.Series(poor).groupby(region).mean()
    np.testing.assert_allclose(share, 0.2, atol=0.01)


def test_logistic_agrees_with_statsmodels():
    x, _ = data()
    rng = np.random.default_rng(2)
    y = (rng.random(len(x)) < 1 / (1 + np.exp(-(x @ [-1.3, -0.8, 0.4])))).astype(float)
    w = rng.integers(0, 3, y.size).astype(float)
    ref = sm.GLM(y, x, family=sm.families.Binomial(), freq_weights=w).fit(tol=1e-12)
    np.testing.assert_allclose(yt.logistic_fit(x, y, w), ref.params, atol=1e-6)


def test_interaction_is_recovered():
    p = yt.add_interaction(panel())
    p["log_yield"] += 0.02 * p[yt.INTERACTION]
    spec = ym.MAIN._replace(predictors=(*ym.MAIN.predictors, yt.INTERACTION))
    b = ym.fit(p, spec)
    assert b[yt.INTERACTION] == pytest.approx(0.02)
    centred = p.groupby("aagis_code")[ym.HEAT].transform("mean")
    first = p.iloc[0]
    spi = p.loc[p["aagis_code"] == first["aagis_code"], "spi12_oct"].mean()
    assert first[yt.INTERACTION] == pytest.approx(
        (first[ym.HEAT] - centred.iloc[0]) * (first["spi12_oct"] - spi)
    )


def test_bands_join_and_refuse_gaps():
    p = panel()
    w = p[["aagis_code", "season_year"]].copy()
    for i, t in enumerate(ym.BAND_THRESHOLDS):
        w[f"warm_gt{t}"] = 30.0 - 5 * i
    out = yt.add_bands(p, w)
    assert len(out) == len(p) and (out["band_24_26"] == 5).all()
    with pytest.raises(ValueError):
        yt.add_bands(p, w.iloc[1:])


def test_p_values_and_holm():
    d = np.random.default_rng(0).normal(0, 1, 4000)
    assert yt.p_from_draws(d) > 0.9
    assert yt.p_from_draws(d + 1.96) == pytest.approx(0.05, abs=0.015)
    assert yt.p_from_draws(np.ones(999)) == pytest.approx(0.002)
    adjusted = yt.holm({"a": 0.04, "b": 0.01, "c": 0.03})
    assert adjusted == pytest.approx({"a": 0.06, "b": 0.03, "c": 0.06})


def test_summary_takes_the_wider_interval_and_larger_p():
    rng = np.random.default_rng(1)
    narrow, broad = rng.normal(1, 0.2, 2000), rng.normal(1, 1.0, 2000)
    s = yt.summary(1.0, {"season": narrow, "block2": broad})
    lo, hi = sb.percentile_interval(broad)
    assert (s["low"], s["high"]) == (lo, hi) and s["p"] == yt.p_from_draws(broad)
