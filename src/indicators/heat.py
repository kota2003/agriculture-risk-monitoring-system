"""
src/indicators/heat.py — Heat-related climate indicators (Phase 04).

Implements:
  - GDD (Growing Degree Days): daily heat accumulation above a base
    temperature, accumulated over the growing season.  Standard agronomy
    definition used for Australian broadacre cereals and oilseeds.

Planned (Phase 04 later steps):
  - EHF (Excess Heat Factor): Nairn & Fawcett (2015) heatwave indicator.

All indicators are computed at SILO grid resolution (individual cell
time-series), consistent with scope §3.6 and §5.1.  Region-level
aggregation and distributional summaries are handled by the calling
script (phase04_s01_gdd_grid.py), not here.

References
----------
Growing Degree Days:
  - McMaster, G.S. & Wilhelm, W.W. (1997). Growing degree-days: one equation,
    two interpretations. Agricultural and Forest Meteorology, 87(4), 291-300.
  - GRDC (2020). Wheat growing guide — thermal time requirements.
    https://grdc.com.au/

Base temperatures (Tbase) used:
  - Wheat / barley / canola: 0 °C  (widely used Australian standard;
    McMaster & Wilhelm; GRDC guides).
  - Alternative Tbase 5 °C and 10 °C are accepted as parameters so
    sensitivity can be explored.

EHF reference (planned):
  - Nairn, J.R. & Fawcett, R.G. (2015). The excess heat factor: a metric
    for heatwave intensity and its use in classifying heatwave severity.
    International Journal of Environmental Research and Public Health, 12(1).
"""

from __future__ import annotations

import xarray as xr

from src.indicators._base import (
    TMAX,
    TMIN,
    GrowingWindow,
    load_silo_year,
)

# ---------------------------------------------------------------------------
# GDD base temperatures
# ---------------------------------------------------------------------------

TBASE_CEREALS: float = 0.0  # °C — wheat, barley (Australian standard)
TBASE_CANOLA: float = 0.0  # °C — canola (same floor; literature varies 0–5)
TBASE_DEFAULT: float = TBASE_CEREALS


# ---------------------------------------------------------------------------
# Daily GDD computation
# ---------------------------------------------------------------------------


def daily_gdd(
    tmax: xr.DataArray,
    tmin: xr.DataArray,
    tbase: float = TBASE_DEFAULT,
    tcap: float | None = None,
) -> xr.DataArray:
    """Compute daily Growing Degree Days at each grid cell.

    GDD_daily = max(T_mean - Tbase, 0)
    where T_mean = (tmax + tmin) / 2.

    An optional upper cap (tcap) can be applied: temperatures above tcap are
    capped before averaging.  Not applied by default (tcap=None).

    Parameters
    ----------
    tmax:
        Daily maximum temperature DataArray (°C), dims (time, lat, lon).
    tmin:
        Daily minimum temperature DataArray (°C), dims (time, lat, lon).
    tbase:
        Base temperature below which no heat accumulation occurs (°C).
        Default 0.0 °C (Australian broadacre cereal standard).
    tcap:
        Optional upper temperature cap (°C).  If provided, tmax and tmin
        values exceeding tcap are replaced by tcap before the mean is taken.
        Default None (no cap applied).

    Returns
    -------
    xr.DataArray of daily GDD values >= 0, same dims as input.
    """
    if tcap is not None:
        tmax = tmax.clip(max=tcap)
        tmin = tmin.clip(max=tcap)

    t_mean = (tmax + tmin) / 2.0
    gdd = (t_mean - tbase).clip(min=0.0)
    gdd.attrs["units"] = "°C·day"
    gdd.attrs["long_name"] = "Daily Growing Degree Days"
    gdd.attrs["tbase"] = tbase
    if tcap is not None:
        gdd.attrs["tcap"] = tcap
    return gdd


# ---------------------------------------------------------------------------
# Growing-season GDD accumulation for one year
# ---------------------------------------------------------------------------


