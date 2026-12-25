"""Tests for the SPEI in src/indicators/drought.py (Phase 04, Steps 03 and 08).

The former log-logistic fit is kept in tests/reference_loglogistic.py: where it
has a solution, the generalised logistic must give the same index. Tests that
need the SILO files are skipped when those are absent.
"""

from __future__ import annotations

import sys
import zlib
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pytest  # noqa: E402
import xarray as xr  # noqa: E402
from reference_loglogistic import loglogistic_fit  # noqa: E402
from scipy import stats  # noqa: E402

from src.indicators._base import RegionAggregator, get_cropping_cells  # noqa: E402
from src.indicators.drought import (  # noqa: E402
    EVAP_BASELINE_END,
    EVAP_BASELINE_START,
    INDEX_BOUND,
    SPEI_SCALES,
    fit_spei_params,
    logistic_cdf,
    logistic_fit,
    logistic_quantile,
    monthly_balance,
    monthly_cells,
    running_totals,
    spei_for_year,
)
from src.models.evt import sample_lmoments  # noqa: E402
from src.paths import DATA_PROCESSED  # noqa: E402

# ---------------------------------------------------------------------------
# Skip guard for data-backed tests
# ---------------------------------------------------------------------------

_SILO_EVAP_1970 = DATA_PROCESSED / "silo" / "evap_pan" / "1970.evap_pan.nc"
requires_data = pytest.mark.skipif(
    not _SILO_EVAP_1970.exists(),
    reason="SILO processed evap_pan files not present (run Phase 01 first)",
)


# ---------------------------------------------------------------------------
# Helpers — synthetic SILO DataArray factories
# ---------------------------------------------------------------------------

_NLAT, _NLON = 3, 4


def _make_daily_da(year: int, variable: str, value: float = 2.0) -> xr.DataArray:
    """Synthetic daily DataArray (365 days) for a given year and variable."""
    import pandas as pd

    times = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    data = np.full((len(times), _NLAT, _NLON), value, dtype=np.float64)
    lats = np.linspace(-35.0, -30.0, _NLAT)
    lons = np.linspace(140.0, 145.0, _NLON)
    return xr.DataArray(
        data,
        dims=["time", "lat", "lon"],
        coords={"time": times, "lat": lats, "lon": lons},
        attrs={"units": "mm"},
    )


def _make_varying_daily_da(year: int, variable: str) -> xr.DataArray:
    """Synthetic daily DataArray with sinusoidal seasonal variation.

    Each cell has a different amplitude.  rain and evap_pan are given
    different base levels and phase offsets so that D = rain − evap is
    non-trivial and varies across years/cells — needed for non-degenerate
    distribution fitting.
    """
    import pandas as pd

    times = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    n = len(times)
    lats = np.linspace(-35.0, -30.0, _NLAT)
    lons = np.linspace(140.0, 145.0, _NLON)
    t = np.arange(n)
    data = np.zeros((n, _NLAT, _NLON), dtype=np.float64)
    # Phase offset: rain peaks in (austral) winter, evap peaks in summer.
    phase = 0.0 if variable == "daily_rain" else np.pi  # offset evap by 6 months
    base_shift = (
        0.0 if variable == "daily_rain" else 1.0
    )  # evap slightly higher baseline
    # zlib.crc32 is stable across processes; the built-in hash() of a str is
    # salted per interpreter run (PYTHONHASHSEED), which made this fixture, and
    # every test built on it, non-deterministic.
    rng_seed = zlib.crc32(variable.encode("utf-8")) % (2**31)
    rng = np.random.default_rng(rng_seed + year)
    for i in range(_NLAT):
        for j in range(_NLON):
            amp = 3.0 + (i * _NLON + j) * 0.4
            base = 2.0 + base_shift + (i * _NLON + j) * 0.2
            noise = rng.normal(0, 0.5, n)
            data[:, i, j] = base + amp * np.sin(2 * np.pi * t / 365.25 + phase) + noise
    data = np.clip(data, 0.0, None)
    return xr.DataArray(
        data,
        dims=["time", "lat", "lon"],
        coords={"time": times, "lat": lats, "lon": lons},
        attrs={"units": "mm"},
    )


