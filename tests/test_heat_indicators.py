"""Tests for src/indicators/heat.py (Phase 04, Step 01).

Coverage:
  - daily_gdd(): known tmax/tmin -> known GDD (pure logic).
  - daily_gdd(): tbase and tcap behaviour.
  - gdd_growing_season(): growing-season month subsetting logic (pure logic,
    no SILO data required).
  - Growing-window logic: southern-winter vs QLD-summer selection.
  - GrowingWindow cross_year flag.

Data-backed tests (require SILO processed files) are marked with
``@requires_data`` and skipped automatically when the files are absent,
consistent with the pattern used in Phase 03 tests.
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

from src.indicators._base import (  # noqa: E402
    GROWING_WINDOWS,
    QLD_REGION_CODES,
    get_growing_window,
)
from src.indicators.heat import (  # noqa: E402
    TBASE_DEFAULT,
    daily_gdd,
    gdd_growing_season,
)
from src.paths import DATA_PROCESSED  # noqa: E402

# ---------------------------------------------------------------------------
# Skip guard for data-backed tests
# ---------------------------------------------------------------------------

_SILO_TMAX_1990 = DATA_PROCESSED / "silo" / "max_temp" / "1990.nc"
requires_data = pytest.mark.skipif(
    not _SILO_TMAX_1990.exists(),
    reason="SILO processed files not present (run Phase 01 ingestion first)",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_da(tmax_val: float, tmin_val: float, n_days: int = 1) -> tuple:
    """Return (tmax, tmin) DataArrays with constant values over n_days."""
    times = pd.date_range("2000-01-01", periods=n_days, freq="D")
    shape = (n_days, 2, 2)  # (time, lat, lon)
    lats = [0.0, 1.0]
    lons = [0.0, 1.0]
    tmax = xr.DataArray(
        np.full(shape, tmax_val, dtype=float),
        dims=["time", "lat", "lon"],
        coords={"time": times, "lat": lats, "lon": lons},
    )
    tmin = xr.DataArray(
        np.full(shape, tmin_val, dtype=float),
        dims=["time", "lat", "lon"],
        coords={"time": times, "lat": lats, "lon": lons},
    )
    return tmax, tmin


# ---------------------------------------------------------------------------
# daily_gdd — pure logic tests
# ---------------------------------------------------------------------------


def test_daily_gdd_known_value():
    """T_mean = (20+10)/2 = 15; GDD = 15 - 0 = 15 °C·day."""
    tmax, tmin = _make_da(20.0, 10.0)
    result = daily_gdd(tmax, tmin, tbase=TBASE_DEFAULT)
    assert float(result.mean()) == pytest.approx(15.0, abs=1e-9)


def test_daily_gdd_below_tbase_is_zero():
    """T_mean = (5+1)/2 = 3 < Tbase=10 -> GDD = 0."""
    tmax, tmin = _make_da(5.0, 1.0)
    result = daily_gdd(tmax, tmin, tbase=10.0)
    assert float(result.mean()) == pytest.approx(0.0, abs=1e-9)


def test_daily_gdd_exactly_at_tbase_is_zero():
    """T_mean = Tbase exactly -> GDD = 0."""
    tmax, tmin = _make_da(10.0, 10.0)
    result = daily_gdd(tmax, tmin, tbase=10.0)
    assert float(result.mean()) == pytest.approx(0.0, abs=1e-9)


def test_daily_gdd_nonzero_tbase():
    """T_mean = (30+10)/2 = 20; tbase=5 -> GDD = 15."""
    tmax, tmin = _make_da(30.0, 10.0)
    result = daily_gdd(tmax, tmin, tbase=5.0)
    assert float(result.mean()) == pytest.approx(15.0, abs=1e-9)


def test_daily_gdd_tcap_clips_tmax():
    """tcap=25: tmax=30 clipped to 25; T_mean=(25+10)/2=17.5; GDD=17.5."""
    tmax, tmin = _make_da(30.0, 10.0)
    result = daily_gdd(tmax, tmin, tbase=0.0, tcap=25.0)
    assert float(result.mean()) == pytest.approx(17.5, abs=1e-9)


def test_daily_gdd_all_nonnegative():
    """GDD must never be negative regardless of inputs."""
    tmax, tmin = _make_da(-5.0, -15.0)
    result = daily_gdd(tmax, tmin, tbase=0.0)
    assert float(result.min()) >= 0.0


def test_daily_gdd_returns_dataarray():
    tmax, tmin = _make_da(25.0, 5.0)
    result = daily_gdd(tmax, tmin)
    assert isinstance(result, xr.DataArray)


def test_daily_gdd_units_attr():
    tmax, tmin = _make_da(25.0, 5.0)
    result = daily_gdd(tmax, tmin)
    assert result.attrs.get("units") == "°C·day"


# ---------------------------------------------------------------------------
# Growing-window logic tests
# ---------------------------------------------------------------------------


def test_growing_windows_keys_present():
    """All four expected window keys are registered."""
    expected = {"southern_winter", "qld_summer", "wheat_flowering", "canola_flowering"}
    assert expected == set(GROWING_WINDOWS.keys())


def test_southern_winter_months():
    w = GROWING_WINDOWS["southern_winter"]
    assert w.months_yr0 == list(range(4, 11))  # April–October
    assert w.months_yr1 == []
    assert w.cross_year is False


def test_qld_summer_months():
    w = GROWING_WINDOWS["qld_summer"]
    assert w.months_yr0 == [9, 10, 11, 12]  # Sep–Dec
    assert w.months_yr1 == [1, 2]  # Jan–Feb next year
    assert w.cross_year is True


def test_wheat_flowering_window():
    w = GROWING_WINDOWS["wheat_flowering"]
    assert w.months_yr0 == [9, 10]
    assert w.cross_year is False


def test_canola_flowering_window():
    w = GROWING_WINDOWS["canola_flowering"]
    assert w.months_yr0 == [8, 9]
    assert w.cross_year is False


def test_get_growing_window_southern_region():
    """Non-QLD region (e.g. 221 VIC Mallee) -> southern_winter window."""
    w = get_growing_window(221)
    assert w.label == "apr_oct"
    assert w.cross_year is False


def test_get_growing_window_qld_region():
    """QLD region (322) -> qld_summer window."""
    w = get_growing_window(322)
    assert w.label == "sep_feb"
    assert w.cross_year is True


def test_get_growing_window_accepts_string():
    """Region code as string should work identically to int."""
    assert get_growing_window("322").label == get_growing_window(322).label
    assert get_growing_window("221").label == get_growing_window(221).label


def test_qld_region_codes_contains_322():
    assert "322" in QLD_REGION_CODES


def test_non_qld_region_not_in_qld_codes():
    assert "221" not in QLD_REGION_CODES
    assert "521" not in QLD_REGION_CODES


# ---------------------------------------------------------------------------
# gdd_growing_season — month-subsetting logic (pure, no SILO data)
# ---------------------------------------------------------------------------


def _patch_load_silo(monkeypatch, tmax_val: float, tmin_val: float, year: int):
    """Monkeypatch load_silo_year to return a constant DataArray for testing."""
    import src.indicators.heat as heat_mod

    def _fake_load(variable: str, yr: int) -> xr.DataArray:
        n_days = 365
        times = pd.date_range(f"{yr}-01-01", periods=n_days, freq="D")
        shape = (n_days, 2, 2)
        val = tmax_val if "max" in variable else tmin_val
        da = xr.DataArray(
            np.full(shape, val, dtype=float),
            dims=["time", "lat", "lon"],
            coords={
                "time": times,
                "lat": [0.0, 1.0],
                "lon": [0.0, 1.0],
            },
        )
        return da

    monkeypatch.setattr(heat_mod, "load_silo_year", _fake_load)


def test_gdd_growing_season_southern_month_count(monkeypatch):
    """Southern-winter window: Apr-Oct = 214 days (2000 is a leap year).
    GDD/day = (30+10)/2 - 0 = 20.  Total = 20 * n_days_in_window.
    """
    _patch_load_silo(monkeypatch, tmax_val=30.0, tmin_val=10.0, year=2000)
    w = GROWING_WINDOWS["southern_winter"]
    result = gdd_growing_season(2000, w, tbase=0.0)
    assert isinstance(result, xr.DataArray)
    # Apr(30)+May(31)+Jun(30)+Jul(31)+Aug(31)+Sep(30)+Oct(31) = 214 days in 2000
    expected_days = 214
    expected_gdd = 20.0 * expected_days
    assert float(result.mean()) == pytest.approx(expected_gdd, abs=1e-6)


def test_gdd_growing_season_returns_2d(monkeypatch):
    """Output should be (lat, lon) — time dimension summed away."""
    _patch_load_silo(monkeypatch, tmax_val=25.0, tmin_val=5.0, year=2005)
    w = GROWING_WINDOWS["southern_winter"]
    result = gdd_growing_season(2005, w)
    assert result.dims == ("lat", "lon")


def test_gdd_growing_season_season_year_attr(monkeypatch):
    """season_year attribute should match the requested year."""
    _patch_load_silo(monkeypatch, tmax_val=25.0, tmin_val=5.0, year=2010)
    w = GROWING_WINDOWS["southern_winter"]
    result = gdd_growing_season(2010, w)
    assert result.attrs["season_year"] == 2010


# ---------------------------------------------------------------------------
# Data-backed sanity check
# ---------------------------------------------------------------------------


@requires_data
def test_gdd_grid_2000_southern_plausible():
    """Compute GDD for 2000 on real SILO data; check published range.

    Literature range for Australian broadacre winter cereals growing-season
    GDD (Tbase=0 °C, April–October):
      Southern wheat belt: ~1,200 – 2,200 °C·day  (GRDC guides; Nix 1975).
    We check that the cropping-cell mean is within 800 – 2,800 (wider
    tolerance to accommodate the full north-south range of broadacre regions).
    """
    from src.indicators._base import get_cropping_cells

    cells = get_cropping_cells()
    w = GROWING_WINDOWS["southern_winter"]
    da = gdd_growing_season(2000, w, tbase=0.0)

    lat_vals = xr.DataArray(cells["lat"].values, dims="cell")
    lon_vals = xr.DataArray(cells["lon"].values, dims="cell")
    sampled = da.sel(lat=lat_vals, lon=lon_vals, method="nearest").values
    sampled = sampled[~np.isnan(sampled)]

    cell_mean = float(sampled.mean())
    assert 800.0 <= cell_mean <= 2800.0, (
        f"Cropping-cell mean GDD={cell_mean:.1f} outside plausible range "
        f"800–2800 °C·day (Tbase=0, Apr–Oct, year=2000)"
    )
