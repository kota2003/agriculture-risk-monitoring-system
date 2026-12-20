"""
src/indicators/heat.py — Heat-related climate indicators (Phase 04).

Implements:
  - GDD (Growing Degree Days): daily heat accumulation above a base
    temperature, accumulated over the growing season.  Standard agronomy
    definition used for Australian broadacre cereals and oilseeds.

  - EHF (Excess Heat Factor): Nairn & Fawcett (2015) heatwave indicator,
    a summer-half-year heatwave measure (see the EHF section below).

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

EHF reference:
  - Nairn, J.R. & Fawcett, R.G. (2015). The excess heat factor: a metric
    for heatwave intensity and its use in classifying heatwave severity.
    International Journal of Environmental Research and Public Health, 12(1).
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import xarray as xr

from src.indicators._base import (
    TMAX,
    TMIN,
    GrowingWindow,
    load_silo_year,
)

# ---------------------------------------------------------------------------
# EHF — Excess Heat Factor
# ---------------------------------------------------------------------------
#
# Nairn, J.R. & Fawcett, R.G. (2015). The excess heat factor: a metric for
# heatwave intensity and its use in classifying heatwave severity.
# International Journal of Environmental Research and Public Health, 12(1).
#
# Definition as in Nairn & Fawcett (2015), Section 2:
#   T_mean_daily = (tmax + tmin) / 2
#   T95          = 95th percentile of daily T_mean over 1971-2000, all days of
#                  the year pooled (one threshold per grid cell, not per month)
#   For a three-day period (TDP) of days i-2, i-1, i (indexed here by its last
#   day i):
#     EHI_sig  = mean(T_mean, i-2..i) - T95
#     EHI_accl = mean(T_mean, i-2..i) - mean(T_mean over the 30 days before
#                the TDP, i.e. i-32..i-3)
#     EHF      = EHI_sig x max(1, EHI_accl)        (units: degC^2)
#   A heatwave is a TDP with EHF > 0; every day of such a TDP is a heatwave
#   day. A single hot day is not a heatwave.
#
# Because T95 is a year-round threshold, EHF heatwaves essentially occur only
# in the summer half-year (the source paper says so explicitly). EHF is
# therefore a summer heatwave measure, not a winter-crop heat-stress index;
# crop-stage heat and frost are in src/indicators/flowering_stress.py.
#
# Simplification: SILO's daily tmax and tmin are combined for the same date;
# the source pairs a day's maximum with the following morning's minimum
# (9 am to 9 am). This shifts T_mean by part of a day and is not corrected.
#
# History: until Phase 04 Step 06 the implementation used the 90th percentile
# over 1961-1990 and counted only the last day of each positive TDP. Both were
# changed to the source definition in Step 06 (PROJECT_LOG).

EHF_BASELINE_START: int = 1971
EHF_BASELINE_END: int = 2000
EHF_THRESHOLD_PERCENTILE: float = 95.0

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
# EHF memory model (Phase 04 s05 repair)
# ---------------------------------------------------------------------------
#
# The masked SILO files carry the full continental grid (681 x 841 cells), of
# which only the broadacre cropping cells (28,577 at t005) are finite.  The
# original implementation materialised full-grid float64 arrays for every
# baseline year (~45 GB for the threshold) and looped over days on the full grid, which
# raised MemoryError on real data.  All EHF work is now done on a
# (n_days, n_cells) float32 matrix of the finite cells only, with time read in
# chunks; results are scattered back onto the (lat, lon) grid (NaN elsewhere).
#
# The Step 05 repair changed memory use only. One behavioural change: a cell
# whose T_mean is NaN yields NaN EHF instead of 0.0 (the old grid-wide loop
# wrote 0.0 into masked cells).

_READ_CHUNK_DAYS: int = 73  # matches the SILO NetCDF time-chunk size
_PCTL_CELL_CHUNK: int = 2000


def _finite_cell_index(variable: str, year: int) -> np.ndarray:
    """Flat (lat*lon) indices of cells with any finite value in one SILO year."""
    da = load_silo_year(variable, year)
    nlat, nlon = da.sizes["lat"], da.sizes["lon"]
    finite = np.zeros(nlat * nlon, dtype=bool)
    for start in range(0, da.sizes["time"], _READ_CHUNK_DAYS):
        block = np.asarray(da.isel(time=slice(start, start + _READ_CHUNK_DAYS)).values)
        finite |= np.isfinite(block.reshape(block.shape[0], -1)).any(axis=0)
    return np.flatnonzero(finite)


def _tmean_cells(
    year: int, flat_idx: np.ndarray, n_days: int | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Daily T_mean (°C) at the given flat cell indices.

    Returns (values, times): values has shape (n_days, n_cells), float32.
    Time is read in chunks so a full-year float64 grid is never held.
    `n_days` limits the read to the first days of the year.
    """
    tmax = load_silo_year(TMAX, year)
    tmin = load_silo_year(TMIN, year)
    n_days = tmax.sizes["time"] if n_days is None else min(n_days, tmax.sizes["time"])
    out = np.empty((n_days, flat_idx.size), dtype=np.float32)
    for start in range(0, n_days, _READ_CHUNK_DAYS):
        sl = slice(start, min(start + _READ_CHUNK_DAYS, n_days))
        hi = np.asarray(tmax.isel(time=sl).values)
        lo = np.asarray(tmin.isel(time=sl).values)
        n = hi.shape[0]
        out[start : start + n] = (
            hi.reshape(n, -1)[:, flat_idx] + lo.reshape(n, -1)[:, flat_idx]
        ) / 2.0
    return out, tmax.time.values[:n_days]


