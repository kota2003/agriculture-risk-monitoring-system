"""Tests for src/models/block_maxima.py and evt_screening.py (Phase 05, Step 02)."""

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

from src.models import block_maxima as bm  # noqa: E402
from src.models import evt  # noqa: E402
from src.models import evt_screening as scr  # noqa: E402

LAT = np.array([-35.0, -34.95, -34.9])
LON = np.array([145.0, 145.05])
CELLS = pd.DataFrame(
    {"lat": [-34.9, -35.0], "lon": [145.0, 145.05], "aagis_code": ["123", "123"]}
)
HAVE_BLOCKS = all(bm.block_path(n).exists() for n in bm.BLOCK_VARIABLES)


def _grid(values, **coords):
    dims = (*coords, "lat", "lon")
    return xr.DataArray(values, dims=dims, coords={**coords, "lat": LAT, "lon": LON})


def _daily(year):
    t = pd.date_range(f"{year}-01-01", f"{year}-12-31")
    return _grid(np.full((t.size, 3, 2), 20.0), time=t)


def test_daily_extreme_uses_only_the_window_and_the_right_cells():
    da = _daily(2010)
    da.loc["2010-08-31"] = 50.0  # outside Sep–Oct
    da.loc["2010-11-01"] = 50.0
    da.loc[{"time": "2010-09-01", "lat": -34.9, "lon": 145.0}] = 33.0
    da.loc[{"time": "2010-10-31", "lat": -35.0, "lon": 145.05}] = 36.0
    da.loc[{"time": "2010-10-05", "lat": -35.0, "lon": 145.0}] = 40.0  # no cell

    def run(kind):
        s = bm._Cells(CELLS)
        return bm.daily_block_extreme("v", 2010, (9, 10), s, kind, lambda v, y: da)

    assert run("max").tolist() == [33.0, 36.0]
    assert run("min").tolist() == [20.0, 20.0]
    da.loc[{"time": "2010-10-02", "lat": -34.9, "lon": 145.0}] = np.nan
    assert np.isnan(run("max")).tolist() == [True, False]


def test_daily_extreme_rejects_an_incomplete_year():
    da = _daily(2010).sel(time=slice("2010-01-01", "2010-10-15"))
    with pytest.raises(ValueError, match="window days"):
        bm.daily_block_extreme(
            "v", 2010, (9, 10), bm._Cells(CELLS), "max", lambda v, y: da
        )


def test_ehf_block_runs_july_to_june(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "INDICATORS_DIR", tmp_path)
    (tmp_path / "ehf" / "monthly").mkdir(parents=True)
    peaks = {2018: {6: 90.0, 7: 1.0, 12: 5.0}, 2019: {1: 40.0, 6: 2.0, 7: 80.0}}
    for year, months in peaks.items():
        v = np.zeros((12, 3, 2), dtype=np.float32)
        for m, x in months.items():
            v[m - 1] = x
        _grid(v, month=np.arange(1, 13)).to_dataset(name="ehf_max").to_netcdf(
            tmp_path / "ehf" / "monthly" / f"{year}.ehf_monthly.nc"
        )
    var = bm.BLOCK_VARIABLES["ehf_max_jul_jun"]
    out = bm.physical_block(var, 2018, bm._Cells(CELLS))
    assert out.tolist() == [40.0, 40.0]  # not June 2018 (90) or July 2019 (80)


def test_spi_block_is_negated_and_round_trips(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "INDICATORS_DIR", tmp_path)
    monkeypatch.setattr(bm, "BLOCK_DIR", tmp_path / "blocks")
    (tmp_path / "drought" / "spi").mkdir(parents=True)
    v = np.zeros((12, 3, 2))
    v[2], v[5], v[10] = -3.0, -1.5, -2.5  # March and November are outside
    for year in (2005, 2006):
        name = f"spi3_{year}"
        _grid(v, month=np.arange(1, 13)).rename(name).to_netcdf(
            tmp_path / "drought" / "spi" / f"{name}.nc"
        )
    var = bm.BLOCK_VARIABLES["spi3_min_apr_oct"]._replace(first=2005, last=2006)
    da = bm.build_block_series(var, CELLS)
    assert da.values.tolist() == [[1.5, 1.5], [1.5, 1.5]]
    bm.save_block_series(da)
    back = bm.load_block_series(var.name)
    np.testing.assert_array_equal(back.values, da.values)
    assert back["aagis_code"].values.tolist() == [123, 123]
    assert back.attrs["sign"] == -1


