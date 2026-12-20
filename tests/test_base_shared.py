"""Tests for the shared helpers in src/indicators/_base.py (Phase 04, Step 07)."""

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
    RegionAggregator,
    finite_cell_index,
    open_indicator_dataset,
    read_cells,
    scatter_to_grid,
)

LATS = np.array([-35.0, -34.0, -33.0])
LONS = np.array([140.0, 141.0])


def _cells():
    return pd.DataFrame(
        {
            "lat": [-35.0, -35.0, -34.0, -33.0],
            "lon": [140.0, 141.0, 140.0, 141.0],
            "aagis_code": ["111", "111", "222", "333"],
        }
    )


def test_region_mean_is_cos_lat_weighted_and_stats_unweighted():
    grid = np.full((3, 2), np.nan)
    grid[0, 0], grid[0, 1], grid[1, 0] = 2.0, 4.0, 7.0
    agg = RegionAggregator(_cells(), LATS, LONS)
    rows = {
        r["aagis_code"]: r for r in agg.summarise(grid, stats=("mean", "p50", "std"))
    }
    assert rows["111"]["mean"] == pytest.approx(3.0)  # equal latitudes
    assert rows["111"]["p50"] == pytest.approx(3.0)
    assert rows["111"]["std"] == pytest.approx(1.0)  # population std
    assert rows["222"]["n_cells"] == 1
    assert "333" not in rows  # no finite cell


def test_keep_empty_returns_nan_row():
    grid = np.zeros((3, 2))
    grid[2, 1] = np.nan
    agg = RegionAggregator(_cells(), LATS, LONS)
    rows = {r["aagis_code"]: r for r in agg.summarise(grid, keep_empty=True)}
    assert rows["333"]["n_cells"] == 0 and np.isnan(rows["333"]["mean"])


def test_weights_follow_latitude():
    cells = pd.DataFrame(
        {"lat": [-35.0, -33.0], "lon": [140.0, 140.0], "aagis_code": ["1", "1"]}
    )
    grid = np.full((3, 2), np.nan)
    grid[0, 0], grid[2, 0] = 0.0, 1.0
    (row,) = RegionAggregator(cells, LATS, LONS).summarise(grid)
    w = np.cos(np.deg2rad([-35.0, -33.0]))
    assert row["mean"] == pytest.approx(w[1] / w.sum())


def test_timedelta_values_are_rejected():
    grid = np.zeros((3, 2), dtype="timedelta64[ns]")
    with pytest.raises(TypeError):
        RegionAggregator(_cells(), LATS, LONS).summarise(grid)


def test_open_indicator_dataset_keeps_day_counts_numeric(tmp_path):
    da = xr.DataArray(
        np.array([[3.0, 5.0]]),
        dims=["lat", "lon"],
        coords={"lat": [-35.0], "lon": [140.0, 141.0]},
        attrs={"units": "days"},
        name="frost_days",
    )
    path = tmp_path / "x.nc"
    da.to_netcdf(path)
    with open_indicator_dataset(path) as ds:
        assert np.issubdtype(ds["frost_days"].dtype, np.floating)
        np.testing.assert_array_equal(ds["frost_days"].values, [[3.0, 5.0]])


def _year_da(values):
    t = pd.date_range("2001-01-01", periods=values.shape[0], freq="D")
    return xr.DataArray(
        values,
        dims=["time", "lat", "lon"],
        coords={"time": t, "lat": LATS, "lon": LONS},
    )


def test_cell_reader_round_trip():
    rng = np.random.default_rng(42)
    data = rng.normal(size=(200, 3, 2))
    data[:, 2, :] = np.nan  # a masked latitude band
    da = _year_da(data)

    def loader(var, year):
        return da

    idx = finite_cell_index("x", 2001, loader=loader)
    np.testing.assert_array_equal(idx, [0, 1, 2, 3])
    vals, times = read_cells("x", 2001, idx, loader=loader)
    assert vals.shape == (200, 4) and vals.dtype == np.float32
    np.testing.assert_allclose(vals, data[:, :2, :].reshape(200, 4), rtol=1e-6)
    head, _ = read_cells("x", 2001, idx, n_days=2, loader=loader)
    assert head.shape == (2, 4)
    grid = scatter_to_grid(vals, idx, 3, 2)
    assert grid.shape == (200, 3, 2) and np.isnan(grid[:, 2, :]).all()
