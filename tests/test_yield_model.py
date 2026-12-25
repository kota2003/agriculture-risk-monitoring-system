"""Tests for src/models/yield_model.py and season_bootstrap.py (Phase 06, Step 02).

Synthetic panels only; no yield data are read.
"""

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

from src.models import season_bootstrap as sb  # noqa: E402
from src.models import yield_model as ym  # noqa: E402

BETA = {"spi12_oct": 0.15, "spi3_oct": 0.08, ym.HEAT: -0.03}
REGIONS = [f"r{i}" for i in range(8)]


def features(seed=0) -> pd.DataFrame:
    """Region-season table with the columns of the feature panel."""
    rng = np.random.default_rng(seed)
    years = np.arange(1988, 2025)
    shared = rng.standard_normal(years.size)
    out = []
    for i, code in enumerate(REGIONS):
        spi12 = 0.7 * shared + 0.7 * rng.standard_normal(years.size)
        spi3 = 0.6 * spi12 + 0.8 * rng.standard_normal(years.size)
        hot = np.clip(6 + i - 2 * spi3 + rng.normal(0, 2, years.size), 0, None)
        out.append(
            pd.DataFrame(
                {
                    "aagis_code": code,
                    "season_year": years,
                    "spi12_oct": spi12,
                    "spi3_oct": spi3,
                    ym.HEAT: hot,
                    "hot_days_gt32_sep_oct": 0.6 * hot,
                    "hot_days_gt34_sep_oct": 0.3 * hot,
                    "ann_rain": 400 + 80 * spi12,
                    "spei3_sep": spi3 + rng.normal(0, 0.2, years.size),
                    "gdd_apr_oct": 2500 + 40 * rng.standard_normal(years.size),
                }
            )
        )
    return pd.concat(out).set_index(["aagis_code", "season_year"])


def panel(noise=0.0, seed=0, outcome="log") -> pd.DataFrame:
    rng = np.random.default_rng(seed + 100)
    f = features(seed)
    y = f.reset_index()
    y = y[y["season_year"].between(1989, 2023)]
    i = y["aagis_code"].str[1:].astype(int)
    eta = 0.3 + 0.1 * i + (0.005 + 0.002 * i) * (y["season_year"] - 2006)
    eta = eta + sum(b * y[c] for c, b in BETA.items())
    e = noise * rng.standard_normal(len(y))
    level = np.exp(eta + e) if outcome == "log" else np.exp(eta) * (1 + e)
    yields = y[["aagis_code", "season_year"]].assign(
        yield_t_ha=level, production_rse=10.0 + i
    )
    return ym.build_panel(yields, f)


# --- panel ------------------------------------------------------------------


def test_lead_and_lag_stand_beside_the_right_season():
    f = ym.add_predictors(features())
    one = f.loc["r3"]
    assert one.loc[2000, "lead_spi12_oct"] == one.loc[2001, "spi12_oct"]
    assert one.loc[2000, f"lead_{ym.HEAT}"] == one.loc[2001, ym.HEAT]
    assert one.loc[2000, "lag_spi12_oct"] == one.loc[1999, "spi12_oct"]
    assert np.isnan(one.loc[2024, "lead_spi12_oct"])
    assert np.isnan(one.loc[1988, "lag_spi12_oct"])


def test_piecewise_terms_add_up_to_a_line_with_changing_slope():
    x = pd.Series([-2.0, -1.0, -0.5, 0.0, 1.0], name="z")
    b = ym.piecewise(x)
    assert list(b.columns) == ["z", "z_over-1", "z_over0"]
    y = b.to_numpy() @ [3.0, -1.0, -2.0]  # slopes 3, 2, 0
    np.testing.assert_allclose(np.diff(y) / np.diff(x), [3, 2, 2, 0])


def test_bands_partition_the_warm_days():
    c = pd.DataFrame(
        {f"warm_gt{t}": [v] for t, v in zip(ym.BAND_THRESHOLDS, (30, 22, 15, 9, 4, 1))}
    )
    b = ym.warm_day_bands(c)
    assert list(b.columns)[0] == "band_24_26" and list(b.columns)[-1] == "band_34_up"
    np.testing.assert_allclose(b.iloc[0], [8, 7, 6, 5, 3, 1])
    assert b.iloc[0].sum() == 30