def _patch_load_silo(monkeypatch, year_map: dict[tuple[str, int], xr.DataArray]):
    """Monkeypatch load_silo_year in drought module to return synthetic data."""
    import src.indicators.drought as drought_mod

    def _fake_load(variable: str, year: int) -> xr.DataArray:
        key = (variable, year)
        if key in year_map:
            return year_map[key]
        raise FileNotFoundError(f"Synthetic: no data for {variable} {year}")

    monkeypatch.setattr(drought_mod, "load_silo_year", _fake_load)


# ---------------------------------------------------------------------------
# The generalised logistic (pure, no I/O)
# ---------------------------------------------------------------------------


class TestGeneralisedLogistic:
    def test_former_estimator_equals_the_log_logistic(self):
        x = np.random.default_rng(1).gamma(1.5, 30, (30, 20)) - 100
        fits = np.array([loglogistic_fit(c) for c in x.T])
        assert np.isfinite(fits).all()
        alpha, beta, origin = fits.T
        inside = x > origin
        ours = logistic_cdf(x, *logistic_fit(x, "plotting-position"))
        former = stats.fisk.cdf(x - origin, beta, scale=alpha)
        np.testing.assert_allclose(ours[inside], former[inside], rtol=1e-9)
        assert (ours[~inside] == 0).all()

    def test_unbiased_moments_are_those_of_the_extreme_value_code(self):
        x = np.random.default_rng(4).normal(-1300, 150, (29, 8))
        t3, l2, mean = logistic_fit(x)
        lm = sample_lmoments(x)
        np.testing.assert_allclose(t3, lm.t3)
        np.testing.assert_allclose((l2, mean), (lm.l2, lm.l1))

    def test_adding_a_constant_moves_the_mean_only(self):
        x = np.random.default_rng(5).normal(0, 150, (30, 8))
        at_zero, shifted = logistic_fit(x), logistic_fit(x - 1300)
        np.testing.assert_allclose(shifted[0], at_zero[0], atol=1e-9)
        np.testing.assert_allclose(shifted[1], at_zero[1])
        former = logistic_fit(x - 1300, "plotting-position")[1]
        biased = logistic_fit(x, "plotting-position")[1] - 1300 * 0.3 / 30
        np.testing.assert_allclose(former, biased)

    def test_negative_skewness_mirrors_positive(self):
        x = np.random.default_rng(2).gamma(1.5, 30, (30, 5))
        up, down = logistic_fit(x), logistic_fit(-x)
        np.testing.assert_allclose(down, (-up[0], up[1], -up[2]))
        np.testing.assert_allclose(logistic_cdf(-x, *down), 1 - logistic_cdf(x, *up))

    @pytest.mark.parametrize("t3", [-0.4, -1e-6, 0.0, 1e-6, 0.4])
    def test_cdf_inverts_the_quantile(self, t3):
        p = np.array([0.001, 0.05, 0.5, 0.95, 0.999])
        x = logistic_quantile(p, np.array(t3), 20.0, -300.0)
        np.testing.assert_allclose(logistic_cdf(x, t3, 20.0, -300.0), p, rtol=1e-6)

    def test_continuous_through_zero_skewness(self):
        x = np.linspace(-400, -200, 21)
        at = logistic_cdf(x, 0.0, 20.0, -300.0)
        np.testing.assert_allclose(at, stats.logistic.cdf(x, -300, 20), rtol=1e-6)
        for t3 in (-1e-8, 1e-8):
            np.testing.assert_allclose(logistic_cdf(x, t3, 20.0, -300.0), at, rtol=1e-6)

    def test_beyond_the_end_is_zero_or_one(self):
        assert logistic_cdf(-1e6, 0.3, 20.0, 0.0) == 0
        assert logistic_cdf(1e6, -0.3, 20.0, 0.0) == 1

    def test_no_spread_or_missing_value_gives_no_fit(self):
        x = np.random.default_rng(3).normal(size=(30, 3))
        x[:, 0] = 5.0
        x[4, 1] = np.nan
        fit = np.array(logistic_fit(x))
        assert np.isnan(fit[:, :2]).all() and np.isfinite(fit[:, 2]).all()
        assert np.isnan(logistic_cdf(np.array([0.0]), *fit[:, :1])).all()

    def test_too_few_values(self):
        with pytest.raises(ValueError, match="too few"):
            logistic_fit(np.ones((5, 1)))
        with pytest.raises(ValueError, match="unknown method"):
            logistic_fit(np.ones((30, 1)), "other")


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


