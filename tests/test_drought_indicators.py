"""Tests for src/indicators/drought.py (Phase 04, Step 02).

Coverage:
  - _max_consecutive_below(): known sequence → known CDD (pure logic).
  - _max_consecutive_below(): edge cases (all dry, all wet, zeros, NaN).
  - monthly_rain(): month count and NaN propagation (monkeypatched SILO).
  - fit_spi_params(): shape of output Dataset (monkeypatched SILO).
  - fit_spi_params(): Gamma fit sensibility — positive alpha/beta for
    non-degenerate data.
  - spi_for_year(): output dims and plausibility (monkeypatched SILO).
  - cdd_growing_season(): known seasonal rainfall → known max CDD (pure,
    monkeypatched SILO).
  - cdd_growing_season(): returns 2-D DataArray.

Data-backed tests (require SILO processed files) are marked with
``@requires_data`` and skipped automatically when the files are absent.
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
import xarray as xr  # noqa: E402

from src.indicators._base import GROWING_WINDOWS  # noqa: E402
from src.indicators.drought import (  # noqa: E402
    RAIN_DRY_THRESHOLD,
    _max_consecutive_below,
    cdd_growing_season,
    fit_spi_params,
    monthly_rain,
    spi_for_year,
)
from src.paths import DATA_PROCESSED  # noqa: E402

# ---------------------------------------------------------------------------
# Skip guard for data-backed tests
# ---------------------------------------------------------------------------

_SILO_RAIN_1990 = DATA_PROCESSED / "silo" / "daily_rain" / "1990.daily_rain.nc"
requires_data = pytest.mark.skipif(
    not _SILO_RAIN_1990.exists(),
    reason="SILO processed files not present (run Phase 01 ingestion first)",
)


# ---------------------------------------------------------------------------
# Helpers — synthetic SILO DataArray factory
# ---------------------------------------------------------------------------


def _make_rain_da(
    values: np.ndarray,
    year: int,
    nlat: int = 2,
    nlon: int = 2,
) -> xr.DataArray:
    """Return a daily rainfall DataArray for testing.

    ``values`` should be 1-D (n_days).  The same value is broadcast to all
    (lat, lon) cells.
    """
    n_days = len(values)
    times = pd.date_range(f"{year}-01-01", periods=n_days, freq="D")
    lats = [0.0, 1.0][:nlat]
    lons = [0.0, 1.0][:nlon]
    data = np.broadcast_to(
        values[:, np.newaxis, np.newaxis],
        (n_days, nlat, nlon),
    ).copy()
    da = xr.DataArray(
        data,
        dims=["time", "lat", "lon"],
        coords={"time": times, "lat": lats, "lon": lons},
    )
    da.attrs["units"] = "mm"
    return da


def _make_uniform_rain(rain_val: float, year: int) -> xr.DataArray:
    """365-day DataArray with constant daily rainfall."""
    vals = np.full(365, rain_val, dtype=float)
    return _make_rain_da(vals, year)


def _patch_load_silo_rain(monkeypatch, rain_val: float, years: list[int]):
    """Monkeypatch load_silo_year to return constant rainfall DataArrays.

    Accepts any year (including year-1 lookups by spi_for_year) so that
    cross-year rolling sums work correctly in tests.
    """
    import src.indicators.drought as drought_mod

    def _fake_load(variable: str, yr: int) -> xr.DataArray:
        return _make_uniform_rain(rain_val, yr)

    monkeypatch.setattr(drought_mod, "load_silo_year", _fake_load)


def _patch_load_silo_rain_varying(monkeypatch, base_val: float):
    """Monkeypatch load_silo_year with year-varying rainfall.

    Uses a sinusoidal multiplier: base_val × (1 + 0.3 × sin(2π(yr-1961)/10)).

    This ensures every calendar month has non-zero variance in its k-month
    accumulation across baseline years, preventing the degenerate Gamma case
    (all-identical values → A=0 → NaN alpha/beta) that occurs with constant
    daily rain for months whose k-month window never crosses February.

    Year 1991 is deliberately placed at sin(2π×30/10) = sin(6π) = 0, so it
    receives exactly base_val — the median of the baseline distribution.
    This makes SPI ≈ 0 for year 1991 in the plausibility test.
    """
    import math
    import src.indicators.drought as drought_mod

    def _fake_load(variable: str, yr: int) -> xr.DataArray:
        val = base_val * (1.0 + 0.3 * math.sin(2.0 * math.pi * (yr - 1961) / 10.0))
        return _make_uniform_rain(max(val, 0.01), yr)

    monkeypatch.setattr(drought_mod, "load_silo_year", _fake_load)


# ---------------------------------------------------------------------------
# _max_consecutive_below — pure logic
# ---------------------------------------------------------------------------


def test_max_cdd_known_sequence():
    """[5, 0.5, 0.3, 0.2, 5, 0.1, 0.1] → longest run below 1.0 = 3 (idx 1-3)."""
    arr = np.array([5.0, 0.5, 0.3, 0.2, 5.0, 0.1, 0.1])
    assert _max_consecutive_below(arr, 1.0) == 3


def test_max_cdd_all_dry():
    """All values below threshold → run length = len(array)."""
    arr = np.array([0.0, 0.5, 0.3])
    assert _max_consecutive_below(arr, 1.0) == 3


def test_max_cdd_all_wet():
    """All values >= threshold → max CDD = 0."""
    arr = np.array([2.0, 5.0, 10.0])
    assert _max_consecutive_below(arr, 1.0) == 0


def test_max_cdd_at_threshold_not_dry():
    """Value exactly equal to threshold is NOT dry (strict less-than)."""
    arr = np.array([1.0, 1.0, 1.0])
    assert _max_consecutive_below(arr, 1.0) == 0


def test_max_cdd_single_dry():
    """Single dry day embedded in wet days."""
    arr = np.array([5.0, 0.0, 5.0])
    assert _max_consecutive_below(arr, 1.0) == 1


def test_max_cdd_empty_array():
    """Empty array → 0."""
    assert _max_consecutive_below(np.array([]), 1.0) == 0


def test_max_cdd_run_at_boundary():
    """Dry run at the start and end of the array."""
    # [0, 0, 5, 0, 0, 0] → longest run = 3 (last three)
    arr = np.array([0.0, 0.0, 5.0, 0.0, 0.0, 0.0])
    assert _max_consecutive_below(arr, 1.0) == 3


# ---------------------------------------------------------------------------
# monthly_rain — shape and aggregation (monkeypatched)
# ---------------------------------------------------------------------------


def test_monthly_rain_shape(monkeypatch):
    """monthly_rain() should return 12 months for a regular year."""
    _patch_load_silo_rain(monkeypatch, rain_val=2.0, years=[2000])
    result = monthly_rain(2000)
    # resample(time="1ME") returns 12 entries for a full-year daily series.
    assert result.sizes["time"] == 12


def test_monthly_rain_units_attr(monkeypatch):
    _patch_load_silo_rain(monkeypatch, rain_val=2.0, years=[2000])
    result = monthly_rain(2000)
    assert result.attrs.get("units") == "mm"


def test_monthly_rain_totals_plausible(monkeypatch):
    """Constant 2 mm/day → February total ~ 56 mm (28 days × 2)."""
    _patch_load_silo_rain(monkeypatch, rain_val=2.0, years=[2005])
    result = monthly_rain(2005)
    # February is the 2nd entry (resample is chronological).
    feb_total = float(result.isel(time=1).mean())
    # 2005 is not a leap year → 28 days × 2 = 56
    assert feb_total == pytest.approx(56.0, abs=1e-6)


# ---------------------------------------------------------------------------
# fit_spi_params — shape and parameter plausibility (monkeypatched)
# ---------------------------------------------------------------------------


def test_fit_spi_params_output_shape(monkeypatch):
    """fit_spi_params should return Dataset with cal_month dim of size 12."""
    _patch_load_silo_rain(monkeypatch, rain_val=3.0, years=list(range(1961, 1991)))
    ds = fit_spi_params(list(range(1961, 1991)), k=3)
    assert ds.sizes["cal_month"] == 12
    assert "alpha" in ds
    assert "beta" in ds
    assert "prob_zero" in ds


def test_fit_spi_params_positive_alpha_nonzero_rain(monkeypatch):
    """With year-varying non-zero rain, fitted alpha and beta should be positive.

    Constant rain causes degenerate Gamma fits (zero variance across baseline
    years for some calendar months whose k-month window never crosses February).
    Using a sinusoidal year multiplier ensures non-zero variance for all months.
    """
    _patch_load_silo_rain_varying(monkeypatch, base_val=5.0)
    ds = fit_spi_params(list(range(1961, 1991)), k=3)
    # Check all 12 calendar months — all should have valid positive alpha/beta.
    for m in range(1, 13):
        alpha_m = ds["alpha"].sel(cal_month=m).values
        beta_m = ds["beta"].sel(cal_month=m).values
        valid_alpha = alpha_m[~np.isnan(alpha_m)]
        valid_beta = beta_m[~np.isnan(beta_m)]
        assert len(valid_alpha) > 0, f"Expected valid alpha for cal_month={m}"
        assert np.all(valid_alpha > 0), f"alpha not positive for cal_month={m}"
        assert np.all(valid_beta > 0), f"beta not positive for cal_month={m}"


def test_fit_spi_params_prob_zero_with_zero_rain(monkeypatch):
    """With all-zero rainfall, prob_zero should be 1.0."""
    _patch_load_silo_rain(monkeypatch, rain_val=0.0, years=list(range(1961, 1991)))
    ds = fit_spi_params(list(range(1961, 1991)), k=3)
    pz = ds["prob_zero"].sel(cal_month=3).values
    valid = pz[~np.isnan(pz)]
    assert len(valid) > 0
    assert np.all(valid == pytest.approx(1.0, abs=1e-9))


def test_fit_spi_params_k_attr(monkeypatch):
    """k_months attribute should match the k argument."""
    _patch_load_silo_rain(monkeypatch, rain_val=3.0, years=list(range(1961, 1991)))
    ds = fit_spi_params(list(range(1961, 1991)), k=12)
    assert ds.attrs["k_months"] == 12


# ---------------------------------------------------------------------------
# spi_for_year — dims and plausibility (monkeypatched)
# ---------------------------------------------------------------------------


def test_spi_for_year_dims(monkeypatch):
    """spi_for_year should return a DataArray with dims (month, lat, lon)."""
    _patch_load_silo_rain_varying(monkeypatch, base_val=3.0)
    ds = fit_spi_params(list(range(1961, 1991)), k=3)
    spi = spi_for_year(1991, ds)
    assert spi.dims == ("month", "lat", "lon")
    assert spi.sizes["month"] == 12


def test_spi_for_year_near_zero_for_median_rain(monkeypatch):
    """Year 1991 receives exactly base_val rainfall (sin(6π)=0) → SPI ≈ 0.

    The sinusoidal year multiplier places 1991 at the median of the baseline
    distribution, so its SPI should be close to 0 for all valid months.
    """
    _patch_load_silo_rain_varying(monkeypatch, base_val=4.0)
    ds = fit_spi_params(list(range(1961, 1991)), k=3)
    spi = spi_for_year(1991, ds)
    # Check all 12 months — each should have SPI close to 0.
    for m in range(1, 13):
        spi_m = spi.sel(month=m).values
        valid = spi_m[~np.isnan(spi_m)]
        assert len(valid) > 0, f"Expected valid SPI for month {m}"
        assert np.all(np.abs(valid) < 1.0), (
            f"Expected SPI near 0 for month {m} (median-rainfall year 1991); "
            f"got max |SPI|={np.max(np.abs(valid)):.2f}"
        )


def test_spi_for_year_all_months_valid_with_prev_year(monkeypatch):
    """With previous year data available, all 12 months should yield valid SPI.

    spi_for_year() prepends the prior year's monthly data so that even
    month 1 (January) has a complete k-month rolling window.
    Year-varying rain avoids the degenerate Gamma case for non-February-crossing
    calendar months.
    """
    _patch_load_silo_rain_varying(monkeypatch, base_val=3.0)
    k = 3
    ds = fit_spi_params(list(range(1961, 1991)), k=k)
    spi = spi_for_year(1991, ds)
    # All 12 months should now have non-NaN SPI (prev year data available).
    for m in range(1, 13):
        vals = spi.sel(month=m).values
        valid = vals[~np.isnan(vals)]
        assert (
            len(valid) > 0
        ), f"Expected valid SPI for month {m} when previous year data exists"


# ---------------------------------------------------------------------------
# cdd_growing_season — pure logic (monkeypatched)
# ---------------------------------------------------------------------------


def _patch_seasonal_rain(monkeypatch, year: int, rain_by_day: np.ndarray):
    """Monkeypatch load_silo_year so that the daily_rain DataArray uses
    rain_by_day (length must equal n_days in year)."""
    import src.indicators.drought as drought_mod

    def _fake_load(variable: str, yr: int) -> xr.DataArray:
        if yr != year:
            # Should not be called for other years in non-cross-year window.
            raise FileNotFoundError(f"Unexpected year {yr}")
        return _make_rain_da(rain_by_day, yr)

    monkeypatch.setattr(drought_mod, "load_silo_year", _fake_load)


def test_cdd_growing_season_known_value(monkeypatch):
    """Southern winter season Apr–Oct 2001: craft a 365-day series with a
    known 10-day dry spell in July → expected CDD = 10."""
    year = 2001
    rain_vals = np.full(365, 5.0, dtype=float)  # wet everywhere by default

    # July in 2001: days 182-212 (0-indexed).  Make days 190-199 dry (10 days).
    rain_vals[190:200] = 0.0

    _patch_seasonal_rain(monkeypatch, year, rain_vals)

    w = GROWING_WINDOWS["southern_winter"]
    result = cdd_growing_season(year, w)
    assert isinstance(result, xr.DataArray)
    assert result.dims == ("lat", "lon")
    assert float(result.mean()) == pytest.approx(10.0, abs=1e-9)


def test_cdd_growing_season_all_wet(monkeypatch):
    """All-wet season → CDD = 0."""
    year = 2005
    rain_vals = np.full(365, 5.0, dtype=float)  # all days >= threshold
    _patch_seasonal_rain(monkeypatch, year, rain_vals)

    w = GROWING_WINDOWS["southern_winter"]
    result = cdd_growing_season(year, w)
    assert float(result.mean()) == pytest.approx(0.0, abs=1e-9)


def test_cdd_growing_season_returns_2d(monkeypatch):
    """Output should be (lat, lon) — time dimension is gone."""
    year = 2010
    rain_vals = np.full(365, 2.0, dtype=float)
    _patch_seasonal_rain(monkeypatch, year, rain_vals)

    w = GROWING_WINDOWS["southern_winter"]
    result = cdd_growing_season(year, w)
    assert result.dims == ("lat", "lon")


def test_cdd_growing_season_season_year_attr(monkeypatch):
    """season_year attribute should match the requested year."""
    year = 2015
    rain_vals = np.full(365, 2.0, dtype=float)
    _patch_seasonal_rain(monkeypatch, year, rain_vals)

    w = GROWING_WINDOWS["southern_winter"]
    result = cdd_growing_season(year, w)
    assert result.attrs["season_year"] == year


def test_cdd_rain_threshold_attr(monkeypatch):
    """threshold_mm attribute should be set in the output DataArray."""
    year = 2012
    rain_vals = np.full(365, 2.0, dtype=float)
    _patch_seasonal_rain(monkeypatch, year, rain_vals)

    w = GROWING_WINDOWS["southern_winter"]
    result = cdd_growing_season(year, w, threshold=RAIN_DRY_THRESHOLD)
    assert result.attrs["threshold_mm"] == pytest.approx(RAIN_DRY_THRESHOLD)


# ---------------------------------------------------------------------------
# Data-backed sanity checks
# ---------------------------------------------------------------------------


@requires_data
def test_cdd_grid_2000_southern_plausible():
    """CDD for 2000, southern-winter window: expected range 0–214 days.

    April–October 2000 has 214 days.  CDD cannot exceed the season length.
    Typical values in broadacre cropping regions: 15–60 consecutive dry days.
    We check that the mean over cropping cells is between 10 and 120 days.
    """
    from src.indicators._base import get_cropping_cells

    cells = get_cropping_cells()
    w = GROWING_WINDOWS["southern_winter"]
    da = cdd_growing_season(2000, w)

    lat_vals = xr.DataArray(cells["lat"].values, dims="cell")
    lon_vals = xr.DataArray(cells["lon"].values, dims="cell")
    sampled = da.sel(lat=lat_vals, lon=lon_vals, method="nearest").values
    sampled = sampled[~np.isnan(sampled)]

    cell_mean = float(sampled.mean())
    assert 10.0 <= cell_mean <= 120.0, (
        f"Cropping-cell mean CDD={cell_mean:.1f} outside plausible range "
        f"10–120 days (Apr–Oct 2000)"
    )
