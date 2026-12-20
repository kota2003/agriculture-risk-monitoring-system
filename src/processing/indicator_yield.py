"""
src/processing/indicator_yield.py — Phase 04 indicators vs observed yield (descriptive).

Builds a region × growing-season panel of the Phase 04 indicators and annual
rainfall, joins it to ABARES yields on `season_year` (yield year − 1;
`src/processing/crop_calendar.py`), and reports per region:

  * r        — Pearson correlation of per-region detrended indicator and
               detrended yield;
  * partial  — the same after removing the linear effect of the rainfall
               controls (annual rainfall and October SPI-3) from both, i.e.
               what an indicator says beyond water supply.

Everything is descriptive: about 35 seasons per region, no inference, no
multiple-testing correction. The question it answers is which indicators carry
information beyond rainfall and are worth taking into the Phase 05 extreme-value
work and the Phase 06 models. Partial correlations for the rainfall controls
themselves are not defined and are left empty.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pandas as pd

from src.paths import TABLES_DIR
from src.processing.feature_panel import (
    load_region_season_features,
    load_yield_panel,
)

# Kept for existing callers; the table is built in feature_panel.
load_indicator_panel = load_region_season_features

CONTROLS: tuple[str, ...] = ("ann_rain", "spi3_oct")
MIN_SEASONS: int = 20

LINKAGE_TABLE = "s06_indicator_yield_linkage.csv"
SUMMARY_TABLE = "s06_indicator_yield_summary.csv"


def _detrend(t: np.ndarray, v: np.ndarray) -> np.ndarray:
    return v - np.polyval(np.polyfit(t, v, 1), t)


def _residual(y: np.ndarray, X: np.ndarray) -> np.ndarray:
    X1 = np.column_stack([np.ones(len(y)), X])
    return y - X1 @ np.linalg.lstsq(X1, y, rcond=None)[0]


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    if np.std(a) < 1e-12 or np.std(b) < 1e-12:
        return np.nan
    return float(np.corrcoef(a, b)[0, 1])


def indicator_yield_linkage(
    commodity: str, panel: pd.DataFrame | None = None
) -> pd.DataFrame:
    """Per-region r and partial r for every indicator column of the panel."""
    panel = load_region_season_features() if panel is None else panel
    y = load_yield_panel(commodity)

    rows = []
    for (region, code), g in y.groupby(["region", "aagis_code"], sort=True):
        X = panel.reindex(pd.MultiIndex.from_arrays([[code] * len(g), g.season_year]))
        t = g.season_year.to_numpy(float)
        yy = g.yield_t_ha.to_numpy(float)
        ctrl_ok = np.isfinite(X[list(CONTROLS)].to_numpy()).all(axis=1)
        for ind in panel.columns:
            x = X[ind].to_numpy(float)
            ok = ctrl_ok & np.isfinite(x) & np.isfinite(yy)
            if ok.sum() < MIN_SEASONS:
                continue
            yd = _detrend(t[ok], yy[ok])
            xd = _detrend(t[ok], x[ok])
            r = _corr(xd, yd)
            if ind in CONTROLS:
                pr = np.nan
            else:
                C = np.column_stack(
                    [_detrend(t[ok], X[c].to_numpy(float)[ok]) for c in CONTROLS]
                )
                pr = _corr(_residual(xd, C), _residual(yd, C))
            rows.append(
                {
                    "commodity": commodity,
                    "region": region,
                    "aagis_code": code,
                    "indicator": ind,
                    "n_seasons": int(ok.sum()),
                    "mean_value": float(np.mean(x[ok])),
                    "r": r,
                    "partial_r": pr,
                }
            )
    return pd.DataFrame(rows)


def summarise(linkage: pd.DataFrame) -> pd.DataFrame:
    """Median r / partial r and sign shares by commodity × indicator."""

    def _agg(g: pd.DataFrame) -> pd.Series:
        pr = g.partial_r.dropna()
        return pd.Series(
            {
                "n_regions": int(g.r.notna().sum()),
                "median_value": float(g.mean_value.median()),
                "median_r": float(g.r.median()),
                "median_partial_r": float(pr.median()) if len(pr) else np.nan,
                "share_partial_negative": float((pr < 0).mean()) if len(pr) else np.nan,
            }
        )

    return (
        linkage.groupby(["commodity", "indicator"], sort=True)
        .apply(_agg, include_groups=False)
        .reset_index()
    )


def _atomic_write(df: pd.DataFrame, filename: str) -> Path:
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    out = TABLES_DIR / filename
    tmp = out.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, encoding="utf-8")
    os.replace(tmp, out)
    return out


def write_tables(linkage: pd.DataFrame, summary: pd.DataFrame) -> tuple[Path, Path]:
    return _atomic_write(linkage, LINKAGE_TABLE), _atomic_write(summary, SUMMARY_TABLE)


__all__ = [
    "CONTROLS",
    "MIN_SEASONS",
    "LINKAGE_TABLE",
    "SUMMARY_TABLE",
    "load_indicator_panel",
    "indicator_yield_linkage",
    "summarise",
    "write_tables",
]