def _scatter_to_grid(
    values: np.ndarray, flat_idx: np.ndarray, nlat: int, nlon: int
) -> np.ndarray:
    """Place (..., n_cells) values onto a (..., nlat, nlon) grid, NaN elsewhere."""
    lead = values.shape[:-1]
    grid = np.full(lead + (nlat * nlon,), np.nan, dtype=np.float32)
    grid[..., flat_idx] = values
    return grid.reshape(lead + (nlat, nlon))


def _window_mean(
    csum: np.ndarray, ccount: np.ndarray, start: np.ndarray, stop: np.ndarray
) -> np.ndarray:
    """NaN-aware mean over rows [start, stop) for each target row, via cumsums.

    Rows whose window starts before index 0 are returned as NaN.
    """
    ok = start >= 0
    s0 = np.where(ok, start, 0)
    total = csum[stop] - csum[s0]
    count = ccount[stop] - ccount[s0]
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = total / count
    mean[count == 0] = np.nan
    mean[~ok] = np.nan
    return mean


def _ehf_from_tmean(
    tmean_prev: np.ndarray, tmean_curr: np.ndarray, threshold_cells: np.ndarray
) -> np.ndarray:
    """Vectorised daily EHF for one year on a (n_days, n_cells) matrix.

    tmean_prev supplies the warm-up (NaN-filled when the prior year is absent).
    T3day  = mean of days i-2..i;   T30day = mean of days i-32..i-3.
    EHI_sig = T3day - threshold;  EHI_accl = T3day - T30day.
    EHF = max(1, EHI_accl) * EHI_sig where EHI_sig > 0, else 0; NaN where
    EHI_sig is NaN.
    """
    tm = np.concatenate([tmean_prev, tmean_curr], axis=0).astype(np.float64)
    n_prev, n_curr = tmean_prev.shape[0], tmean_curr.shape[0]
    valid = np.isfinite(tm)
    csum = np.zeros((tm.shape[0] + 1, tm.shape[1]))
    csum[1:] = np.cumsum(np.where(valid, tm, 0.0), axis=0)
    ccount = np.zeros_like(csum)
    ccount[1:] = np.cumsum(valid, axis=0)
    del tm, valid

    i = np.arange(n_prev, n_prev + n_curr)
    t3 = _window_mean(csum, ccount, i - 2, i + 1)
    t30 = _window_mean(csum, ccount, i - 32, i - 2)

    ehi_sig = t3 - threshold_cells[np.newaxis, :]
    ehi_accl = t3 - t30
    ehf = np.where(ehi_sig > 0, np.maximum(1.0, ehi_accl) * ehi_sig, 0.0)
    ehf[np.isnan(ehi_sig)] = np.nan
    return ehf.astype(np.float32)


