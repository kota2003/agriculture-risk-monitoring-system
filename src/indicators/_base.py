"""
src/indicators/_base.py — Shared helpers for the Phase 04 indicator library.

Provides:
  - GROWING_WINDOWS: per-crop / per-zone growing-season month definitions.
  - SILO variable name constants reused across indicator modules.
  - load_silo_year(): open one annual SILO NetCDF and return masked values
    for a specified variable.
  - get_cropping_cells(): load the cell-region map (parquet) to obtain the
    list of active broadacre cropping cells and their lat/lon/region codes.
  - cos_lat_weights(): compute cos(latitude) area-weights for a set of cells.

Design notes (scope §3.6, §5.1):
  - All indicators are computed at SILO grid resolution BEFORE any region
    aggregation.  Region-level series are derived products (area-weighted
    means / distributional summaries) produced by the calling script, not
    here.
  - Growing-season windows follow Australian broadacre conventions:
      * Winter crops (wheat, barley, canola) — April to October (months 4-10).
        Every seasonal indicator of the project uses this window in every
        region, Queensland included.
      * QLD summer crops (region codes 3xx) — September to February (months
        9-12 + 1-2 of the following calendar year).  Defined for summer crops,
        which are outside the scope of the project; no indicator uses it.
  - Task F decision (Phase 04 s01): t005 mask is the primary analysis mask;
    t010 is retained for a lightweight robustness check after all indicators
    are computed; t020 is not used.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

import numpy as np
import pandas as pd
import xarray as xr

from src.paths import DATA_PROCESSED

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

SILO_PROCESSED_DIR: Path = DATA_PROCESSED / "silo"
CROPPING_MASK_NC: Path = DATA_PROCESSED / "cropping_mask.nc"
CELL_REGION_MAP: Path = DATA_PROCESSED / "silo_cell_region_map.parquet"
INDICATORS_DIR: Path = DATA_PROCESSED / "indicators"

CROPPING_MASK_VAR: str = "cropping_mask_t005"

# ---------------------------------------------------------------------------
# SILO variable names (as stored in the processed NetCDFs)
# ---------------------------------------------------------------------------

TMAX: str = "max_temp"
TMIN: str = "min_temp"
RAIN: str = "daily_rain"
EVAP: str = "evap_pan"
VP: str = "vp"
RAD: str = "radiation"

# ---------------------------------------------------------------------------
# Growing-season window definitions
# ---------------------------------------------------------------------------


class GrowingWindow(NamedTuple):
    """Month indices for a growing season.

    months_yr0: list of months in the base calendar year (1-12).
    months_yr1: list of months carried into the *following* calendar year
                (empty for purely within-year seasons).
    cross_year: True when the season spans a year boundary (e.g. Sep-Feb).
    label: short human-readable label for output column names.
    """

    months_yr0: list[int]
    months_yr1: list[int]
    cross_year: bool
    label: str


# Southern winter-crop season: April – October (within one calendar year).
_SOUTHERN_WINTER = GrowingWindow(
    months_yr0=list(range(4, 11)),  # [4,5,6,7,8,9,10]
    months_yr1=[],
    cross_year=False,
    label="apr_oct",
)

# QLD summer-dominant season: September – February (spans year boundary).
# Convention: "year" of this season = the calendar year of the September start.
_QLD_SUMMER = GrowingWindow(
    months_yr0=list(range(9, 13)),  # [9,10,11,12]
    months_yr1=[1, 2],  # Jan-Feb of following year
    cross_year=True,
    label="sep_feb",
)

# Critical sub-season windows (shared across indicators for flowering risk).
_WHEAT_FLOWERING = GrowingWindow(
    months_yr0=[9, 10],
    months_yr1=[],
    cross_year=False,
    label="sep_oct",
)
_CANOLA_FLOWERING = GrowingWindow(
    months_yr0=[8, 9],
    months_yr1=[],
    cross_year=False,
    label="aug_sep",
)

# QLD region codes (first digit = 3 → state code for Queensland).
# Used to select the summer-dominant window for QLD regions.
QLD_REGION_CODES: frozenset[str] = frozenset(str(c) for c in range(300, 400))


def get_growing_window(region_code: str | int) -> GrowingWindow:
    """Return the primary growing-season window for a given AAGIS region code.

    Parameters
    ----------
    region_code:
        3-digit AAGIS region code (e.g. 322 for QLD Western Downs).

    Returns
    -------
    GrowingWindow named-tuple with month lists and a cross_year flag.
    """
    if str(int(region_code)) in QLD_REGION_CODES:
        return _QLD_SUMMER
    return _SOUTHERN_WINTER


# Expose named windows for external access / documentation.
GROWING_WINDOWS: dict[str, GrowingWindow] = {
    "southern_winter": _SOUTHERN_WINTER,
    "qld_summer": _QLD_SUMMER,
    "wheat_flowering": _WHEAT_FLOWERING,
    "canola_flowering": _CANOLA_FLOWERING,
}

# ---------------------------------------------------------------------------
# Cell / mask helpers
# ---------------------------------------------------------------------------


def get_cropping_cells() -> pd.DataFrame:
    """Load the cell-region map for the t005 broadacre cropping mask.

    Returns a DataFrame with columns:
        lat, lon, aagis_code (str), lat_idx, lon_idx

    The cell-region map was produced by Phase 02 silo_region_aggregation.py
    and covers the 28,577 active cropping cells (t005 threshold).

    Raises
    ------
    FileNotFoundError if the parquet file has not been produced yet.
    """
    if not CELL_REGION_MAP.exists():
        raise FileNotFoundError(
            f"Cell-region map not found: {CELL_REGION_MAP}\n"
            "Run Phase 02 s04a (silo_region_aggregation) first."
        )
    df = pd.read_parquet(CELL_REGION_MAP)
    # Ensure aagis_code is a string (consistent with region_aggregation.py).
    if "aagis_code" in df.columns:
        df["aagis_code"] = df["aagis_code"].astype(str)
    return df


def cos_lat_weights(lats: np.ndarray) -> np.ndarray:
    """Cosine-of-latitude area weights (normalised to sum=1 within the array).

    Parameters
    ----------
    lats: 1-D array of latitudes in decimal degrees.

    Returns
    -------
    1-D array of weights, same length as lats, summing to 1.
    """
    w = np.cos(np.deg2rad(lats))
    return w / w.sum()


# ---------------------------------------------------------------------------
# SILO loader
# ---------------------------------------------------------------------------


def load_silo_year(variable: str, year: int) -> xr.DataArray:
    """Open the processed (masked) SILO NetCDF for one variable and year.

    Parameters
    ----------
    variable: SILO variable name (e.g. ``TMAX``, ``TMIN``, ``RAIN``).
    year: calendar year (1961-2024; evap_pan from 1970).

    Returns
    -------
    xr.DataArray with dims (time, lat, lon), daily frequency.
    Masked cells contain NaN (applied during Phase 01 ingestion).

    Raises
    ------
    FileNotFoundError if the processed file does not exist.
    """
    nc_path = SILO_PROCESSED_DIR / variable / f"{year}.{variable}.nc"
    if not nc_path.exists():
        raise FileNotFoundError(f"SILO processed file not found: {nc_path}")
    ds = xr.open_dataset(nc_path)
    # The variable name inside the NetCDF matches the directory name.
    da = ds[variable]
    return da


# ---------------------------------------------------------------------------
# Reading persisted indicator files
# ---------------------------------------------------------------------------
#
# Count indicators (frost days, CDD, heatwave days, ...) carry the attribute
# units = "days". Depending on the xarray version, open_dataset() decodes such
# variables into timedelta64 (nanoseconds), which silently corrupts every
# statistic computed from them. Always open persisted indicator files through
# these helpers.


def open_indicator_dataset(path: Path) -> xr.Dataset:
    """Open a persisted indicator NetCDF without timedelta decoding."""
    return xr.open_dataset(path, decode_timedelta=False)


def open_indicator_dataarray(path: Path) -> xr.DataArray:
    """Open a single-variable indicator NetCDF without timedelta decoding."""
    return xr.open_dataarray(path, decode_timedelta=False)


# ---------------------------------------------------------------------------
# Cell subset I/O (shared by indicators that must not load the full grid)
# ---------------------------------------------------------------------------
#
# The masked SILO files carry the full continental grid (681 x 841), of which
# only the cropping cells are finite. Indicators that need many years of daily
# data work on a (n_days, n_cells) matrix of those cells, read in time chunks.

READ_CHUNK_DAYS: int = 73  # the SILO NetCDF time-chunk size


def finite_cell_index(variable: str, year: int, loader=None) -> np.ndarray:
    """Flat (lat*lon) indices of cells with any finite value in one SILO year.

    `loader` defaults to `load_silo_year`; callers pass their own module's
    reference so tests can substitute synthetic data.
    """
    loader = load_silo_year if loader is None else loader
    da = loader(variable, year)
    nlat, nlon = da.sizes["lat"], da.sizes["lon"]
    finite = np.zeros(nlat * nlon, dtype=bool)
    for start in range(0, da.sizes["time"], READ_CHUNK_DAYS):
        block = np.asarray(da.isel(time=slice(start, start + READ_CHUNK_DAYS)).values)
        finite |= np.isfinite(block.reshape(block.shape[0], -1)).any(axis=0)
    return np.flatnonzero(finite)


def read_cells(
    variable: str,
    year: int,
    flat_idx: np.ndarray,
    n_days: int | None = None,
    loader=None,
) -> tuple[np.ndarray, np.ndarray]:
    """Daily values of one SILO variable at the given flat cell indices.

    Returns (values, times): values is (n_days, n_cells) float32. `n_days`
    limits the read to the first days of the year. Time is read in chunks so
    a full-year float64 grid is never held in memory.
    """
    loader = load_silo_year if loader is None else loader
    da = loader(variable, year)
    total = da.sizes["time"]
    n_days = total if n_days is None else min(n_days, total)
    out = np.empty((n_days, flat_idx.size), dtype=np.float32)
    for start in range(0, n_days, READ_CHUNK_DAYS):
        stop = min(start + READ_CHUNK_DAYS, n_days)
        block = np.asarray(da.isel(time=slice(start, stop)).values)
        out[start:stop] = block.reshape(stop - start, -1)[:, flat_idx]
    return out, da.time.values[:n_days]


def scatter_to_grid(
    values: np.ndarray, flat_idx: np.ndarray, nlat: int, nlon: int, dtype=np.float32
) -> np.ndarray:
    """Place (..., n_cells) values onto a (..., nlat, nlon) grid."""
    lead = values.shape[:-1]
    grid = np.full(lead + (nlat * nlon,), np.nan, dtype=dtype)
    grid[..., flat_idx] = values
    return grid.reshape(lead + (nlat, nlon))


# ---------------------------------------------------------------------------
# Cell -> region aggregation (shared by every indicator script)
# ---------------------------------------------------------------------------

REGION_STATS: tuple[str, ...] = ("mean", "p10", "p25", "p50", "p75", "p90", "std")


def _nearest_index(grid_coord: np.ndarray, values: np.ndarray) -> np.ndarray:
    grid_coord = np.asarray(grid_coord, dtype=float)
    return np.abs(grid_coord[:, None] - np.asarray(values, float)[None, :]).argmin(0)


class RegionAggregator:
    """Aggregate gridded indicator values over the cropping cells of each region.

    Definition used by every Phase 04 indicator: cells are matched to the
    nearest grid point once; for each AAGIS region, `mean` is the
    cos(latitude)-weighted mean over cells with a finite value, and the
    percentiles (linear interpolation) and `std` (population, ddof = 0) are
    unweighted over the same cells. `n_cells` counts those cells.
    """

    def __init__(self, cells: pd.DataFrame, lat: np.ndarray, lon: np.ndarray):
        self.li = _nearest_index(lat, cells["lat"].to_numpy())
        self.lo = _nearest_index(lon, cells["lon"].to_numpy())
        self.codes = cells["aagis_code"].astype(str).to_numpy()
        self.lats = cells["lat"].to_numpy(dtype=float)
        self.regions = sorted(set(self.codes))
        self.members = {c: np.flatnonzero(self.codes == c) for c in self.regions}

    @classmethod
    def for_grid(cls, cells: pd.DataFrame, da: xr.DataArray) -> "RegionAggregator":
        return cls(cells, da["lat"].values, da["lon"].values)

    def sample(self, grid) -> np.ndarray:
        """Cell values from a (..., lat, lon) array: shape (..., n_cells)."""
        return np.asarray(grid)[..., self.li, self.lo]

    def summarise(
        self, grid, stats: tuple[str, ...] = ("mean",), keep_empty: bool = False
    ) -> list[dict]:
        """One dict per region: aagis_code, n_cells and the requested stats.

        Regions with no finite cell are dropped, or returned with NaN stats
        and n_cells = 0 when `keep_empty` is True.
        """
        unknown = set(stats) - set(REGION_STATS)
        if unknown:
            raise ValueError(f"unknown region stats: {sorted(unknown)}")
        vals = self.sample(grid)
        if not np.issubdtype(vals.dtype, np.number) or np.issubdtype(
            vals.dtype, np.timedelta64
        ):
            raise TypeError(
                f"region aggregation needs numeric values, got {vals.dtype}; "
                "open indicator files with open_indicator_dataset()"
            )
        rows = []
        for code in self.regions:
            idx = self.members[code]
            v = vals[idx]
            ok = np.isfinite(v)
            if not ok.any():
                if keep_empty:
                    rows.append(
                        {"aagis_code": code, "n_cells": 0} | {s: np.nan for s in stats}
                    )
                continue
            v = v[ok].astype(float)
            row = {"aagis_code": code, "n_cells": int(ok.sum())}
            for s in stats:
                if s == "mean":
                    row[s] = float(np.sum(cos_lat_weights(self.lats[idx][ok]) * v))
                elif s == "std":
                    row[s] = float(np.std(v))
                else:
                    row[s] = float(np.percentile(v, float(s[1:])))
            rows.append(row)
        return rows


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

__all__ = [
    # Paths
    "SILO_PROCESSED_DIR",
    "CROPPING_MASK_NC",
    "CELL_REGION_MAP",
    "INDICATORS_DIR",
    "CROPPING_MASK_VAR",
    # Variable name constants
    "TMAX",
    "TMIN",
    "RAIN",
    "EVAP",
    "VP",
    "RAD",
    # Growing windows
    "GrowingWindow",
    "GROWING_WINDOWS",
    "QLD_REGION_CODES",
    "get_growing_window",
    # Helpers
    "get_cropping_cells",
    "cos_lat_weights",
    "load_silo_year",
    "open_indicator_dataset",
    "open_indicator_dataarray",
    # Cell subset I/O
    "READ_CHUNK_DAYS",
    "finite_cell_index",
    "read_cells",
    "scatter_to_grid",
    # Region aggregation
    "REGION_STATS",
    "RegionAggregator",
]
