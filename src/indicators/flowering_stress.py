"""
src/indicators/flowering_stress.py — crop-stage heat and frost day counts.

Counts days on which screen temperature crosses a crop-damage threshold in a
fixed window around flowering of the winter crops (wheat, barley, canola),
per SILO grid cell, and summarises the counts by AAGIS region.

Why this exists (Phase 04 Step 06). The Excess Heat Factor (heat.py) is a
summer heatwave measure: its threshold is a year-round percentile, so it is
almost never exceeded in April–October and cannot describe heat at flowering.
Threshold-day counts in the flowering window are the standard crop-impact
alternative. An exploratory check on growing-season years 1989–2023 found
that September–October days above 30 °C relate negatively to detrended yield
in about four out of five regions after allowing for rainfall, while frost
counts lose almost all of their association once rainfall is allowed for
(frosty springs are dry springs). See PROJECT_LOG, Phase 04 Step 06.

Specification (FLOWERING_STRESS_SPECS):
  * heat: days with tmax > 30 °C in September–October (primary); 32 °C and
    34 °C kept for sensitivity. 30 °C follows the heat-stress literature for
    wheat reproductive development; it was not chosen by maximising the
    correlation with yield.
  * frost: days with tmin < 2 °C (primary) and < 0 °C in August–October.
    2 °C screen temperature is the usual proxy for sub-zero canopy
    temperature on radiation-frost nights.

Limitations:
  * The window is the same everywhere. Flowering is earlier in the north
    (Queensland wheat flowers around August–September) and later in the
    south and in high-rainfall zones; no regional or sowing-date phenology is
    modelled.
  * Screen temperature is a proxy for canopy temperature; frost damage in
    particular depends on canopy conditions that SILO does not resolve.

`year` is the calendar year of the window, i.e. the growing-season year.
Join to ABARES yields on `season_year` (src/processing/crop_calendar.py).
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
import pandas as pd
import xarray as xr

from src.indicators._base import TMAX, TMIN, cos_lat_weights, load_silo_year


class StressSpec(NamedTuple):
    """One threshold-day indicator."""

    name: str
    variable: str  # SILO variable (TMAX or TMIN)
    op: str  # "gt" (count values above) or "lt" (count values below)
    threshold: float  # °C
    months: tuple[int, ...]  # calendar months of the window
    description: str


FLOWERING_STRESS_SPECS: tuple[StressSpec, ...] = (
    StressSpec(
        "hot_days_gt30_sep_oct",
        TMAX,
        "gt",
        30.0,
        (9, 10),
        "Days with tmax > 30 °C, Sep–Oct",
    ),
    StressSpec(
        "hot_days_gt32_sep_oct",
        TMAX,
        "gt",
        32.0,
        (9, 10),
        "Days with tmax > 32 °C, Sep–Oct",
    ),
    StressSpec(
        "hot_days_gt34_sep_oct",
        TMAX,
        "gt",
        34.0,
        (9, 10),
        "Days with tmax > 34 °C, Sep–Oct",
    ),
    StressSpec(
        "frost_days_lt2_aug_oct",
        TMIN,
        "lt",
        2.0,
        (8, 9, 10),
        "Days with tmin < 2 °C, Aug–Oct",
    ),
    StressSpec(
        "frost_days_lt0_aug_oct",
        TMIN,
        "lt",
        0.0,
        (8, 9, 10),
        "Days with tmin < 0 °C, Aug–Oct",
    ),
)

PRIMARY_HEAT: str = "hot_days_gt30_sep_oct"
PRIMARY_FROST: str = "frost_days_lt2_aug_oct"


def flowering_stress_counts(
    year: int, specs: tuple[StressSpec, ...] = FLOWERING_STRESS_SPECS
) -> xr.Dataset:
    """Per-cell threshold-day counts for one year.

    Returns an xr.Dataset with one (lat, lon) float32 variable per spec.
    NaN where every day of the window is NaN (outside the mask).
    """
    out: dict[str, xr.DataArray] = {}
    lat = lon = None
    for variable in dict.fromkeys(s.variable for s in specs):
        group = [s for s in specs if s.variable == variable]
        da = load_silo_year(variable, year)
        if lat is None:
            lat, lon = da.lat.values, da.lon.values
        months_all = pd.DatetimeIndex(da.time.values).month
        needed = np.flatnonzero(
            np.isin(months_all, sorted({m for s in group for m in s.months}))
        )
        first, last = int(needed[0]), int(needed[-1]) + 1
        block = np.asarray(da.isel(time=slice(first, last)).values)
        block_months = np.asarray(months_all[first:last])
        for s in group:
            x = block[np.isin(block_months, s.months)]
            hit = (x > s.threshold) if s.op == "gt" else (x < s.threshold)
            count = hit.sum(axis=0).astype(np.float32)
            count[np.all(np.isnan(x), axis=0)] = np.nan
            out[s.name] = xr.DataArray(
                count,
                dims=["lat", "lon"],
                coords={"lat": lat, "lon": lon},
                attrs={
                    "units": "days",
                    "long_name": s.description,
                    "variable": s.variable,
                    "op": s.op,
                    "threshold_degC": s.threshold,
                    "months": ",".join(str(m) for m in s.months),
                },
            )
        del block
    ds = xr.Dataset(out)
    ds.attrs["year"] = year
    return ds


def region_stress_summary(
    ds: xr.Dataset, cells: pd.DataFrame, year: int
) -> pd.DataFrame:
    """Region summaries of a flowering_stress_counts() dataset.

    `cells` is the cell-region map (`_base.get_cropping_cells()`: lat, lon,
    aagis_code). Returns long-form rows: year, aagis_code, indicator, n_cells,
    mean (cos-latitude weighted), p10, p50, p90, std (unweighted, over cells).
    """
    lat = ds.lat.values
    lon = ds.lon.values
    li = np.abs(lat[:, None] - cells["lat"].to_numpy()[None, :]).argmin(axis=0)
    lo = np.abs(lon[:, None] - cells["lon"].to_numpy()[None, :]).argmin(axis=0)
    codes = cells["aagis_code"].astype(str).to_numpy()
    lats = cells["lat"].to_numpy()
    rows = []
    for name in ds.data_vars:
        vals = np.asarray(ds[name].values)[li, lo]
        for code in np.unique(codes):
            m = codes == code
            v = vals[m]
            ok = np.isfinite(v)
            if not ok.any():
                continue
            w = cos_lat_weights(lats[m][ok])
            rows.append(
                {
                    "year": int(year),
                    "aagis_code": code,
                    "indicator": name,
                    "n_cells": int(ok.sum()),
                    "mean": float(np.sum(w * v[ok])),
                    "p10": float(np.percentile(v[ok], 10)),
                    "p50": float(np.percentile(v[ok], 50)),
                    "p90": float(np.percentile(v[ok], 90)),
                    "std": float(np.std(v[ok])),
                }
            )
    return pd.DataFrame(rows)


__all__ = [
    "StressSpec",
    "FLOWERING_STRESS_SPECS",
    "PRIMARY_HEAT",
    "PRIMARY_FROST",
    "flowering_stress_counts",
    "region_stress_summary",
]