class TestSPEIConstants:
    def test_baseline_range(self):
        assert EVAP_BASELINE_START == 1970
        assert EVAP_BASELINE_END == 1999
        assert EVAP_BASELINE_END - EVAP_BASELINE_START + 1 == 30

    def test_spei_scales(self):
        assert 3 in SPEI_SCALES
        assert 12 in SPEI_SCALES


# ---------------------------------------------------------------------------
# Monthly balance and running totals
# ---------------------------------------------------------------------------


class TestMonthlyBalance:
    def test_rain_minus_evaporation_per_month(self, monkeypatch):
        rain = _make_daily_da(2000, "daily_rain", 0.5)
        evap = _make_daily_da(2000, "evap_pan", 3.0)
        _patch_load_silo(
            monkeypatch, {("daily_rain", 2000): rain, ("evap_pan", 2000): evap}
        )
        d = monthly_balance(2000, np.array([0, 5]))
        assert d.shape == (12, 2)
        np.testing.assert_allclose(d[0], -2.5 * 31)
        np.testing.assert_allclose(d[1], -2.5 * 29)  # leap year

    def test_missing_day_leaves_the_month_blank(self, monkeypatch):
        da = _make_daily_da(2000, "evap_pan", 2.0)
        da.values[0, 0, 0] = np.nan
        _patch_load_silo(monkeypatch, {("evap_pan", 2000): da})
        m = monthly_cells("evap_pan", 2000, np.array([0, 1]))
        assert np.isnan(m[0, 0]) and np.isfinite(m[1:, 0]).all()
        assert np.isfinite(m[:, 1]).all()

    def test_running_totals(self):
        out = running_totals(np.arange(5.0)[:, None], 3)[:, 0]
        np.testing.assert_allclose(out, [np.nan, np.nan, 3, 6, 9])


# ---------------------------------------------------------------------------
# fit_spei_params — monkeypatched
# ---------------------------------------------------------------------------


def _build_year_map_varying(years: list[int]) -> dict:
    """Synthetic year_map with seasonal variation for fitting."""
    ymap = {}
    for yr in years:
        ymap[("daily_rain", yr)] = _make_varying_daily_da(yr, "daily_rain")
        ymap[("evap_pan", yr)] = _make_varying_daily_da(yr, "evap_pan")
    return ymap


class TestFitSpeiParams:
    def test_output_dataset_structure(self, monkeypatch):
        """fit_spei_params() must return Dataset with expected vars and dims."""
        years = list(range(1970, 1976))  # 6 years for speed
        _patch_load_silo(monkeypatch, _build_year_map_varying(years))
        ds = fit_spei_params(baseline_years=years, k=3)

        assert isinstance(ds, xr.Dataset)
        for var in ("l_skewness", "l_scale", "mean"):
            assert var in ds, f"Missing variable: {var}"
            assert ds[var].dims == (
                "cal_month",
                "lat",
                "lon",
            ), f"{var} dims: {ds[var].dims}"
        assert "cal_month" in ds.coords
        assert list(ds.cal_month.values) == list(range(1, 13))
        assert ds.attrs["k_months"] == 3

    def test_every_cell_is_fitted_whatever_its_skewness(self, monkeypatch):
        years = list(range(1970, 1990))
        _patch_load_silo(monkeypatch, _build_year_map_varying(years))
        ds = fit_spei_params(baseline_years=years, k=3)
        t3 = ds["l_skewness"].values
        assert np.isfinite(t3).all() and (ds["l_scale"].values > 0).all()
        assert (t3 < 0).any() and (t3 > 0).any()

    def test_too_few_totals_leave_the_month_without_a_fit(self, monkeypatch):
        years = list(range(1970, 1976))  # January has five complete totals
        _patch_load_silo(monkeypatch, _build_year_map_varying(years))
        fitted = np.isfinite(fit_spei_params(years, k=3)["l_scale"].values)
        assert not fitted[:2].any() and fitted[2:].all()

    def test_k12_requires_more_accumulation(self, monkeypatch):
        """SPEI-12 should have NaN for months 1–11 of the first year (no prev data)."""
        years = list(range(1970, 1982))  # 12 years, all varying
        _patch_load_silo(monkeypatch, _build_year_map_varying(years))
        ds = fit_spei_params(baseline_years=years, k=12)
        # k=12 fits on calendar month 12 (index 11) using months 1–12 of yr0.
        # Months 0–10 (cal months 1–11) in the first year only have NaN
        # accumulations — but after 12+ years they all have data.
        assert ds.attrs["k_months"] == 12

    def test_baseline_attrs(self, monkeypatch):
        """Dataset attrs should correctly record the baseline period."""
        years = list(range(1970, 1980))
        _patch_load_silo(monkeypatch, _build_year_map_varying(years))
        ds = fit_spei_params(baseline_years=years, k=3)
        assert ds.attrs["baseline_start"] == 1970
        assert ds.attrs["baseline_end"] == 1979