def test_panel_drops_short_regions_and_keeps_zero_yields():
    f = features()
    y = f.reset_index()[["aagis_code", "season_year"]]
    y = y[y["season_year"].between(1989, 2023)]
    y = y[(y["aagis_code"] != "r0") | (y["season_year"] > 2004)]  # 19 seasons
    y = y.assign(yield_t_ha=2.0, production_rse=10.0)
    y.loc[(y["aagis_code"] == "r1") & (y["season_year"] == 2002), "yield_t_ha"] = 0
    p = ym.build_panel(y, f)
    assert "r0" not in set(p["aagis_code"])
    assert len(p) == 7 * 35 and p["log_yield"].isna().sum() == 1
    assert ym.design(p, ym.MAIN).y.size == 7 * 35 - 1
    assert ym.design(p, ym.CHECKS["C6"]).y.size == 7 * 35


# --- estimation -------------------------------------------------------------


@pytest.mark.parametrize("effects", ["trend", "quadratic"])
def test_exact_recovery_without_noise(effects):
    b = ym.fit(panel(), ym.MAIN._replace(effects=effects))
    np.testing.assert_allclose(b, list(BETA.values()), atol=1e-9)


@pytest.mark.parametrize("name", ["M1", "C1", "C2", "C3", "C4", "C8", "C13"])
def test_linear_fits_agree_with_statsmodels(name):
    p = panel(noise=0.3)
    spec = ym.MAIN if name == "M1" else ym.CHECKS[name]
    d = ym.design(p, spec)
    ref = sm.WLS(d.y, np.hstack([d.nuisance, d.x]), weights=d.weights).fit()
    np.testing.assert_allclose(
        ym.fit(p, spec), ref.params[d.nuisance.shape[1] :], rtol=1e-6, atol=1e-9
    )


def test_poisson_agrees_with_statsmodels_and_takes_zeros():
    p = panel(noise=0.2, outcome="level")
    p.loc[5, "yield_t_ha"] = 0.0
    d = ym.design(p, ym.CHECKS["C6"])
    ref = sm.GLM(d.y, np.hstack([d.nuisance, d.x]), family=sm.families.Poisson()).fit(
        tol=1e-12
    )
    np.testing.assert_allclose(
        ym.fit(p, ym.CHECKS["C6"]), ref.params[d.nuisance.shape[1] :], atol=1e-6
    )


def test_every_check_can_be_fitted():
    p = panel(noise=0.2)
    for spec in (*ym.CHECKS.values(), ym.PLACEBO, ym.MAIN):
        b = ym.fit(p, spec)
        assert np.isfinite(b).all() and spec.heat in b.index
    assert set(ym.CHECKS) == {f"C{i}" for i in range(1, 16)}


def test_counts_as_weights_equal_repeated_rows():
    p = panel(noise=0.3)
    counts = sb.season_draws(3, seed=1)
    boot = ym.bootstrap(p, ym.MAIN, counts)
    d = ym.design(p, ym.MAIN)
    for b, c in zip(boot, counts):
        rows = np.repeat(np.arange(d.y.size), c[d.season].astype(int))
        ref = sm.OLS(d.y[rows], np.hstack([d.nuisance, d.x])[rows]).fit()
        np.testing.assert_allclose(b, ref.params[d.nuisance.shape[1] :], rtol=1e-6)


def test_placebo_is_near_zero_and_misalignment_is_seen():
    p = panel(noise=0.1)
    lead = ym.fit(p, ym.PLACEBO)[ym.PLACEBO.heat]
    assert abs(lead) < 0.015 < abs(ym.fit(p, ym.MAIN)[ym.HEAT])


# --- seasons ----------------------------------------------------------------


def test_draws_have_the_right_size_and_blocks_are_consecutive():
    for block in (1, 2):
        c = sb.season_draws(4000, block)
        assert (c.sum(axis=1) == 35).all()
        np.testing.assert_allclose(c.mean(axis=0), 1, atol=0.08)
    pairs = sb.season_draws(4000, 2) - 1
    single = sb.season_draws(4000, 1) - 1
    assert (pairs[:, 1:] * pairs[:, :-1]).mean() > 0.3
    assert abs((single[:, 1:] * single[:, :-1]).mean()) < 0.1


def test_clustered_se_agrees_with_statsmodels():
    p = panel(noise=0.3)
    d = ym.design(p, ym.MAIN)
    ones = np.ones(d.y.size)
    _, se = sb._studentise(
        d.nuisance, d.x, d.y[:, None], d.season, ones, np.ones(35), 2
    )
    ref = sm.OLS(d.y, np.hstack([d.nuisance, d.x])).fit(
        cov_type="cluster",
        cov_kwds={"groups": d.season, "use_correction": False},
    )
    assert se[0] == pytest.approx(ref.bse[-1] * np.sqrt(35 / 34), rel=1e-6)


