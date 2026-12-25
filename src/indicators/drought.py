"""
src/indicators/drought.py — Drought-related climate indicators (Phase 04).

Implements:
  - SPI (Standardised Precipitation Index): McKee et al. (1993).
    Zero-adjusted Gamma distribution is fitted at each grid cell for each
    calendar month using the WMO 1961-1990 climatological baseline.
    k-month precipitation accumulations (SPI-3, SPI-12 by default) are
    transformed to standard normal via the fitted CDF.
  - CDD (Consecutive Dry Days): maximum number of consecutive days with
    daily rainfall < 1 mm over the growing season.
  - SPEI (Standardised Precipitation Evapotranspiration Index): see the notes
    above its section.

All indicators are computed at SILO grid resolution (dims: time, lat, lon),
consistent with scope §3.6 and §5.1.  Region aggregation and distributional
summaries are the responsibility of the calling script
(phase04_s02_drought_grid.py).

Gamma fitting procedure (WMO 2012, pp. 14–15):
  For each calendar month m and each k-month accumulation window, collect the
  n_baseline k-month totals.  Estimate the probability of zero (q = n_zeros /
  n_total).  Apply Thom (1958) analytical MLE to non-zero values:
    A = ln(x̄) − mean(ln(xᵢ))
    α̂ = (1 + √(1 + 4A/3)) / (4A)
    β̂ = x̄ / α̂
  Build the mixed CDF: H(x) = q + (1 − q) × Γ_CDF(x; α̂, β̂), x > 0
                               H(0) = q
  SPI = Φ⁻¹(H(x)), where Φ⁻¹ is the standard-normal quantile function.

References
----------
SPI:
  McKee, T.B., Doesken, N.J. & Kleist, J. (1993). The relationship of drought
  frequency and duration to time scales. Proc. 8th Conf. Applied Climatology,
  American Meteorological Society, 179–184.

  WMO (2012). Standardized Precipitation Index User Guide (WMO-No. 1090).
  World Meteorological Organization, Geneva.

  Thom, H.C.S. (1958). A note on the Gamma distribution. Monthly Weather
  Review, 86(4), 117–122.

CDD:
  ETCCDI (2009). Indices for monitoring changes in extremes.
  http://etccdi.pacificclimate.org/list_27_indices.shtml
"""

from __future__ import annotations

import numpy as np
import xarray as xr
from scipy import stats
from scipy.special import expit

