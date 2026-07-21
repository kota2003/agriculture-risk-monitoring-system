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
      * Southern winter crops (wheat, barley, canola) — April to October
        (months 4-10), applicable to all Wheat-Sheep and High-Rainfall zones
        EXCEPT QLD-dominant regions.
      * QLD summer-dominant zone (region codes 3xx) — September to February
        (months 9-12 + 1-2 of the following calendar year).  This is handled
        by returning a pair of month-lists and a `cross_year` flag.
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
]