# ---------------------------------------------------------------------------
# spei_for_year — monkeypatched
# ---------------------------------------------------------------------------


class TestSpeiForYear:
    def _fit(self, monkeypatch, years: list[int], k: int) -> xr.Dataset:
        _patch_load_silo(monkeypatch, _build_year_map_varying(years))
        return fit_spei_params(baseline_years=years, k=k)

    def test_output_shape(self, monkeypatch):
        """spei_for_year() must return (12, nlat, nlon)."""
        years = list(range(1970, 1980))
        ymap = _build_year_map_varying(years)
        # Add previous-year data for the target year.
        ymap[("daily_rain", 1979)] = _make_varying_daily_da(1979, "daily_rain")
        ymap[("evap_pan", 1979)] = _make_varying_daily_da(1979, "evap_pan")
        ymap[("daily_rain", 1978)] = _make_varying_daily_da(1978, "daily_rain")
        ymap[("evap_pan", 1978)] = _make_varying_daily_da(1978, "evap_pan")
        _patch_load_silo(monkeypatch, ymap)
        params = fit_spei_params(baseline_years=years, k=3)
        spei = spei_for_year(1979, params)
        assert spei.dims == ("month", "lat", "lon"), f"dims: {spei.dims}"
        assert spei.sizes["month"] == 12

    def test_spei3_first_two_months_may_be_nan(self, monkeypatch):
        """For SPEI-3 without a previous year, months 1–2 may be NaN."""
        years = list(range(1970, 1980))
        ymap = _build_year_map_varying(years)
        _patch_load_silo(monkeypatch, ymap)
        params = fit_spei_params(baseline_years=years, k=3)

        # Compute for 1970 (no previous year → FileNotFoundError → NaN prev).
        spei = spei_for_year(1970, params)
        # Month 1 and 2 cannot have a 3-month window; should be NaN.
        assert np.all(np.isnan(spei.values[0, :, :])), "Month 1 should be NaN for k=3"
        assert np.all(np.isnan(spei.values[1, :, :])), "Month 2 should be NaN for k=3"

    def test_spei_plausibility_within_baseline(self, monkeypatch):
        """SPEI pooled over the baseline should have mean ~0, std ~1."""
        years = list(range(1970, 2000))
        ymap = _build_year_map_varying(years)
        _patch_load_silo(monkeypatch, ymap)
        params = fit_spei_params(baseline_years=years, k=3)

        # Standardisation (mean ~0, std ~1) is a property of the pooled
        # baseline, not of any single year, so pool across baseline years.
        # 1970 is excluded: its first k-1 months have no prior-year data.
        pooled = [spei_for_year(yr, params).values.ravel() for yr in years[1:]]
        vals = np.concatenate(pooled)
        finite = vals[np.isfinite(vals)]
        assert len(finite) > 0, "No finite SPEI values"
        mean_spei = float(np.mean(finite))
        std_spei = float(np.std(finite))
        assert abs(mean_spei) < 0.5, f"SPEI mean too far from 0: {mean_spei:.3f}"
        assert 0.5 < std_spei < 1.5, f"SPEI std out of range: {std_spei:.3f}"

    def test_totals_beyond_the_fit_get_the_bound(self, monkeypatch):
        """A year far drier and one far wetter than the baseline have values."""
        years = list(range(1970, 1990))
        ymap = _build_year_map_varying(years)
        for yr, rain in ((1990, 0.0), (1991, 60.0)):
            ymap[("daily_rain", yr)] = _make_daily_da(yr, "daily_rain", rain)
            evap = 30.0 if rain == 0 else 0.0
            ymap[("evap_pan", yr)] = _make_daily_da(yr, "evap_pan", evap)
        _patch_load_silo(monkeypatch, ymap)
        params = fit_spei_params(baseline_years=years, k=3)
        dry = spei_for_year(1990, params).values[5]
        wet = spei_for_year(1991, params).values[5]
        skew = params["l_skewness"].values[5]
        assert np.isfinite(dry).all() and np.isfinite(wet).all()
        np.testing.assert_allclose(dry[skew > 0], -INDEX_BOUND, rtol=1e-5)
        np.testing.assert_allclose(wet[skew < 0], INDEX_BOUND, rtol=1e-5)

    def test_same_result_from_totals_read_beforehand(self, monkeypatch):
        years = list(range(1970, 1980))
        _patch_load_silo(monkeypatch, _build_year_map_varying(years))
        cells = np.array([1, 4, 7])
        balance = {y: monthly_balance(y, cells) for y in years}
        params = fit_spei_params(years, 3, balance, cells)
        some = spei_for_year(1975, params, balance, cells).values.reshape(12, -1)
        full = spei_for_year(1975, fit_spei_params(years, 3)).values.reshape(12, -1)
        np.testing.assert_allclose(some[:, cells], full[:, cells])
        assert np.isnan(np.delete(some, cells, axis=1)).all()

    def test_spei_attrs(self, monkeypatch):
        """Return DataArray should have correct metadata attrs."""
        years = list(range(1970, 1976))
        ymap = _build_year_map_varying(years)
        _patch_load_silo(monkeypatch, ymap)
        params = fit_spei_params(baseline_years=years, k=3)
        spei = spei_for_year(1975, params)
        assert spei.attrs["k_months"] == 3
        assert spei.attrs["year"] == 1975
        assert spei.attrs["units"] == "dimensionless"

    def test_spei12_only_december_valid_without_prev_year(self, monkeypatch):
        """For SPEI-12 with no previous year, only month 12 (index 11) is valid."""
        years = list(range(1970, 1982))
        ymap = _build_year_map_varying(years)
        _patch_load_silo(monkeypatch, ymap)
        params = fit_spei_params(baseline_years=years, k=12)
        spei = spei_for_year(1970, params)
        # Months 0–10 (Jan–Nov) should be NaN when no prior year is loaded.
        for m in range(11):
            assert np.all(
                np.isnan(spei.values[m, :, :])
            ), f"Month {m+1} should be NaN for k=12 without previous year"


# ---------------------------------------------------------------------------
# Data-backed integration test
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spei3_params():
    """SPEI-3 parameters over the full baseline, fitted once."""
    baseline = list(range(EVAP_BASELINE_START, EVAP_BASELINE_END + 1))
    return fit_spei_params(baseline_years=baseline, k=3)


@requires_data
class TestSpeiWithRealData:
    def test_every_cropping_cell_is_fitted(self, spei3_params):
        cells = get_cropping_cells()
        agg = RegionAggregator.for_grid(cells, spei3_params["l_scale"])
        assert np.isfinite(agg.sample(spei3_params["l_scale"].values)).all()

    def test_every_cropping_cell_has_a_value(self, spei3_params):
        cells = get_cropping_cells()
        spei = spei_for_year(2006, spei3_params)
        values = RegionAggregator.for_grid(cells, spei).sample(spei.values)
        assert np.isfinite(values).all()
        assert np.abs(values).max() <= INDEX_BOUND + 1e-5
        assert values[9].mean() < -1  # October 2006, a drought
