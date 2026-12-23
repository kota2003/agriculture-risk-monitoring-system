"""
src/models/block_maxima.py — seasonal block series per cropping cell (Phase 05).

Builds one (block x cell) matrix per variable for the extreme value analysis:
the four variables fitted with the GEV and the three candidates that are only
screened (PROJECT_LOG, Phase 05 Steps 01 and 02).

Conventions:
  * Columns follow `get_cropping_cells()` (28,577 cells), one row per block.
  * Values are stored on the FITTED scale, on which the extreme of interest is
    the maximum: minima (T_min, SPI-3) are negated. `sign` converts back.
  * A block with any missing day or month is NaN.
  * `block` is the calendar year of the season; for the July–June EHF block it
    is the starting year (block 2018 = summer 2018-19).
  * The dry-spell block is April–October in every region, Queensland included:
    that is the window of the Phase 04 CDD grids and of the winter crops
    studied here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, NamedTuple

import numpy as np
import pandas as pd
import xarray as xr
from scipy import stats

from src.indicators._base import (
    INDICATORS_DIR,
    READ_CHUNK_DAYS,
    TMAX,
    TMIN,
    RegionAggregator,
    load_silo_year,
    open_indicator_dataset,
)
from src.paths import DATA_PROCESSED
from src.processing.yield_stats import BROADACRE_ZONES, REGION_MAPPING_CSV

BLOCK_DIR: Path = DATA_PROCESSED / "evt" / "blocks"

# SPI probabilities are clipped to [1e-6, 1 - 1e-6] in src/indicators/drought.py.
SPI_BOUND: float = float(stats.norm.ppf(1 - 1e-6))


class BlockVariable(NamedTuple):
    name: str
    role: str  # "core" (fitted with the GEV) or "screen" (screened only)
    sign: int  # fitted value = sign * physical value
    first: int  # first and last block
    last: int
    months: tuple[int, ...]  # calendar months of the block
    lower: float | None  # hard bounds on the fitted scale
    upper: float | None
    units: str
    description: str
    exclusion: str = ""  # reason it is not fitted, whatever the screen says


_APR_OCT = (4, 5, 6, 7, 8, 9, 10)
_NOT_A_MAXIMUM = "count of days beyond a threshold, not the maximum of a block"

BLOCK_VARIABLES: dict[str, BlockVariable] = {
    v.name: v
    for v in (
        BlockVariable(
            "cdd_apr_oct",
            "core",
            1,
            1961,
            2024,
            _APR_OCT,
            0.0,
            214.0,
            "days",
            "Longest run of days with rain < 1 mm, Apr–Oct",
        ),
        BlockVariable(
            "txx_sep_oct",
            "core",
            1,
            1961,
            2024,
            (9, 10),
            None,
            None,
            "degC",
            "Maximum daily maximum temperature, Sep–Oct",
        ),
        BlockVariable(
            "tnn_aug_oct",
            "core",
            -1,
            1961,
            2024,
            (8, 9, 10),
            None,
            None,
            "degC",
            "Minimum daily minimum temperature, Aug–Oct",
        ),
        BlockVariable(
            "ehf_max_jul_jun",
            "core",
            1,
            1961,
            2023,
            (7, 8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6),
            0.0,
            None,
            "degC2",
            "Maximum Excess Heat Factor, Jul–Jun",
        ),
        BlockVariable(
            "spi3_min_apr_oct",
            "screen",
            -1,
            1961,
            2024,
            _APR_OCT,
            -SPI_BOUND,
            SPI_BOUND,
            "1",
            "Minimum monthly SPI-3, Apr–Oct",
            "already a standard-normal transform of a fitted distribution",
        ),
        BlockVariable(
            "hot_days_gt30_sep_oct",
            "screen",
            1,
            1961,
            2024,
            (9, 10),
            0.0,
            61.0,
            "days",
            "Days with maximum temperature > 30 °C, Sep–Oct",
            _NOT_A_MAXIMUM,
        ),
        BlockVariable(
            "frost_days_lt2_aug_oct",
            "screen",
            1,
            1961,
            2024,
            (8, 9, 10),
            0.0,
            92.0,
            "days",
            "Days with minimum temperature < 2 °C, Aug–Oct",
            _NOT_A_MAXIMUM,
        ),
    )
}


def broadacre_codes() -> set[str]:
    """AAGIS codes of the 20 broadacre regions."""
    rm = pd.read_csv(REGION_MAPPING_CSV, dtype={"aagis_code": str})
    return set(rm.loc[rm["zone"].isin(BROADACRE_ZONES), "aagis_code"])


# ---------------------------------------------------------------------------
# One block, on the physical scale
# ---------------------------------------------------------------------------


class _Cells:
    """Samples the cropping cells from any grid, matching each grid once."""

    def __init__(self, cells: pd.DataFrame):
        self.cells = cells
        self._agg: dict[tuple, RegionAggregator] = {}

    def index(self, da) -> tuple[np.ndarray, np.ndarray]:
        lat, lon = da["lat"].values, da["lon"].values
        key = (lat.size, lon.size, float(lat[0]), float(lon[0]))
        if key not in self._agg:
            self._agg[key] = RegionAggregator(self.cells, lat, lon)
        return self._agg[key].li, self._agg[key].lo

    def __call__(self, da: xr.DataArray) -> np.ndarray:
        li, lo = self.index(da)
        return np.asarray(da.values)[..., li, lo]


def daily_block_extreme(
    variable: str,
    year: int,
    months: tuple[int, ...],
    sample: _Cells,
    kind: str,
    loader: Callable | None = None,
) -> np.ndarray:
    """Maximum or minimum daily value over the months of one year, per cell.

    NaN where any day of the window is missing. The grid is read in chunks and
    reduced to the cropping cells at once.
    """
    if kind not in ("max", "min"):
        raise ValueError(f"kind must be 'max' or 'min', got {kind!r}")
    da = (loader or load_silo_year)(variable, year)
    in_window = np.isin(pd.DatetimeIndex(da["time"].values).month, months)
    days = np.flatnonzero(in_window)
    expected = sum(pd.Period(f"{year}-{m:02d}").days_in_month for m in months)
    if days.size != expected or np.ptp(days) != days.size - 1:
        raise ValueError(f"{variable} {year}: {days.size} window days, not {expected}")
    li, lo = sample.index(da)
    reduce = np.maximum if kind == "max" else np.minimum  # both propagate NaN
    out = None
    for start in range(days[0], days[-1] + 1, READ_CHUNK_DAYS):
        stop = min(start + READ_CHUNK_DAYS, days[-1] + 1)
        block = np.asarray(da.isel(time=slice(start, stop)).values)[:, li, lo]
        ext = reduce.reduce(block, axis=0)
        out = ext if out is None else reduce(out, ext)
    return out


def _file_block(path: Path, name: str, sample: _Cells, months=None) -> np.ndarray:
    with open_indicator_dataset(path) as ds:
        da = ds[name]
        return sample(da if months is None else da.sel(month=list(months)))


def physical_block(var: BlockVariable, block: int, sample: _Cells) -> np.ndarray:
    """Per-cell value of one variable in one block, in physical units."""
    ind = INDICATORS_DIR
    if var.name == "txx_sep_oct":
        return daily_block_extreme(TMAX, block, var.months, sample, "max")
    if var.name == "tnn_aug_oct":
        return daily_block_extreme(TMIN, block, var.months, sample, "min")
    if var.name == "cdd_apr_oct":
        stem = f"cdd_growing_season_{block}"
        return _file_block(ind / "drought" / "cdd" / f"{stem}.nc", stem, sample)
    if var.name == "spi3_min_apr_oct":
        stem = f"spi3_{block}"
        path = ind / "drought" / "spi" / f"{stem}.nc"
        return _file_block(path, stem, sample, var.months).min(axis=0)
    if var.name == "ehf_max_jul_jun":
        halves = [
            _file_block(
                ind / "ehf" / "monthly" / f"{year}.ehf_monthly.nc",
                "ehf_max",
                sample,
                months,
            ).max(axis=0)
            for year, months in ((block, range(7, 13)), (block + 1, range(1, 7)))
        ]
        return np.maximum(*halves)
    path = ind / "flowering_stress" / "annual" / f"{block}.flowering_stress.nc"
    return _file_block(path, var.name, sample)


# ---------------------------------------------------------------------------
# Whole series
# ---------------------------------------------------------------------------


def build_block_series(
    var: BlockVariable,
    cells: pd.DataFrame,
    progress: Callable[[int], None] | None = None,
) -> xr.DataArray:
    """(block, cell) float32 series on the fitted scale (`sign` applied)."""
    sample = _Cells(cells)
    blocks = np.arange(var.first, var.last + 1)
    values = np.full((blocks.size, len(cells)), np.nan, dtype=np.float32)
    for i, block in enumerate(blocks):
        values[i] = var.sign * physical_block(var, int(block), sample)
        if progress:
            progress(int(block))
    return xr.DataArray(
        values,
        dims=("block", "cell"),
        name=var.name,
        coords={
            "block": blocks,
            "lat": ("cell", cells["lat"].to_numpy(dtype=float)),
            "lon": ("cell", cells["lon"].to_numpy(dtype=float)),
            "aagis_code": ("cell", cells["aagis_code"].astype(int).to_numpy()),
        },
        attrs={
            "long_name": var.description,
            "physical_units": var.units,  # not "units": days must not be decoded
            "sign": var.sign,
            "role": var.role,
        },
    )


def block_path(name: str) -> Path:
    return BLOCK_DIR / f"{name}.nc"


def save_block_series(da: xr.DataArray) -> Path:
    path = block_path(da.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".nc.part")
    da.to_netcdf(tmp, encoding={da.name: {"zlib": True, "complevel": 4}})
    tmp.replace(path)
    return path


def load_block_series(name: str) -> xr.DataArray:
    """Read a persisted block series into memory (fitted scale)."""
    with open_indicator_dataset(block_path(name)) as ds:
        return ds[name].load()


def on_bound(values: np.ndarray, var: BlockVariable, tol: float = 1e-4) -> np.ndarray:
    """True where a block sits on a hard bound of the variable."""
    hit = np.zeros(np.shape(values), dtype=bool)
    if var.lower is not None:
        hit |= values <= var.lower + tol
    if var.upper is not None:
        hit |= values >= var.upper - tol
    return hit


__all__ = [
    "BLOCK_DIR",
    "SPI_BOUND",
    "BlockVariable",
    "BLOCK_VARIABLES",
    "broadacre_codes",
    "daily_block_extreme",
    "physical_block",
    "build_block_series",
    "block_path",
    "save_block_series",
    "load_block_series",
    "on_bound",
]