def test_day_counts_survive_storage_as_numbers(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "INDICATORS_DIR", tmp_path)
    monkeypatch.setattr(bm, "BLOCK_DIR", tmp_path / "blocks")
    (tmp_path / "drought" / "cdd").mkdir(parents=True)
    name = "cdd_growing_season_2006"
    da = _grid(np.full((3, 2), 47.0)).rename(name).assign_attrs(units="days")
    da.to_netcdf(tmp_path / "drought" / "cdd" / f"{name}.nc")
    var = bm.BLOCK_VARIABLES["cdd_apr_oct"]._replace(first=2006, last=2006)
    bm.save_block_series(bm.build_block_series(var, CELLS))
    back = bm.load_block_series(var.name)
    assert back.dtype == np.float32 and back.values.tolist() == [[47.0, 47.0]]


def test_on_bound():
    var = bm.BLOCK_VARIABLES["hot_days_gt30_sep_oct"]
    hit = bm.on_bound(np.array([0.0, 1.0, 60.0, 61.0, np.nan]), var)
    assert hit.tolist() == [True, False, False, True, False]
    spi = bm.BLOCK_VARIABLES["spi3_min_apr_oct"]
    assert bm.on_bound(np.array([4.753424, 4.70]), spi).tolist() == [True, False]


def test_cell_diagnostics_and_rule():
    rng = np.random.default_rng(0)
    var = bm.BLOCK_VARIABLES["ehf_max_jul_jun"]
    x = evt.gev_quantile(rng.uniform(size=(63, 400)), 30.0, 8.0, 0.0)
    x[:, 0][:7] = 0.0  # 7/63 > 10% on the bound
    x[:, 1][:14] = np.nan  # 49 blocks
    d = scr.cell_diagnostics(x, var)
    assert not d.eligible[0] and not d.eligible[1] and d.eligible[2:].all()
    row = scr.screen_variable(d, np.ones(400, bool), var)
    assert row["status"] == "fitted" and row["inadequate_share"] < 0.10

    mostly_zero = x.copy()
    mostly_zero[:10, :100] = 0.0
    row = scr.screen_variable(
        scr.cell_diagnostics(mostly_zero, var), np.ones(400, bool), var
    )
    assert not row["passes_screen"] and "eligible cells" in row["reason"]


def test_design_exclusion_outranks_a_passed_screen():
    rng = np.random.default_rng(0)
    var = bm.BLOCK_VARIABLES["hot_days_gt30_sep_oct"]
    x = evt.gev_quantile(rng.uniform(size=(64, 200)), 20.0, 3.0, -0.1)
    row = scr.screen_variable(scr.cell_diagnostics(x, var), np.ones(200, bool), var)
    assert row["passes_screen"] and row["status"] == "not fitted"
    assert row["reason"].startswith("excluded by design")


@pytest.mark.skipif(not HAVE_BLOCKS, reason="block series not yet generated")
def test_persisted_series_match_the_day_counts():
    s = {n: bm.load_block_series(n) for n in bm.BLOCK_VARIABLES}
    for n, da in s.items():
        var = bm.BLOCK_VARIABLES[n]
        assert da["block"].values.tolist() == list(range(var.first, var.last + 1))
    hot, txx = s["hot_days_gt30_sep_oct"].values, s["txx_sep_oct"].values
    np.testing.assert_array_equal(txx > 30, hot > 0)
    frost, tnn = s["frost_days_lt2_aug_oct"].values, s["tnn_aug_oct"].values
    np.testing.assert_array_equal(tnn > -2, frost > 0)