def test_studentised_draws_agree_with_repeated_clusters():
    """A season drawn twice counts as two clusters."""
    p = panel(noise=0.3)
    d = ym.design(p, ym.MAIN)
    c = sb.season_draws(1, seed=5)[0]
    b, se = sb._studentise(d.nuisance, d.x, d.y[:, None], d.season, c[d.season], c, 2)
    rows, group = [], []
    for s in np.flatnonzero(c):
        for k in range(int(c[s])):
            i = np.flatnonzero(d.season == s)
            rows.append(i)
            group.append(np.full(i.size, 100 * s + k))
    rows, group = np.concatenate(rows), np.concatenate(group)
    ref = sm.OLS(d.y[rows], np.hstack([d.nuisance, d.x])[rows]).fit(
        cov_type="cluster", cov_kwds={"groups": group, "use_correction": False}
    )
    assert b[0] == pytest.approx(ref.params[-1], rel=1e-6)
    assert se[0] == pytest.approx(ref.bse[-1] * np.sqrt(35 / 34), rel=1e-6)


def test_intervals_agree_with_the_plain_bootstrap():
    p = panel(noise=0.3)
    d = ym.design(p, ym.MAIN)
    counts = sb.season_draws(200)
    out = sb.intervals(d.nuisance, d.x, d.y[:, None], d.season, counts, 2)
    np.testing.assert_allclose(
        out["draws"][:, 0], ym.bootstrap(p, ym.MAIN, counts)[:, 2], rtol=1e-6
    )
    for kind in ("percentile", "studentised"):
        lo, hi = out[kind][:, 0]
        assert lo < out["estimate"][0] < hi


def test_wider_picks_one_whole_interval():
    a = np.array([[0.0, 0.0], [1.0, 5.0]])
    b = np.array([[-3.0, 1.0], [0.0, 2.0]])
    np.testing.assert_array_equal(sb.wider(a, b), [[-3, 0], [0, 5]])


@pytest.mark.parametrize("scenario", list(sb.ERROR_SCENARIOS))
def test_synthetic_errors_have_the_stated_structure(scenario):
    rng = np.random.default_rng(0)
    season = np.repeat(np.arange(35), 6)
    e = sb.synthetic_errors(scenario, season, 35, np.zeros(210), 4000, rng)
    assert abs(e.mean()) < 0.02 and e.var() == pytest.approx(1, abs=0.05)
    within = (e[0] * e[1]).mean()  # two regions, one season
    assert within == pytest.approx(0 if scenario == "independent" else 0.5, abs=0.08)
    serial = (e[0] * e[6]).mean()  # two seasons
    assert serial == pytest.approx(0.2 if scenario == "serial" else 0, abs=0.06)
    if scenario == "skewed":
        assert (e**3).mean() < -0.5


# --- parts of the record ----------------------------------------------------


def test_left_out_season_is_predicted_without_its_own_data():
    p = panel(noise=0.1)
    before = ym.predict_left_out(p, ym.MAIN)
    changed = p.copy()
    hit = changed["season_year"] == 2006
    changed.loc[hit, "log_yield"] += 5
    after = ym.predict_left_out(changed, ym.MAIN)
    np.testing.assert_allclose(after[hit], before[hit] + 5)
    clean = ym.predict_left_out(panel(), ym.MAIN)
    np.testing.assert_allclose(clean, 0, atol=1e-8)
    with pytest.raises(ValueError):
        ym.predict_left_out(p, ym.CHECKS["C1"])


def test_leave_out_and_halves():
    p = panel(noise=0.05)
    regions = ym.leave_out_estimates(p, ym.MAIN, "aagis_code")
    seasons = ym.leave_out_estimates(p, ym.MAIN, "season_year")
    halves = ym.half_estimates(p, ym.MAIN)
    assert (
        len(regions) == 8
        and len(seasons) == 35
        and list(halves.index)
        == [
            "first",
            "second",
        ]
    )
    for s in (regions, seasons, halves):
        assert (s < 0).all()


def test_sign_flip():
    rng = np.random.default_rng(0)
    assert ym.sign_flip_p(rng.normal(1.0, 1, 35)) < 0.001
    p = [ym.sign_flip_p(rng.normal(0, 1, 35), n=400) for _ in range(300)]
    assert np.mean(np.array(p) < 0.05) == pytest.approx(0.05, abs=0.035)