from src.indicators._base import (
    EVAP,
    RAIN,
    GrowingWindow,
    finite_cell_index,
    load_silo_year,
    read_cells,
    scatter_to_grid,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Rainfall threshold below which a day is classified as "dry" (mm/day).
RAIN_DRY_THRESHOLD: float = 1.0

#: Default accumulation periods for SPI.
SPI_SCALES: tuple[int, ...] = (3, 12)

#: WMO standard baseline years for SPI fitting.
SPI_BASELINE_START: int = 1961
SPI_BASELINE_END: int = 1990


# ---------------------------------------------------------------------------
# Monthly aggregation
# ---------------------------------------------------------------------------


def monthly_rain(year: int) -> xr.DataArray:
    """Aggregate daily rainfall to monthly totals for a single calendar year.

    Parameters
    ----------
    year:
        Calendar year (1961–2024).

    Returns
    -------
    xr.DataArray with dims (month, lat, lon) where month is 1–12.
    Missing values in daily data propagate: a month with any NaN day → NaN.
    """
    rain_daily = load_silo_year(RAIN, year)
    # resample to monthly totals; skipna=False propagates NaN
    rain_mon = rain_daily.resample(time="1ME").sum(skipna=False)
    # Add a 'month' coordinate (1–12) for easier indexing later.
    rain_mon = rain_mon.assign_coords(month=("time", rain_mon.time.dt.month.values))
    rain_mon.attrs["units"] = "mm"
    rain_mon.attrs["long_name"] = "Monthly precipitation total"
    return rain_mon


# ---------------------------------------------------------------------------
# SPI Gamma parameter fitting
# ---------------------------------------------------------------------------


def _thom_gamma_fit(x: np.ndarray) -> tuple[float, float]:
    """Thom (1958) analytical MLE for Gamma distribution parameters.

    Parameters
    ----------
    x : 1-D array of positive values (zeros excluded before calling).

    Returns
    -------
    (alpha, beta) where beta is the scale (mean / alpha).
    Returns (NaN, NaN) if x has fewer than 4 non-zero values or is degenerate.
    """
    x = x[np.isfinite(x) & (x > 0)]
    if len(x) < 4:
        return np.nan, np.nan
    ln_xbar = np.log(x.mean())
    mean_lnx = np.mean(np.log(x))
    A = ln_xbar - mean_lnx
    if A <= 0:
        return np.nan, np.nan
    alpha = (1.0 + np.sqrt(1.0 + 4.0 * A / 3.0)) / (4.0 * A)
    beta = x.mean() / alpha
    return alpha, beta


def fit_spi_params(
    baseline_years: list[int],
    k: int,
) -> xr.Dataset:
    """Fit zero-adjusted Gamma parameters for SPI at every grid cell.

    For each calendar month m and each grid cell (lat, lon), collects the
    k-month accumulated rainfall ending at month m across all baseline years,
    then fits the Gamma distribution via Thom (1958).

    Parameters
    ----------
    baseline_years:
        List of years used for climatological fitting (e.g. 1961–1990).
        Each year must have a corresponding processed SILO file.
    k:
        Accumulation period in months (e.g. 3 for SPI-3, 12 for SPI-12).

    Returns
    -------
    xr.Dataset with coordinates (cal_month, lat, lon) and variables:
        alpha      — Gamma shape parameter (NaN where insufficient data)
        beta       — Gamma scale parameter
        prob_zero  — Probability of zero precipitation P(X=0)

    Raises
    ------
    FileNotFoundError if any baseline year file is missing.
    """
    # ---- 1. Load monthly totals for all baseline years ----
    # Build a CONTINUOUS monthly series: (n_years * 12, nlat, nlon).
    # Treating years as a continuous series (rather than fitting each year
    # independently) is essential for SPI-12 — a 12-month rolling sum for
    # October requires November of the prior year, which is only available
    # when years are concatenated in sequence.
    n_years = len(baseline_years)
    n_months_total = n_years * 12
    rain_continuous = None  # (n_months_total, nlat, nlon)
    lat = None
    lon = None

    for idx, yr in enumerate(baseline_years):
        da = monthly_rain(yr)  # dims: (time=12, lat, lon)
        arr = da.values  # (12, nlat, nlon)
        if rain_continuous is None:
            nlat, nlon = arr.shape[1], arr.shape[2]
            rain_continuous = np.full(
                (n_months_total, nlat, nlon), np.nan, dtype=np.float64
            )
            lat = da.lat.values
            lon = da.lon.values
        rain_continuous[idx * 12 : idx * 12 + 12, :, :] = arr

    # ---- 2. Compute k-month rolling sums on the continuous series ----
    # accum[t] = sum of rain_continuous[t-k+1 : t+1] (valid from t >= k-1).
    accum_cont = np.full_like(rain_continuous, np.nan)
    for t in range(k - 1, n_months_total):
        accum_cont[t, :, :] = rain_continuous[t - k + 1 : t + 1, :, :].sum(axis=0)

    # ---- 3. Fit Gamma per calendar month per cell ----
    # For each calendar month m (0=Jan, 11=Dec), extract k-month sums from
    # the continuous series at positions m, m+12, m+24, … (same calendar month
    # across baseline years).  Positions < k-1 are NaN and are skipped
    # automatically by isfinite filtering.
    alpha_arr = np.full((12, nlat, nlon), np.nan, dtype=np.float64)
    beta_arr = np.full((12, nlat, nlon), np.nan, dtype=np.float64)
    pzero_arr = np.full((12, nlat, nlon), np.nan, dtype=np.float64)

    for m in range(12):  # calendar month index (0=Jan, 11=Dec)
        # Indices in the continuous series that correspond to calendar month m.
        indices_m = np.arange(m, n_months_total, 12)
        x_m = accum_cont[indices_m, :, :]  # (n_years, nlat, nlon)
        for i in range(nlat):
            for j in range(nlon):
                ts = x_m[:, i, j]
                valid = ts[np.isfinite(ts)]
                if len(valid) == 0:
                    continue
                n_total = len(valid)
                n_zero = int(np.sum(valid <= 0))
                q = n_zero / n_total
                pzero_arr[m, i, j] = q
                nonzero = valid[valid > 0]
                if len(nonzero) >= 4:
                    a, b = _thom_gamma_fit(nonzero)
                    alpha_arr[m, i, j] = a
                    beta_arr[m, i, j] = b

    # ---- 4. Wrap in xarray Dataset ----
    cal_months = np.arange(1, 13)
    ds = xr.Dataset(
        {
            "alpha": (["cal_month", "lat", "lon"], alpha_arr),
            "beta": (["cal_month", "lat", "lon"], beta_arr),
            "prob_zero": (["cal_month", "lat", "lon"], pzero_arr),
        },
        coords={"cal_month": cal_months, "lat": lat, "lon": lon},
    )
    ds.attrs["k_months"] = k
    ds.attrs["baseline_start"] = baseline_years[0]
    ds.attrs["baseline_end"] = baseline_years[-1]
    ds.attrs["method"] = "Thom-1958 MLE; WMO-No.1090"
    return ds


# ---------------------------------------------------------------------------
# SPI computation for one year
# ---------------------------------------------------------------------------


def spi_for_year(
    year: int,
    params: xr.Dataset,
) -> xr.DataArray:
    """Compute SPI values for all months of a single year.

    Uses pre-fitted Gamma parameters (from fit_spi_params) to transform the
    observed k-month accumulation into a standard normal (SPI) value for each
    calendar month and each grid cell.

    Parameters
    ----------
    year:
        Calendar year to compute SPI for (1961–2024).
    params:
        xr.Dataset produced by fit_spi_params(); must contain alpha, beta,
        prob_zero with coordinate cal_month (1–12).

    Returns
    -------
    xr.DataArray with dims (month, lat, lon).
        Values are SPI (standard normal, dimensionless).
        Months where the k-month accumulation cannot be computed (first k-1
        months of the year) are set to NaN.
    """
    k = int(params.attrs["k_months"])

    # Load monthly rainfall for the target year AND the previous year.
    # Prepending the previous year's data allows rolling sums for early months
    # (e.g. January for SPI-12 needs Dec of the prior year through Jan).
    try:
        rain_prev = monthly_rain(year - 1).values  # (12, nlat, nlon)
    except FileNotFoundError:
        # If the previous year is unavailable (e.g. year = first SILO year),
        # fill with NaN — the first k-1 months of the target year will be NaN.
        rain_yr_tmp = monthly_rain(year)
        rain_prev = np.full_like(rain_yr_tmp.values, np.nan)

    rain_curr = monthly_rain(year)
    rain_curr_np = rain_curr.values  # (12, nlat, nlon)
    nlat, nlon = rain_curr_np.shape[1], rain_curr_np.shape[2]

    # Concatenate: (24, nlat, nlon) — previous year + current year.
    rain_24 = np.concatenate([rain_prev, rain_curr_np], axis=0)  # (24, nlat, nlon)

    # Compute k-month rolling sums over the 24-month series.
    # We only need results for the current year (indices 12-23 of rain_24).
    accum = np.full((12, nlat, nlon), np.nan)
    for m in range(12):
        t = 12 + m  # index in rain_24 for month m of the current year
        if t - k + 1 >= 0:
            window = rain_24[t - k + 1 : t + 1, :, :]
            if not np.all(np.isnan(window)):
                accum[m, :, :] = window.sum(axis=0)

    # Retrieve fitted parameters (shape: (12, nlat, nlon)).
    alpha = params["alpha"].values  # (12, nlat, nlon)
    beta = params["beta"].values
    pzero = params["prob_zero"].values

    spi_np = np.full_like(accum, np.nan)

    for m in range(12):
        x = accum[m, :, :]  # (nlat, nlon)
        a = alpha[m, :, :]
        b = beta[m, :, :]
        q = pzero[m, :, :]

        # Compute mixed CDF: H(x) = q + (1-q) * Gamma_CDF(x; a, b)
        # where H(0) = q.
        valid_mask = np.isfinite(a) & np.isfinite(b) & np.isfinite(q) & np.isfinite(x)

        h = np.full(x.shape, np.nan)
        xv = x[valid_mask]
        av = a[valid_mask]
        bv = b[valid_mask]
        qv = q[valid_mask]

        # Gamma CDF: scipy parameterises as scale=beta, loc=0
        gcdf = stats.gamma.cdf(xv, a=av, scale=bv)
        hv = qv + (1.0 - qv) * gcdf
        # Handle exact zeros separately: H(0) = q
        hv = np.where(xv <= 0, qv, hv)
        # Clip to avoid infinite SPI from numerical edge values.
        hv = np.clip(hv, 1e-6, 1.0 - 1e-6)
        h[valid_mask] = hv

        spi_np[m, :, :] = stats.norm.ppf(h)

    # Build DataArray with month coordinate.
    months = np.arange(1, 13)
    spi_da = xr.DataArray(
        spi_np,
        dims=["month", "lat", "lon"],
        coords={
            "month": months,
            "lat": params.lat.values,
            "lon": params.lon.values,
        },
    )
    spi_da.attrs["units"] = "dimensionless"
    spi_da.attrs["long_name"] = f"SPI-{k}"
    spi_da.attrs["k_months"] = k
    spi_da.attrs["year"] = year
    return spi_da


# ---------------------------------------------------------------------------
# CDD — Consecutive Dry Days over the growing season
# ---------------------------------------------------------------------------


def _max_consecutive_below(arr: np.ndarray, threshold: float) -> int:
    """Return the maximum run of consecutive values below threshold.

    Parameters
    ----------
    arr: 1-D numpy array of daily rainfall values.
    threshold: dry-day threshold (exclusive, i.e. < threshold).

    Returns
    -------
    Integer count (0 if all values are >= threshold or array is empty).
    """
    is_dry = arr < threshold
    if not is_dry.any():
        return 0
    # Find run lengths using diff on the cumulative sum trick.
    # Pad with False on both ends to capture runs at array edges.
    padded = np.concatenate([[False], is_dry, [False]])
    diff = np.diff(padded.astype(int))
    starts = np.where(diff == 1)[0]
    ends = np.where(diff == -1)[0]
    return int((ends - starts).max())


def cdd_growing_season(
    year: int,
    window: GrowingWindow,
    threshold: float = RAIN_DRY_THRESHOLD,
) -> xr.DataArray:
    """Maximum consecutive dry days within the growing season for one year.

    Parameters
    ----------
    year:
        Calendar year (season-start year for cross-year windows).
    window:
        GrowingWindow defining which months belong to the growing season.
    threshold:
        Dry-day threshold in mm/day (default 1.0 mm).  Days with rainfall
        strictly less than this value are counted as "dry".

    Returns
    -------
    xr.DataArray with dims (lat, lon) — integer CDD values.
    """
    rain_yr0 = load_silo_year(RAIN, year)

    if window.cross_year:
        rain_yr1 = load_silo_year(RAIN, year + 1)
        rain_full = xr.concat([rain_yr0, rain_yr1], dim="time")
    else:
        rain_full = rain_yr0

    # Subset to growing-season months.
    if window.cross_year:
        mask_yr0 = rain_full.time.dt.year == year
        mask_yr1 = rain_full.time.dt.year == year + 1
        in_season = (mask_yr0 & rain_full.time.dt.month.isin(window.months_yr0)) | (
            mask_yr1 & rain_full.time.dt.month.isin(window.months_yr1)
        )
    else:
        in_season = rain_full.time.dt.month.isin(window.months_yr0)

    rain_season = rain_full.sel(time=in_season)

    # Compute max consecutive dry days per grid cell.
    rain_np = rain_season.values  # (n_days, nlat, nlon)
    nlat, nlon = rain_np.shape[1], rain_np.shape[2]
    cdd_np = np.full((nlat, nlon), np.nan, dtype=np.float64)

    for i in range(nlat):
        for j in range(nlon):
            ts = rain_np[:, i, j]
            if np.all(np.isnan(ts)):
                continue  # masked cell
            # Replace NaN with 0 conservatively (NaN day treated as non-dry).
            ts_clean = np.where(np.isnan(ts), 0.0, ts)
            cdd_np[i, j] = _max_consecutive_below(ts_clean, threshold)

    cdd_da = xr.DataArray(
        cdd_np,
        dims=["lat", "lon"],
        coords={"lat": rain_season.lat.values, "lon": rain_season.lon.values},
    )
    cdd_da.attrs["units"] = "days"
    cdd_da.attrs["long_name"] = (
        f"Max consecutive dry days (<{threshold} mm) — " f"{window.label} — {year}"
    )
    cdd_da.attrs["threshold_mm"] = threshold
    cdd_da.attrs["season_year"] = year
    cdd_da.attrs["season_label"] = window.label
    return cdd_da


# ---------------------------------------------------------------------------
# SPEI — Standardised Precipitation Evapotranspiration Index
# ---------------------------------------------------------------------------
#
# Vicente-Serrano, S.M., Begueria, S. & Lopez-Moreno, J.I. (2010).
# A multiscalar drought index sensitive to global warming: the Standardized
# Precipitation Evapotranspiration Index. Journal of Climate, 23, 1696–1718.
# Hosking, J.R.M. & Wallis, J.R. (1997). Regional Frequency Analysis.
# Cambridge University Press (generalised logistic distribution).
#
# Water balance: D = monthly rainfall - monthly pan evaporation, summed over k
# months; one distribution per cell and calendar month.
#
# Distribution: generalised logistic, fitted by probability-weighted moments.
# The three-parameter log-logistic of the source paper is the part of this family
# with positive L-skewness, and the two are identical there (its shape is the
# reciprocal of the L-skewness). The log-logistic has no solution for totals with
# zero or negative skewness; the first version of this module left those cells
# without a value (PROJECT_LOG, Phase 04 Step 08).
#
# Estimator: unbiased probability-weighted moments, as recommended by the authors
# of the index in their revision (Begueria, S. et al. 2014, International Journal
# of Climatology, 34, 3001–3023). The plotting positions (i - 0.35)/n of the
# original formulation, used here before Step 08, do not sum to the weights of a
# proper L-scale: adding a constant to the totals changes the estimated spread by
# 0.3/n times that constant. Totals are far from zero (about -1000 mm over twelve
# months), so the spread came out too small and the index too variable
# (docs/methodology.md, section 9.8). They remain available as
# method="plotting-position" for comparison with the former grids only.
#
# Totals beyond the end of the fitted distribution (below it for positive
# skewness, above it for negative) have probability 0 or 1. They get the bound
# that SPI uses, INDEX_BOUND, which is also what values approach near that end.
#
# Baseline: 1970–1999. SILO evap_pan starts in 1970, so the WMO baseline
# 1961–1990 is not available; this is the earliest block of 30 years.

EVAP_BASELINE_START: int = 1970
EVAP_BASELINE_END: int = 1999  # 1970–1999, 30 years

SPEI_SCALES: tuple[int, ...] = (3, 12)
SPEI_DISTRIBUTION: str = "generalised logistic"
SPEI_METHOD: str = "unbiased"
MIN_LOGISTIC_VALUES: int = 6
PROB_BOUND: float = 1e-6
INDEX_BOUND: float = float(-stats.norm.ppf(PROB_BOUND))  # 4.753


def monthly_cells(variable: str, year: int, flat_idx: np.ndarray, loader=None):
    """(12, n_cells) monthly totals; NaN where any day of the month is missing."""
    loader = load_silo_year if loader is None else loader
    daily, times = read_cells(variable, year, flat_idx, loader=loader)
    month = times.astype("datetime64[M]").astype(int) % 12
    return np.stack([daily[month == m].sum(axis=0, dtype=float) for m in range(12)])


def monthly_balance(year: int, flat_idx: np.ndarray) -> np.ndarray:
    """(12, n_cells) rainfall minus pan evaporation, mm."""
    return monthly_cells(RAIN, year, flat_idx) - monthly_cells(EVAP, year, flat_idx)


def running_totals(monthly: np.ndarray, k: int) -> np.ndarray:
    """k-month totals along the first axis; the first k - 1 are NaN."""
    out = np.full(monthly.shape, np.nan)
    for t in range(k - 1, monthly.shape[0]):
        out[t] = monthly[t - k + 1 : t + 1].sum(axis=0)
    return out


def logistic_fit(
    base: np.ndarray, method: str = SPEI_METHOD
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """L-skewness, L-scale and mean per column, for the generalised logistic.

    Either sign of skewness is accepted. NaN where a column has a missing value
    or no spread. `method` is "unbiased" or "plotting-position" (the former
    estimator, for comparison only).
    """
    n = base.shape[0]
    if n < MIN_LOGISTIC_VALUES:
        raise ValueError(f"{n} values are too few for a logistic fit")
    i = np.arange(1, n + 1)
    if method == "unbiased":
        f1 = (i - 1) / (n - 1)
        f2 = f1 * (i - 2) / (n - 2)
    elif method == "plotting-position":
        f1 = (i - 0.35) / n
        f2 = f1**2
    else:
        raise ValueError(f"unknown method {method!r}")
    x = np.sort(base, axis=0)
    w0, w1, w2 = x.mean(axis=0), f1 @ x / n, f2 @ x / n
    l2 = 2 * w1 - w0
    with np.errstate(divide="ignore", invalid="ignore"):
        t3 = (6 * w2 - 6 * w1 + w0) / l2
    bad = ~(l2 > 1e-10 * (1 + np.abs(w0))) | ~(np.abs(t3) < 1)
    return tuple(np.where(bad, np.nan, v) for v in (t3, l2, w0))


def _logistic_shape(t3: np.ndarray) -> np.ndarray:
    """Hosking's k = -L-skewness, kept off zero where the formulas divide by it."""
    return np.where(np.abs(t3) < 1e-9, 1e-9, -np.asarray(t3, dtype=float))


def logistic_quantile(
    p: float | np.ndarray, t3: np.ndarray, l2: np.ndarray, mean: np.ndarray
) -> np.ndarray:
    """Generalised logistic quantile from its L-moments (Hosking and Wallis)."""
    k = _logistic_shape(t3)
    unit = np.pi * k / np.sin(np.pi * k)
    y = -np.expm1(k * np.log((1 - p) / p)) / k  # (1 - ((1-p)/p)^k) / k
    return mean + l2 / unit * y - l2 * (1 / unit - 1) / k


def logistic_cdf(
    x: np.ndarray, t3: np.ndarray, l2: np.ndarray, mean: np.ndarray
) -> np.ndarray:
    """Generalised logistic distribution function; 0 or 1 beyond its end."""
    k = _logistic_shape(t3)
    unit = np.pi * k / np.sin(np.pi * k)
    y = ((x - mean) / l2 + (1 / unit - 1) / k) * unit
    with np.errstate(divide="ignore", invalid="ignore"):
        reduced = -np.log1p(-k * y) / k
    end = np.where(k < 0, 0.0, 1.0)
    inside = np.isfinite(reduced)
    return np.where(
        np.isnan(x) | np.isnan(t3), np.nan, np.where(inside, expit(reduced), end)
    )


def fit_spei_params(
    baseline_years: list[int],
    k: int,
    balance: dict[int, np.ndarray] | None = None,
    flat_idx: np.ndarray | None = None,
    method: str = SPEI_METHOD,
) -> xr.Dataset:
    """Generalised logistic parameters of the k-month water balance.

    Parameters
    ----------
    baseline_years:
        Consecutive years used for fitting (1970–1999 in the project).
    k:
        Accumulation length in months.
    balance, flat_idx:
        `monthly_balance` of every baseline year at the cells `flat_idx`, if the
        caller has read them already. Both are read from the files otherwise.
    method:
        Estimator, see `logistic_fit`.

    Returns
    -------
    xr.Dataset on (cal_month, lat, lon): `l_skewness`, `l_scale` and `mean`. Cells
    outside the cropping area are NaN.
    """
    grid = load_silo_year(EVAP, baseline_years[0])
    nlat, nlon = grid.sizes["lat"], grid.sizes["lon"]
    if flat_idx is None:
        flat_idx = finite_cell_index(EVAP, baseline_years[0], loader=load_silo_year)
    if balance is None:
        balance = {y: monthly_balance(y, flat_idx) for y in baseline_years}
    totals = running_totals(np.concatenate([balance[y] for y in baseline_years]), k)

    params = np.full((3, 12, flat_idx.size), np.nan)
    for m in range(12):
        x = totals[m::12]
        x = x[~np.isnan(x).all(axis=1)]  # first months of the record
        if len(x) >= MIN_LOGISTIC_VALUES:
            params[:, m] = logistic_fit(x, method)

    gridded = scatter_to_grid(params, flat_idx, nlat, nlon, dtype=np.float64)
    dims = ("cal_month", "lat", "lon")
    ds = xr.Dataset(
        {n: (dims, g) for n, g in zip(("l_skewness", "l_scale", "mean"), gridded)},
        coords={
            "cal_month": np.arange(1, 13),
            "lat": grid["lat"].values,
            "lon": grid["lon"].values,
        },
    )
    ds.attrs["k_months"] = k
    ds.attrs["baseline_start"] = baseline_years[0]
    ds.attrs["baseline_end"] = baseline_years[-1]
    ds.attrs["distribution"] = SPEI_DISTRIBUTION
    ds.attrs["method"] = method
    return ds


def spei_for_year(
    year: int,
    params: xr.Dataset,
    balance: dict[int, np.ndarray] | None = None,
    flat_idx: np.ndarray | None = None,
) -> xr.DataArray:
    """SPEI for the twelve months of one year.

    Parameters
    ----------
    year:
        Calendar year (1970–2024).
    params:
        Result of `fit_spei_params`.
    balance, flat_idx:
        As in `fit_spei_params`; `balance` must hold `year`, and the year before
        if the record has it.

    Returns
    -------
    xr.DataArray (month, lat, lon). NaN outside the cropping area, and in months
    whose k-month total would start before the record.
    """
    k = int(params.attrs["k_months"])
    names = ("l_skewness", "l_scale", "mean")
    values = np.stack([params[n].values for n in names]).reshape(3, 12, -1)
    if flat_idx is None:
        flat_idx = np.flatnonzero(np.isfinite(values).any(axis=(0, 1)))
    if balance is None:
        balance = {year: monthly_balance(year, flat_idx)}
        try:
            balance[year - 1] = monthly_balance(year - 1, flat_idx)
        except FileNotFoundError:
            pass
    now = balance[year]
    before = balance.get(year - 1, np.full_like(now, np.nan))
    x = running_totals(np.concatenate([before, now]), k)[12:]

    h = logistic_cdf(x, *values[:, :, flat_idx])
    index = stats.norm.ppf(np.clip(h, PROB_BOUND, 1 - PROB_BOUND))
    nlat, nlon = params.sizes["lat"], params.sizes["lon"]
    out = xr.DataArray(
        scatter_to_grid(index, flat_idx, nlat, nlon),
        dims=["month", "lat", "lon"],
        coords={
            "month": np.arange(1, 13),
            "lat": params.lat.values,
            "lon": params.lon.values,
        },
        name=f"spei{k}",
    )
    out.attrs["units"] = "dimensionless"
    out.attrs["long_name"] = f"SPEI-{k}"
    out.attrs["k_months"] = k
    out.attrs["year"] = year
    out.attrs["distribution"] = params.attrs["distribution"]
    out.attrs["method"] = params.attrs["method"]
    return out


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

__all__ = [
    "RAIN_DRY_THRESHOLD",
    "SPI_SCALES",
    "SPI_BASELINE_START",
    "SPI_BASELINE_END",
    "monthly_rain",
    "fit_spi_params",
    "spi_for_year",
    "cdd_growing_season",
    # SPEI
    "EVAP_BASELINE_START",
    "EVAP_BASELINE_END",
    "SPEI_SCALES",
    "SPEI_DISTRIBUTION",
    "SPEI_METHOD",
    "INDEX_BOUND",
    "monthly_cells",
    "monthly_balance",
    "running_totals",
    "logistic_fit",
    "logistic_quantile",
    "logistic_cdf",
    "fit_spei_params",
    "spei_for_year",
]
