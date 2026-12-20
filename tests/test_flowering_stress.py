"""Tests for src/indicators/flowering_stress.py (Phase 04, Step 06)."""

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

import src.indicators.flowering_stress as fs  # noqa: E402

_LATS = np.array([-35.0, -34.0])
_LONS = np.array([140.0, 141.0, 142.0])


def _year_da(year: int, value: float) -> xr.DataArray:
    t = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
    data = np.full((len(t), _LATS.size, _LONS.size), value, dtype=np.float64)
    return xr.DataArray(
        data,
        dims=["time", "lat", "lon"],
        coords={"time": t, "lat": _LATS, "lon": _LONS},
    )


@pytest.fixture
def patched(monkeypatch):
    """tmax 20 °C and tmin 10 °C everywhere, with a few controlled events."""
    tmax = _year_da(2010, 20.0)
    tmin = _year_da(2010, 10.0)
    t = pd.DatetimeIndex(tmax.time.values)
    sep = np.flatnonzero((t.month == 9))[:5]  # 5 days at 31 °C in September
    tmax.values[sep] = 31.0
    oct_ = np.flatnonzero((t.month == 10))[:2]  # 2 days at 35 °C in October
    tmax.values[oct_] = 35.0
    aug = np.flatnonzero((t.month == 8))[
        :4
    ]  # 4 hot days in August: outside heat window
    tmax.values[aug] = 36.0
    tmax.values[np.flatnonzero(t.month == 9)[10]] = (
        30.0  # exactly at threshold: not counted
    )
    tmin.values[aug] = -1.0  # 4 frosts below 0 °C in August (inside frost window)
    jul = np.flatnonzero(t.month == 7)[:3]
    tmin.values[jul] = -3.0  # July frosts: outside frost window
    tmin.values[np.flatnonzero(t.month == 9)[:2]] = 1.0  # 2 frosts below 2 °C only
    tmax.values[:, 0, 0] = np.nan  # a cell outside the mask
    tmin.values[:, 0, 0] = np.nan
    data = {("max_temp", 2010): tmax, ("min_temp", 2010): tmin}

    def _fake(variable, year):
        if (variable, year) not in data:
            raise FileNotFoundError(variable)
        return data[(variable, year)]

    monkeypatch.setattr(fs, "load_silo_year", _fake)
    return data


def test_specs_primary_and_windows():
    names = {s.name for s in fs.FLOWERING_STRESS_SPECS}
    assert fs.PRIMARY_HEAT in names and fs.PRIMARY_FROST in names
    by = {s.name: s for s in fs.FLOWERING_STRESS_SPECS}
    assert by[fs.PRIMARY_HEAT].threshold == 30.0 and by[fs.PRIMARY_HEAT].months == (
        9,
        10,
    )
    assert by[fs.PRIMARY_FROST].threshold == 2.0 and by[fs.PRIMARY_FROST].months == (
        8,
        9,
        10,
    )


def test_heat_counts_respect_threshold_and_window(patched):
    ds = fs.flowering_stress_counts(2010)
    v = ds["hot_days_gt30_sep_oct"].values
    assert np.isnan(v[0, 0])
    assert np.all(v.ravel()[1:] == 7)  # 5 at 31 °C + 2 at 35 °C; 30.0 not counted
    assert np.all(ds["hot_days_gt32_sep_oct"].values.ravel()[1:] == 2)
    assert np.all(ds["hot_days_gt34_sep_oct"].values.ravel()[1:] == 2)


def test_frost_counts_respect_threshold_and_window(patched):
    ds = fs.flowering_stress_counts(2010)
    assert np.all(ds["frost_days_lt2_aug_oct"].values.ravel()[1:] == 6)  # 4 Aug + 2 Sep
    assert np.all(ds["frost_days_lt0_aug_oct"].values.ravel()[1:] == 4)  # July excluded
    assert np.isnan(ds["frost_days_lt0_aug_oct"].values[0, 0])


def test_region_summary_weights_and_quantiles(patched):
    ds = fs.flowering_stress_counts(2010)
    ds["hot_days_gt30_sep_oct"].values[1, :] = [3.0, 5.0, 7.0]
    cells = pd.DataFrame(
        {
            "lat": [-35.0, -35.0, -34.0, -34.0, -34.0],
            "lon": [140.0, 141.0, 140.0, 141.0, 142.0],
            "aagis_code": ["111", "111", "222", "222", "222"],
        }
    )
    out = fs.region_stress_summary(ds, cells, 2010)
    r = out[
        (out.indicator == "hot_days_gt30_sep_oct") & (out.aagis_code == "222")
    ].iloc[0]
    assert r.n_cells == 3 and r.year == 2010
    assert r["mean"] == pytest.approx(5.0)  # equal latitudes -> equal weights
    assert r.p50 == pytest.approx(5.0) and r.p10 < r.p90
    r1 = out[
        (out.indicator == "hot_days_gt30_sep_oct") & (out.aagis_code == "111")
    ].iloc[0]
    assert r1.n_cells == 1  # the NaN cell is dropped
