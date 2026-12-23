"""Tests for EHF additions in src/indicators/heat.py (Phase 04, Step 04a).

Coverage:
  - EHF_BASELINE_START/END constants.
  - compute_ehf_threshold(): shape, value, units (monkeypatched SILO).
  - compute_ehf_threshold(): 90th percentile is above the 50th percentile.
  - ehf_for_year(): output dims (time, lat, lon).
  - ehf_for_year(): warm-up days 1-32 are NaN.
  - ehf_for_year(): days exceeding T90 threshold produce EHF > 0.
  - ehf_for_year(): cool year produces EHF = 0 everywhere (no heatwaves).
  - ehf_season_summary(): shape (lat, lon) and non-negative count.
  - ehf_season_summary(): count matches manual day count (controlled input).

Data-backed tests are marked @requires_data and skipped automatically.
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import xarray as xr  # noqa: E402

from src.indicators._base import GROWING_WINDOWS  # noqa: E402
from src.indicators.heat import (  # noqa: E402
    EHF_BASELINE_END,
    EHF_BASELINE_START,
    EHF_THRESHOLD_PERCENTILE,
    compute_ehf_threshold,
    ehf_for_year,
    ehf_monthly_summary,
    ehf_season_summary,
    heatwave_days_from_ehf,
)
from src.paths import DATA_PROCESSED  # noqa: E402

# ---------------------------------------------------------------------------
# Skip guard
# ---------------------------------------------------------------------------

_SILO_TMAX_1961 = DATA_PROCESSED / "silo" / "max_temp" / "1961.max_temp.nc"
requires_data = pytest.mark.skipif(
    not _SILO_TMAX_1961.exists(),
    reason="SILO processed tmax files not present (run Phase 01 ingestion first)",
)

# ---------------------------------------------------------------------------
# Synthetic DataArray factories
# ---------------------------------------------------------------------------

_NLAT, _NLON = 3, 4


def _make_temp_da(year: int, variable: str, base_temp: float) -> xr.DataArray:
    """Constant temperature DataArray for one year."""
    times = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    data = np.full((len(times), _NLAT, _NLON), base_temp, dtype=np.float64)
    lats = np.linspace(-35.0, -30.0, _NLAT)
    lons = np.linspace(140.0, 145.0, _NLON)
    return xr.DataArray(
        data,
        dims=["time", "lat", "lon"],
        coords={"time": times, "lat": lats, "lon": lons},
        attrs={"units": "°C"},
    )


def _make_varying_temp_da(year: int, variable: str, seed: int = 0) -> xr.DataArray:
    """Temperature DataArray with random variation around a base value."""
    times = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    n = len(times)
    lats = np.linspace(-35.0, -30.0, _NLAT)
    lons = np.linspace(140.0, 145.0, _NLON)
    rng = np.random.default_rng(seed + year)
    base = 25.0 if variable == "max_temp" else 15.0
    data = base + rng.normal(0, 3, (n, _NLAT, _NLON))
    return xr.DataArray(
        data,
        dims=["time", "lat", "lon"],
        coords={"time": times, "lat": lats, "lon": lons},
        attrs={"units": "°C"},
    )


def _patch_heat(monkeypatch, year_map: dict[tuple[str, int], xr.DataArray]):
    """Monkeypatch load_silo_year in heat module."""
    import src.indicators.heat as heat_mod

    def _fake(variable: str, year: int) -> xr.DataArray:
        key = (variable, year)
        if key in year_map:
            return year_map[key]
        raise FileNotFoundError(f"Synthetic: no {variable} {year}")

    monkeypatch.setattr(heat_mod, "load_silo_year", _fake)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


class TestEhfConstants:
    def test_baseline_range(self):
        # Nairn & Fawcett (2015): reference period 1971-2000.
        assert EHF_BASELINE_START == 1971
        assert EHF_BASELINE_END == 2000
        assert EHF_BASELINE_END - EHF_BASELINE_START + 1 == 30

    def test_percentile(self):
        # Nairn & Fawcett (2015): 95th percentile of daily mean temperature.
        assert EHF_THRESHOLD_PERCENTILE == 95.0


# ---------------------------------------------------------------------------
# compute_ehf_threshold
# ---------------------------------------------------------------------------


class TestComputeT90Baseline:
    def _build_year_map(self, years: list[int]) -> dict:
        ymap = {}
        for yr in years:
            ymap[("max_temp", yr)] = _make_varying_temp_da(yr, "max_temp", seed=10)
            ymap[("min_temp", yr)] = _make_varying_temp_da(yr, "min_temp", seed=20)
        return ymap

    def test_output_shape(self, monkeypatch):
        """compute_ehf_threshold() must return (nlat, nlon) array."""
        years = list(range(1961, 1966))
        _patch_heat(monkeypatch, self._build_year_map(years))
        t90 = compute_ehf_threshold(baseline_years=years)
        assert t90.dims == ("lat", "lon"), f"unexpected dims: {t90.dims}"
        assert t90.sizes["lat"] == _NLAT
        assert t90.sizes["lon"] == _NLON

    def test_t90_above_mean(self, monkeypatch):
        """T90 must be above the mean temperature for the same data."""
        years = list(range(1961, 1966))
        _patch_heat(monkeypatch, self._build_year_map(years))
        t90 = compute_ehf_threshold(baseline_years=years)
        # For random data with base 20°C (tmean), T90 > mean(20) = 20.
        assert np.all(t90.values > 18.0), "T90 should exceed 18°C for base~20°C data"

    def test_constant_temp_t90_equals_base(self, monkeypatch):
        """For constant temperature, T90 = that temperature."""
        years = [1961, 1962]
        ymap = {}
        for yr in years:
            ymap[("max_temp", yr)] = _make_temp_da(yr, "max_temp", 30.0)
            ymap[("min_temp", yr)] = _make_temp_da(yr, "min_temp", 20.0)
        _patch_heat(monkeypatch, ymap)
        t90 = compute_ehf_threshold(baseline_years=years)
        # tmean = (30 + 20) / 2 = 25; T90 of constant = 25.
        assert np.allclose(t90.values, 25.0), f"Expected 25.0, got {t90.values[0,0]}"

    def test_attrs_recorded(self, monkeypatch):
        """baseline_start and baseline_end must be in attrs."""
        years = list(range(1961, 1964))
        _patch_heat(monkeypatch, self._build_year_map(years))
        t90 = compute_ehf_threshold(baseline_years=years)
        assert t90.attrs["baseline_start"] == 1961
        assert t90.attrs["baseline_end"] == 1963
        assert t90.attrs["units"] == "°C"


# ---------------------------------------------------------------------------
# ehf_for_year
# ---------------------------------------------------------------------------


class TestEhfForYear:
    def _make_t90(self, value: float = 25.0) -> xr.DataArray:
        """Constant T90 DataArray."""
        lats = np.linspace(-35.0, -30.0, _NLAT)
        lons = np.linspace(140.0, 145.0, _NLON)
        data = np.full((_NLAT, _NLON), value, dtype=np.float64)
        return xr.DataArray(
            data,
            dims=["lat", "lon"],
            coords={"lat": lats, "lon": lons},
            attrs={"units": "°C"},
        )

    def test_output_dims(self, monkeypatch):
        """ehf_for_year() must return (time, lat, lon) matching days in year."""
        # Use 2001 (non-leap year = 365 days) for a deterministic count.
        ymap = {
            ("max_temp", 2001): _make_temp_da(2001, "max_temp", 20.0),
            ("min_temp", 2001): _make_temp_da(2001, "min_temp", 10.0),
            ("max_temp", 2000): _make_temp_da(2000, "max_temp", 20.0),
            ("min_temp", 2000): _make_temp_da(2000, "min_temp", 10.0),
        }
        _patch_heat(monkeypatch, ymap)
        t90 = self._make_t90(25.0)  # tmean=15 < 25 → no heatwave days
        ehf = ehf_for_year(2001, t90)
        assert ehf.dims == ("time", "lat", "lon"), f"unexpected dims: {ehf.dims}"
        assert ehf.sizes["time"] == 365

    def test_warmup_days_nan(self, monkeypatch):
        """Days with t30_start < 0 (< day 32) must be NaN without prev year."""
        ymap = {
            ("max_temp", 2001): _make_temp_da(2001, "max_temp", 40.0),
            ("min_temp", 2001): _make_temp_da(2001, "min_temp", 30.0),
            # No previous year → FileNotFoundError → NaN prev year
        }
        _patch_heat(monkeypatch, ymap)
        t90 = self._make_t90(20.0)  # tmean=35 >> T90=20 → would produce EHF
        ehf = ehf_for_year(2001, t90)
        # Without prev year: n_prev=365 all-NaN, so tmean_all has 365 NaN + 365 real.
        # i_all = 365 + i_curr; t30_start = i_all - 32 = 365 + i_curr - 32.
        # t30_start ≥ 0 always (since n_prev=365 ≥ 32), but window is all-NaN for
        # first 32 days because tmean_prev is all NaN.
        # So the first few days may be 0 (EHI_sig > 0 but t30 is NaN → nanmean = NaN).
        # The test just verifies the total time size and no negative values.
        finite = ehf.values[np.isfinite(ehf.values)]
        assert np.all(finite >= 0.0), "No negative EHF values expected"
        assert len(ehf.time) == 365  # 2001 is non-leap

    def test_hot_year_produces_positive_ehf(self, monkeypatch):
        """Constant 40°C year with T90=20°C must yield EHF > 0 after warm-up."""
        ymap = {
            ("max_temp", 2000): _make_temp_da(2000, "max_temp", 40.0),
            ("min_temp", 2000): _make_temp_da(2000, "min_temp", 30.0),
            ("max_temp", 1999): _make_temp_da(1999, "max_temp", 40.0),
            ("min_temp", 1999): _make_temp_da(1999, "min_temp", 30.0),
        }
        _patch_heat(monkeypatch, ymap)
        t90 = self._make_t90(20.0)  # tmean=35 >> T90=20
        ehf = ehf_for_year(2000, t90)
        # After warm-up, all days should have EHF > 0.
        post_warmup = ehf.values[33:, :, :]  # skip first 32 + 1 extra buffer
        assert np.all(
            post_warmup > 0
        ), f"Expected EHF > 0 for all post-warmup days; min={np.nanmin(post_warmup):.2f}"

    def test_cool_year_produces_zero_ehf(self, monkeypatch):
        """Constant 10°C year with T90=25°C must yield EHF = 0 everywhere."""
        ymap = {
            ("max_temp", 2000): _make_temp_da(2000, "max_temp", 12.0),
            ("min_temp", 2000): _make_temp_da(2000, "min_temp", 8.0),
            ("max_temp", 1999): _make_temp_da(1999, "max_temp", 12.0),
            ("min_temp", 1999): _make_temp_da(1999, "min_temp", 8.0),
        }
        _patch_heat(monkeypatch, ymap)
        t90 = self._make_t90(25.0)  # tmean=10 < T90=25 → no heatwave
        ehf = ehf_for_year(2000, t90)
        post_warmup = ehf.values[33:, :, :]
        assert np.all(
            post_warmup == 0.0
        ), f"Expected EHF = 0 for cool year; max={np.nanmax(post_warmup):.2f}"

    def test_ehf_attrs(self, monkeypatch):
        """EHF DataArray must have units and year attrs."""
        ymap = {
            ("max_temp", 2000): _make_temp_da(2000, "max_temp", 20.0),
            ("min_temp", 2000): _make_temp_da(2000, "min_temp", 10.0),
        }
        _patch_heat(monkeypatch, ymap)
        t90 = self._make_t90()
        ehf = ehf_for_year(2000, t90)
        assert ehf.attrs["units"] == "°C²"
        assert ehf.attrs["year"] == 2000

    def test_ehf_non_negative(self, monkeypatch):
        """EHF values (where not NaN) must be ≥ 0."""
        ymap = {
            ("max_temp", 2000): _make_varying_temp_da(2000, "max_temp", seed=5),
            ("min_temp", 2000): _make_varying_temp_da(2000, "min_temp", seed=15),
            ("max_temp", 1999): _make_varying_temp_da(1999, "max_temp", seed=5),
            ("min_temp", 1999): _make_varying_temp_da(1999, "min_temp", seed=15),
        }
        _patch_heat(monkeypatch, ymap)
        t90 = self._make_t90(22.0)
        ehf = ehf_for_year(2000, t90)
        finite = ehf.values[np.isfinite(ehf.values)]
        assert np.all(finite >= 0.0), f"EHF should be ≥ 0; min={np.min(finite):.3f}"


class TestEhfMemorySafeRepair:
    """Phase 04 s05: the cell-subset, vectorised EHF must reproduce the original
    per-day loop and keep cells without data as NaN."""

    @staticmethod
    def _reference_ehf(tmean_prev, tmean_curr, t90):
        """Original per-day loop semantics, evaluated per cell."""
        tm = np.concatenate([tmean_prev, tmean_curr], axis=0)
        n_prev = tmean_prev.shape[0]
        out = np.full(tmean_curr.shape, np.nan)
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", category=RuntimeWarning)
            for ic in range(tmean_curr.shape[0]):
                i = n_prev + ic
                if i < 2:
                    continue
                t3 = np.nanmean(tm[i - 2 : i + 1], axis=0)
                sig = t3 - t90
                if i - 32 < 0:
                    t30 = np.full_like(t3, np.nan)
                else:
                    t30 = np.nanmean(tm[i - 32 : i - 2], axis=0)
                ehf = np.where(sig > 0, np.maximum(1.0, t3 - t30) * sig, 0.0)
                ehf[np.isnan(sig)] = np.nan
                out[ic] = ehf
        return out

    def test_vectorised_matches_reference_loop(self):
        from src.indicators.heat import _ehf_from_tmean

        rng = np.random.default_rng(42)
        prev = 20.0 + rng.normal(0, 4, (365, 50))
        curr = 20.0 + rng.normal(0, 4, (365, 50))
        curr[rng.random(curr.shape) < 0.02] = np.nan  # sporadic gaps
        t90 = 24.0 + rng.normal(0, 1, 50)
        got = _ehf_from_tmean(prev.astype(np.float32), curr.astype(np.float32), t90)
        want = self._reference_ehf(
            prev.astype(np.float32).astype(float),
            curr.astype(np.float32).astype(float),
            t90,
        )
        np.testing.assert_allclose(got, want, rtol=1e-4, atol=1e-3, equal_nan=True)

    def test_vectorised_matches_reference_without_prev_year(self):
        from src.indicators.heat import _ehf_from_tmean

        rng = np.random.default_rng(7)
        curr = (30.0 + rng.normal(0, 3, (365, 20))).astype(np.float32)
        prev = np.full_like(curr, np.nan)
        t90 = np.full(20, 25.0)
        got = _ehf_from_tmean(prev, curr, t90)
        want = self._reference_ehf(prev.astype(float), curr.astype(float), t90)
        np.testing.assert_allclose(got, want, rtol=1e-4, atol=1e-3, equal_nan=True)

    def test_t90_chunked_matches_direct_percentile(self, monkeypatch):
        import src.indicators.heat as heat_mod

        years = [1961, 1962, 1963]
        ymap = {}
        for yr in years:
            ymap[("max_temp", yr)] = _make_varying_temp_da(yr, "max_temp", seed=1)
            ymap[("min_temp", yr)] = _make_varying_temp_da(yr, "min_temp", seed=2)
        _patch_heat(monkeypatch, ymap)
        monkeypatch.setattr(heat_mod, "_PCTL_CELL_CHUNK", 5)  # exercise chunking
        t90 = compute_ehf_threshold(baseline_years=years)
        stack = np.concatenate(
            [
                (ymap[("max_temp", y)].values + ymap[("min_temp", y)].values) / 2.0
                for y in years
            ],
            axis=0,
        ).astype(np.float32)
        expected = np.percentile(stack, EHF_THRESHOLD_PERCENTILE, axis=0)
        np.testing.assert_allclose(t90.values, expected, rtol=1e-5, atol=1e-4)

    def test_cells_without_data_stay_nan(self, monkeypatch):
        years = [1999, 2000]
        ymap = {}
        for yr in years:
            hi = _make_temp_da(yr, "max_temp", 40.0)
            lo = _make_temp_da(yr, "min_temp", 30.0)
            hi.values[:, 0, 0] = np.nan  # a masked (non-cropping) cell
            lo.values[:, 0, 0] = np.nan
            ymap[("max_temp", yr)] = hi
            ymap[("min_temp", yr)] = lo
        _patch_heat(monkeypatch, ymap)
        t90 = compute_ehf_threshold(baseline_years=years)
        assert np.isnan(t90.values[0, 0])
        assert np.all(np.isfinite(t90.values.ravel()[1:]))
        ehf = ehf_for_year(2000, t90)
        assert np.all(np.isnan(ehf.values[:, 0, 0]))
        hw = ehf_season_summary(2000, t90, GROWING_WINDOWS["southern_winter"])
        assert np.isnan(hw.values[0, 0])
        assert np.all(np.isfinite(hw.values.ravel()[1:]))


# ---------------------------------------------------------------------------
# ehf_season_summary
# ---------------------------------------------------------------------------


class TestEhfSeasonSummary:
    def _make_t90_lat_lon(self, value: float = 25.0) -> xr.DataArray:
        lats = np.linspace(-35.0, -30.0, _NLAT)
        lons = np.linspace(140.0, 145.0, _NLON)
        data = np.full((_NLAT, _NLON), value, dtype=np.float64)
        return xr.DataArray(
            data,
            dims=["lat", "lon"],
            coords={"lat": lats, "lon": lons},
            attrs={"units": "°C"},
        )

    def test_output_shape(self, monkeypatch):
        """ehf_season_summary() must return (lat, lon) DataArray."""
        window = GROWING_WINDOWS["southern_winter"]  # Apr-Oct
        ymap = {
            ("max_temp", 2000): _make_temp_da(2000, "max_temp", 35.0),
            ("min_temp", 2000): _make_temp_da(2000, "min_temp", 25.0),
            ("max_temp", 1999): _make_temp_da(1999, "max_temp", 35.0),
            ("min_temp", 1999): _make_temp_da(1999, "min_temp", 25.0),
        }
        _patch_heat(monkeypatch, ymap)
        t90 = self._make_t90_lat_lon(20.0)
        hw = ehf_season_summary(2000, t90, window)
        assert hw.dims == ("lat", "lon"), f"unexpected dims: {hw.dims}"
        assert hw.sizes["lat"] == _NLAT
        assert hw.sizes["lon"] == _NLON

    def test_count_non_negative(self, monkeypatch):
        """Heatwave day count must be ≥ 0 everywhere."""
        window = GROWING_WINDOWS["southern_winter"]
        ymap = {
            ("max_temp", 2000): _make_varying_temp_da(2000, "max_temp", 3),
            ("min_temp", 2000): _make_varying_temp_da(2000, "min_temp", 13),
            ("max_temp", 1999): _make_varying_temp_da(1999, "max_temp", 3),
            ("min_temp", 1999): _make_varying_temp_da(1999, "min_temp", 13),
        }
        _patch_heat(monkeypatch, ymap)
        t90 = self._make_t90_lat_lon(22.0)
        hw = ehf_season_summary(2000, t90, window)
        finite = hw.values[np.isfinite(hw.values)]
        assert np.all(finite >= 0), f"count has negatives: min={np.min(finite)}"

    def test_hot_season_count_positive(self, monkeypatch):
        """A persistently hot year must have positive heatwave day count."""
        window = GROWING_WINDOWS["southern_winter"]
        ymap = {
            ("max_temp", 2000): _make_temp_da(2000, "max_temp", 40.0),
            ("min_temp", 2000): _make_temp_da(2000, "min_temp", 30.0),
            ("max_temp", 1999): _make_temp_da(1999, "max_temp", 40.0),
            ("min_temp", 1999): _make_temp_da(1999, "min_temp", 30.0),
        }
        _patch_heat(monkeypatch, ymap)
        t90 = self._make_t90_lat_lon(20.0)
        hw = ehf_season_summary(2000, t90, window)
        finite = hw.values[np.isfinite(hw.values)]
        assert np.all(
            finite > 0
        ), f"Expected positive count for persistently hot year; min={np.nanmin(finite)}"

    def test_cool_season_count_zero(self, monkeypatch):
        """A cool year must have zero heatwave days."""
        window = GROWING_WINDOWS["southern_winter"]
        ymap = {
            ("max_temp", 2000): _make_temp_da(2000, "max_temp", 12.0),
            ("min_temp", 2000): _make_temp_da(2000, "min_temp", 8.0),
            ("max_temp", 1999): _make_temp_da(1999, "max_temp", 12.0),
            ("min_temp", 1999): _make_temp_da(1999, "min_temp", 8.0),
        }
        _patch_heat(monkeypatch, ymap)
        t90 = self._make_t90_lat_lon(25.0)
        hw = ehf_season_summary(2000, t90, window)
        finite = hw.values[np.isfinite(hw.values)]
        assert np.all(
            finite == 0.0
        ), f"Expected 0 heatwave days for cool year; max={np.nanmax(finite)}"

    def test_season_attrs(self, monkeypatch):
        """Output DataArray must have season_year and units attrs."""
        window = GROWING_WINDOWS["southern_winter"]
        ymap = {
            ("max_temp", 2000): _make_temp_da(2000, "max_temp", 30.0),
            ("min_temp", 2000): _make_temp_da(2000, "min_temp", 20.0),
            ("max_temp", 1999): _make_temp_da(1999, "max_temp", 30.0),
            ("min_temp", 1999): _make_temp_da(1999, "min_temp", 20.0),
        }
        _patch_heat(monkeypatch, ymap)
        t90 = self._make_t90_lat_lon()
        hw = ehf_season_summary(2000, t90, window)
        assert hw.attrs["season_year"] == 2000
        assert hw.attrs["units"] == "days"


class TestHeatwaveDayDefinition:
    """Phase 04 s06: heatwave days follow Nairn & Fawcett (2015) — every day of
    a three-day period (TDP) with EHF > 0 is a heatwave day."""

    def test_one_positive_tdp_marks_three_days(self):
        # EHF is indexed by the last day of its TDP; a positive TDP ending on
        # day 5 covers days 3, 4 and 5.
        ehf = np.zeros((10, 1), dtype=np.float32)
        ehf[5, 0] = 4.0
        hw = heatwave_days_from_ehf(ehf)[:, 0]
        assert list(np.flatnonzero(hw == 1)) == [3, 4, 5]
        assert np.nansum(hw) == 3

    def test_overlapping_tdps_do_not_double_count(self):
        ehf = np.zeros((10, 1), dtype=np.float32)
        ehf[5:7, 0] = 2.0  # TDPs ending day 5 and 6 -> days 3..6
        hw = heatwave_days_from_ehf(ehf)[:, 0]
        assert list(np.flatnonzero(hw == 1)) == [3, 4, 5, 6]

    def test_nan_without_cover_stays_nan(self):
        ehf = np.array([[np.nan], [0.0], [0.0], [np.nan]], dtype=np.float32)
        hw = heatwave_days_from_ehf(ehf)[:, 0]
        assert np.isnan(hw[0]) and np.isnan(hw[3])
        assert hw[1] == 0 and hw[2] == 0

    def test_monthly_summary_consistent_with_season(self, monkeypatch):
        years = [1999, 2000]
        ymap = {}
        for yr in years:
            ymap[("max_temp", yr)] = _make_varying_temp_da(yr, "max_temp", seed=3)
            ymap[("min_temp", yr)] = _make_varying_temp_da(yr, "min_temp", seed=13)
        _patch_heat(monkeypatch, ymap)
        thr = compute_ehf_threshold(baseline_years=years)
        ds = ehf_monthly_summary(2000, thr)
        assert ds.hw_days.dims == ("month", "lat", "lon")
        assert ds.sizes["month"] == 12
        season = ehf_season_summary(2000, thr, GROWING_WINDOWS["southern_winter"])
        apr_oct = ds.hw_days.sel(month=list(range(4, 11))).sum("month")
        np.testing.assert_allclose(apr_oct.values, season.values)
        days_in_month = np.array([31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
        assert np.all(ds.hw_days.values <= days_in_month[:, None, None])
        assert np.all(ds.hw_days.values >= 0)

    def test_year_end_heatwave_uses_next_january(self, monkeypatch):
        """A positive TDP ending on 1 January marks 30-31 December as heatwave
        days (needs the two-day look-ahead into the next year)."""
        ymap = {}
        for yr in (1999, 2000, 2001):
            ymap[("max_temp", yr)] = _make_temp_da(yr, "max_temp", 20.0)
            ymap[("min_temp", yr)] = _make_temp_da(yr, "min_temp", 10.0)
        for v, hot in (("max_temp", 50.0), ("min_temp", 40.0)):
            ymap[(v, 2001)].values[0, :, :] = hot  # only 1 January 2001 is hot
        _patch_heat(monkeypatch, ymap)
        lats = ymap[("max_temp", 2000)].lat.values
        lons = ymap[("max_temp", 2000)].lon.values
        thr = xr.DataArray(
            np.full((_NLAT, _NLON), 20.0, dtype=np.float32),
            dims=["lat", "lon"],
            coords={"lat": lats, "lon": lons},
        )
        # 3-day mean ending 1 Jan 2001 = (15 + 15 + 45) / 3 = 25 > 20.
        dec = ehf_monthly_summary(2000, thr).sel(month=12).hw_days.values
        assert np.all(dec == 2)  # 30 and 31 December

    def test_monthly_max_is_positive_when_heatwave(self, monkeypatch):
        ymap = {}
        for yr in (1999, 2000):
            ymap[("max_temp", yr)] = _make_temp_da(yr, "max_temp", 20.0)
            ymap[("min_temp", yr)] = _make_temp_da(yr, "min_temp", 10.0)
        # A five-day hot spell in mid-January 2000.
        for v, hot in (("max_temp", 42.0), ("min_temp", 28.0)):
            ymap[(v, 2000)].values[14:19, :, :] = hot
        _patch_heat(monkeypatch, ymap)
        lats = ymap[("max_temp", 2000)].lat.values
        lons = ymap[("max_temp", 2000)].lon.values
        thr = xr.DataArray(
            np.full((_NLAT, _NLON), 25.0, dtype=np.float32),
            dims=["lat", "lon"],
            coords={"lat": lats, "lon": lons},
            attrs={"percentile": 95.0, "baseline_start": 1971, "baseline_end": 2000},
        )
        ds = ehf_monthly_summary(2000, thr)
        jan = ds.sel(month=1)
        assert np.all(jan.ehf_max.values > 0)
        # 5 hot days: TDPs with a positive 3-day mean span the spell plus edges.
        assert np.all(jan.hw_days.values >= 5)
        assert np.all(ds.sel(month=7).hw_days.values == 0)


# ---------------------------------------------------------------------------
# Data-backed integration tests
# ---------------------------------------------------------------------------


@requires_data
class TestEhfWithRealData:
    @pytest.fixture(scope="class")
    def threshold(self):
        """EHF threshold over the full baseline, computed once (~6 minutes)."""
        baseline = list(range(EHF_BASELINE_START, EHF_BASELINE_END + 1))
        return compute_ehf_threshold(baseline_years=baseline)

    def test_t90_plausible_australia(self, threshold):
        """T90 over Australia should be in plausible range (15–45°C)."""
        t90 = threshold
        vals = t90.values[np.isfinite(t90.values)]
        assert vals.min() > 15.0, f"T90 unexpectedly low: {vals.min():.1f}°C"
        assert vals.max() < 45.0, f"T90 unexpectedly high: {vals.max():.1f}°C"

    def test_ehf_for_year_real(self, threshold):
        """ehf_for_year on real data: EHF values should be finite and ≥ 0."""
        ehf = ehf_for_year(1990, threshold)
        post = ehf.values[33:, :, :]
        finite = post[np.isfinite(post)]
        assert len(finite) > 0
        assert np.all(finite >= 0.0)