def _ehf_cells_for_year(
    year: int, threshold_cells: np.ndarray, flat_idx: np.ndarray, lookahead: int = 0
) -> tuple[np.ndarray, np.ndarray]:
    """Daily EHF (n_days, n_cells) for one year plus its time coordinate.

    The prior year supplies the 30-day warm-up (NaN when absent). With
    `lookahead` > 0 the first days of the next year are appended (EHF and
    times both extend past 31 December), so that heatwave days at the end of
    the year can see the TDPs that continue into January.
    """
    curr, times = _tmean_cells(year, flat_idx)
    try:
        prev, _ = _tmean_cells(year - 1, flat_idx)
    except FileNotFoundError:
        prev = np.full_like(curr, np.nan)
    if lookahead:
        try:
            nxt, t_next = _tmean_cells(year + 1, flat_idx, n_days=lookahead)
            curr = np.concatenate([curr, nxt], axis=0)
            times = np.concatenate([times, t_next])
        except FileNotFoundError:
            pass
    return _ehf_from_tmean(prev, curr, threshold_cells), times


def heatwave_days_from_ehf(ehf: np.ndarray) -> np.ndarray:
    """Flag heatwave days from daily EHF indexed by the last day of each TDP.

    Day d is a heatwave day when any TDP containing it has EHF > 0, i.e. when
    EHF > 0 at d, d+1 or d+2. Returns float32 1/0 with NaN where EHF is NaN
    at d and no positive TDP covers d. Works along axis 0.
    """
    pos = np.nan_to_num(ehf, nan=0.0) > 0
    hw = pos.copy()
    hw[:-1] |= pos[1:]
    hw[:-2] |= pos[2:]
    out = hw.astype(np.float32)
    out[np.isnan(ehf) & ~hw] = np.nan
    return out