def gdd_growing_season(
    year: int,
    window: GrowingWindow,
    tbase: float = TBASE_DEFAULT,
    tcap: float | None = None,
) -> xr.DataArray:
    """Compute accumulated GDD over the growing season for one year.

    For seasons that do NOT cross a year boundary (cross_year=False), this
    function opens the single SILO year file, subsets to the window months,
    and sums daily GDD.

    For seasons that cross a year boundary (cross_year=True, e.g. QLD
    Sep–Feb), it opens two consecutive SILO files (year and year+1) and
    concatenates before subsetting.

    Convention for cross-year seasons:
        ``year`` refers to the START of the season (e.g. year=2000 →
        Sep 2000 – Feb 2001).  Results are labelled by the start year.

    Parameters
    ----------
    year:
        Calendar year of the season start.
    window:
        GrowingWindow named-tuple (from _base.GROWING_WINDOWS or
        _base.get_growing_window()).
    tbase, tcap:
        Passed through to daily_gdd().

    Returns
    -------
    xr.DataArray of shape (lat, lon) with accumulated GDD for the season.
    Masked cells (outside the cropping area) remain NaN.
    """
    # Load tmax and tmin for the primary year.
    tmax_yr0 = load_silo_year(TMAX, year)
    tmin_yr0 = load_silo_year(TMIN, year)

    if window.cross_year:
        # Load the following year as well.
        tmax_yr1 = load_silo_year(TMAX, year + 1)
        tmin_yr1 = load_silo_year(TMIN, year + 1)
        tmax_full = xr.concat([tmax_yr0, tmax_yr1], dim="time")
        tmin_full = xr.concat([tmin_yr0, tmin_yr1], dim="time")
    else:
        tmax_full = tmax_yr0
        tmin_full = tmin_yr0

    # Compute daily GDD over the full (possibly two-year) time axis.
    gdd_daily = daily_gdd(tmax_full, tmin_full, tbase=tbase, tcap=tcap)

    # Subset to the growing-season months.
    months_yr0 = window.months_yr0
    months_yr1 = window.months_yr1

    if window.cross_year:
        # Select months in year (yr0 months) and months in year+1 (yr1 months).
        mask_yr0 = gdd_daily.time.dt.year == year
        mask_yr1 = gdd_daily.time.dt.year == year + 1
        in_season = (mask_yr0 & gdd_daily.time.dt.month.isin(months_yr0)) | (
            mask_yr1 & gdd_daily.time.dt.month.isin(months_yr1)
        )
    else:
        in_season = gdd_daily.time.dt.month.isin(months_yr0)

    gdd_season = gdd_daily.sel(time=in_season).sum(dim="time", skipna=False)

    # Attach metadata.
    gdd_season.attrs["units"] = "°C·day"
    gdd_season.attrs["long_name"] = f"Accumulated GDD ({window.label}) — {year}"
    gdd_season.attrs["tbase"] = tbase
    gdd_season.attrs["season_year"] = year
    gdd_season.attrs["season_label"] = window.label
    if tcap is not None:
        gdd_season.attrs["tcap"] = tcap

    return gdd_season


# ---------------------------------------------------------------------------
# Cell-level GDD time-series (all years)
# ---------------------------------------------------------------------------


def gdd_timeseries_cells(
    cells,
    years: list[int],
    window: GrowingWindow,
    tbase: float = TBASE_DEFAULT,
    tcap: float | None = None,
):
    """Compute seasonal GDD for each active cropping cell, all years.

    This is the primary function called by the orchestration script.  It
    iterates over years, calls gdd_growing_season(), and samples the result
    at the active cell lat/lon indices.

    Parameters
    ----------
    cells:
        DataFrame from _base.get_cropping_cells() with columns
        [lat, lon, aagis_code, lat_idx, lon_idx].
    years:
        List of calendar years to process.
    window:
        GrowingWindow (normally the southern-winter window for most regions;
        QLD regions should be handled separately if mixed windows are needed).
    tbase, tcap:
        Passed through to gdd_growing_season().

    Returns
    -------
    DataFrame with columns [year, lat, lon, aagis_code, gdd_season].
    One row per (year × cell).
    """
    import pandas as pd  # noqa: PLC0415 — local import to keep module lightweight

    records = []
    for year in years:
        try:
            da = gdd_growing_season(year, window, tbase=tbase, tcap=tcap)
        except FileNotFoundError as exc:
            import warnings

            warnings.warn(str(exc), stacklevel=2)
            continue

        # Sample the DataArray at cell lat/lon values.
        # Use .sel with coordinate values (robust to axis ordering — same
        # approach as silo_region_aggregation.resolve_cell_grid_indices).
        lat_vals = xr.DataArray(cells["lat"].values, dims="cell")
        lon_vals = xr.DataArray(cells["lon"].values, dims="cell")
        sampled = da.sel(lat=lat_vals, lon=lon_vals, method="nearest").values

        df_year = cells[["lat", "lon", "aagis_code"]].copy()
        df_year["year"] = year
        df_year["gdd_season"] = sampled
        records.append(df_year)

    if not records:
        return pd.DataFrame(columns=["year", "lat", "lon", "aagis_code", "gdd_season"])

    result = pd.concat(records, ignore_index=True)
    result["year"] = result["year"].astype(int)
    result["gdd_season"] = result["gdd_season"].astype(float)
    return result[["year", "lat", "lon", "aagis_code", "gdd_season"]]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

__all__ = [
    "TBASE_CEREALS",
    "TBASE_CANOLA",
    "TBASE_DEFAULT",
    "daily_gdd",
    "gdd_growing_season",
    "gdd_timeseries_cells",
]