def _threshold_cells(
    threshold: xr.DataArray,
) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Finite threshold cells: (threshold values, flat indices, nlat, nlon)."""
    t_np = np.asarray(threshold.values, dtype=np.float32)
    nlat, nlon = t_np.shape
    flat = t_np.ravel()
    flat_idx = np.flatnonzero(np.isfinite(flat))
    return flat[flat_idx], flat_idx, nlat, nlon


def compute_ehf_threshold(
    baseline_years: list[int],
    percentile: float = EHF_THRESHOLD_PERCENTILE,
) -> xr.DataArray:
    """Compute the EHF threshold: percentile of daily Tmean per grid cell.

    The percentile is taken over all days of all baseline years pooled, as in
    Nairn & Fawcett (2015). See the module-level EHF comment.

    Parameters
    ----------
    baseline_years:
        List of years for the baseline (e.g. list(range(1961, 1991))).
    percentile:
        Percentile of the pooled daily T_mean (default EHF_THRESHOLD_PERCENTILE).

    Returns
    -------
    xr.DataArray with dims (lat, lon), float32.  NaN outside the cells that
    carry SILO data (the cropping mask).
    """
    first = load_silo_year(TMAX, baseline_years[0])
    lat = first.lat.values
    lon = first.lon.values
    flat_idx = _finite_cell_index(TMAX, baseline_years[0])

    n_total = sum(load_silo_year(TMAX, yr).sizes["time"] for yr in baseline_years)
    pooled = np.empty((n_total, flat_idx.size), dtype=np.float32)
    pos = 0
    for yr in baseline_years:
        tm, _ = _tmean_cells(yr, flat_idx)
        pooled[pos : pos + tm.shape[0]] = tm
        pos += tm.shape[0]

    thr_vals = np.empty(flat_idx.size, dtype=np.float32)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        for s in range(0, flat_idx.size, _PCTL_CELL_CHUNK):
            thr_vals[s : s + _PCTL_CELL_CHUNK] = np.nanpercentile(
                pooled[:, s : s + _PCTL_CELL_CHUNK], percentile, axis=0
            )
    del pooled

    thr_da = xr.DataArray(
        _scatter_to_grid(thr_vals, flat_idx, lat.size, lon.size),
        dims=["lat", "lon"],
        coords={"lat": lat, "lon": lon},
    )
    thr_da.attrs["units"] = "°C"
    thr_da.attrs["long_name"] = (
        f"{percentile:g}th percentile daily Tmean (EHF threshold)"
    )
    thr_da.attrs["percentile"] = percentile
    thr_da.attrs["baseline_start"] = baseline_years[0]
    thr_da.attrs["baseline_end"] = baseline_years[-1]
    thr_da.attrs["baseline_note"] = (
        "Pooled-baseline percentile of daily Tmean per grid cell"
    )
    return thr_da


def ehf_for_year(
    year: int,
    threshold: xr.DataArray,
) -> xr.DataArray:
    """Compute daily EHF for all days of a single year.

    Parameters
    ----------
    year:
        Calendar year to compute EHF for (1961–2024).
    threshold:
        xr.DataArray of shape (lat, lon) produced by compute_ehf_threshold().

    Returns
    -------
    xr.DataArray with dims (time, lat, lon), daily frequency, float32.
        EHF of the three-day period ending on each day. EHF > 0 marks a
        positive TDP; use heatwave_days_from_ehf() for heatwave days. NaN
        where T_mean is missing (outside the mask) or the 30-day warm-up is
        unavailable.

    Note: returns a full-grid array (~0.8 GB for one SILO year). Batch
    pipelines should use ehf_monthly_summary(), which stays on the cell subset.
    """
    thr_vals, flat_idx, nlat, nlon = _threshold_cells(threshold)
    ehf_c, times = _ehf_cells_for_year(year, thr_vals, flat_idx)
    ehf_da = xr.DataArray(
        _scatter_to_grid(ehf_c, flat_idx, nlat, nlon),
        dims=["time", "lat", "lon"],
        coords={
            "time": times,
            "lat": threshold.lat.values,
            "lon": threshold.lon.values,
        },
    )
    ehf_da.attrs["units"] = "°C²"
    ehf_da.attrs["long_name"] = "Excess Heat Factor (Nairn & Fawcett 2015)"
    ehf_da.attrs["year"] = year
    return ehf_da


def _heatwave_cells(
    year: int, thr_vals: np.ndarray, flat_idx: np.ndarray
) -> tuple[np.ndarray, np.ndarray, pd.DatetimeIndex]:
    """EHF and heatwave-day flags for the days of one calendar year."""
    ehf_c, times = _ehf_cells_for_year(year, thr_vals, flat_idx, lookahead=2)
    hw = heatwave_days_from_ehf(ehf_c)
    times = pd.DatetimeIndex(times)
    keep = np.asarray(times.year == year)
    return ehf_c[keep], hw[keep], times[keep]


def ehf_season_summary(
    year: int,
    threshold: xr.DataArray,
    window: GrowingWindow,
) -> xr.DataArray:
    """Count heatwave days (Nairn & Fawcett 2015) within a seasonal window.

    Parameters
    ----------
    year:
        Season start year (convention: same as gdd_growing_season).
    threshold:
        Output of compute_ehf_threshold().
    window:
        GrowingWindow defining the season.

    Returns
    -------
    xr.DataArray of shape (lat, lon) — count of heatwave days in the window
    (NaN where every window day is NaN, including cells outside the mask).
    """
    thr_vals, flat_idx, nlat, nlon = _threshold_cells(threshold)
    _, hw, times = _heatwave_cells(year, thr_vals, flat_idx)
    in_season = np.asarray(times.month.isin(window.months_yr0))
    if window.cross_year:
        _, hw_next, times_next = _heatwave_cells(year + 1, thr_vals, flat_idx)
        hw = np.concatenate([hw, hw_next], axis=0)
        in_season = np.concatenate(
            [in_season, np.asarray(times_next.month.isin(window.months_yr1))]
        )

    season = hw[in_season]
    count = np.nansum(season, axis=0).astype(np.float32)
    count[np.all(np.isnan(season), axis=0)] = np.nan

    hw_days = xr.DataArray(
        _scatter_to_grid(count, flat_idx, nlat, nlon),
        dims=["lat", "lon"],
        coords={"lat": threshold.lat.values, "lon": threshold.lon.values},
    )
    hw_days.attrs["units"] = "days"
    hw_days.attrs["long_name"] = f"Heatwave days (EHF) — {window.label} — {year}"
    hw_days.attrs["season_year"] = year
    hw_days.attrs["season_label"] = window.label
    return hw_days


def ehf_monthly_summary(year: int, threshold: xr.DataArray) -> xr.Dataset:
    """Monthly heatwave-day counts and maximum EHF for one calendar year.

    Monthly resolution lets later phases build any seasonal or annual block
    (for example July–June summers for extreme-value analysis) without
    storing daily grids.

    Returns
    -------
    xr.Dataset with dims (month, lat, lon), float32:
      hw_days — heatwave days in the month (Nairn & Fawcett definition);
      ehf_max — maximum daily EHF in the month (°C²; 0 or negative when no
                positive TDP ended in the month).
    NaN outside the mask.
    """
    thr_vals, flat_idx, nlat, nlon = _threshold_cells(threshold)
    ehf_c, hw, times = _heatwave_cells(year, thr_vals, flat_idx)
    months = np.asarray(times.month)
    hw_m = np.full((12, flat_idx.size), np.nan, dtype=np.float32)
    mx_m = np.full((12, flat_idx.size), np.nan, dtype=np.float32)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        for m in range(1, 13):
            sel = months == m
            if not sel.any():
                continue
            h = hw[sel]
            cnt = np.nansum(h, axis=0)
            cnt[np.all(np.isnan(h), axis=0)] = np.nan
            hw_m[m - 1] = cnt
            mx_m[m - 1] = np.nanmax(ehf_c[sel], axis=0)

    coords = {
        "month": np.arange(1, 13),
        "lat": threshold.lat.values,
        "lon": threshold.lon.values,
    }
    ds = xr.Dataset(
        {
            "hw_days": (
                ("month", "lat", "lon"),
                _scatter_to_grid(hw_m, flat_idx, nlat, nlon),
            ),
            "ehf_max": (
                ("month", "lat", "lon"),
                _scatter_to_grid(mx_m, flat_idx, nlat, nlon),
            ),
        },
        coords=coords,
    )
    ds["hw_days"].attrs = {
        "units": "days",
        "long_name": "Heatwave days (EHF, Nairn & Fawcett 2015)",
    }
    ds["ehf_max"].attrs = {
        "units": "°C²",
        "long_name": "Monthly maximum Excess Heat Factor",
    }
    ds.attrs["year"] = year
    ds.attrs["threshold_percentile"] = float(threshold.attrs.get("percentile", np.nan))
    ds.attrs["baseline"] = (
        f"{threshold.attrs.get('baseline_start')}-{threshold.attrs.get('baseline_end')}"
    )
    return ds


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
    # EHF
    "EHF_BASELINE_START",
    "EHF_BASELINE_END",
    "EHF_THRESHOLD_PERCENTILE",
    "compute_ehf_threshold",
    "ehf_for_year",
    "heatwave_days_from_ehf",
    "ehf_season_summary",
    "ehf_monthly_summary",
]
