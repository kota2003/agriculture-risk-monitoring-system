"""
src/processing/feature_panel.py — the region × growing-season table used by
every climate–yield analysis from Phase 04 on.

One place builds the climate side (annual rainfall and every Phase 04
indicator, keyed by `aagis_code` and `season_year`) and one place joins it to
ABARES yields, so the year convention is applied once:

  * climate and indicator series are labelled by calendar year, which is the
    growing-season year for the winter crops;
  * ABARES labels a financial year by its end, so yield year Y is joined on
    `season_year = Y − 1` (`src/processing/crop_calendar.py`).

Phases 05–08 should take their inputs from here rather than assemble their own
joins.
"""

from __future__ import annotations

import pandas as pd

from src.paths import DATA_PROCESSED
from src.processing.yield_stats import load_yield, region_yield_summary

IND_DIR = DATA_PROCESSED / "indicators"
REGION_MAPPING_CSV = DATA_PROCESSED / "region_mapping.csv"
ANNUAL_CLIMATE_CSV = DATA_PROCESSED / "silo_region_means" / "annual_1961_2024.csv"


def _region_year(
    df: pd.DataFrame, value: str, name: str, year_col: str = "year"
) -> pd.Series:
    out = df[["aagis_code", year_col, value]].copy()
    out["aagis_code"] = out["aagis_code"].astype(str)
    return (
        out.rename(columns={year_col: "season_year"})
        .set_index(["aagis_code", "season_year"])[value]
        .rename(name)
    )


def load_region_season_features() -> pd.DataFrame:
    """Region × season_year table of rainfall and Phase 04 indicators."""
    cols: list[pd.Series] = []
    ann = pd.read_csv(ANNUAL_CLIMATE_CSV, dtype={"aagis_code": str})
    cols.append(_region_year(ann[ann.variable == "daily_rain"], "value", "ann_rain"))

    rs = IND_DIR / "region_summaries"
    for key, col, name in (
        ("spi3", "spi3_mean", "spi3_oct"),
        ("spi12", "spi12_mean", "spi12_oct"),
        ("cdd", "cdd_mean", "cdd_apr_oct"),
        ("gdd", "gdd_mean", "gdd_apr_oct"),
    ):
        d = pd.read_csv(rs / f"{key}_region_summary.csv", dtype={"aagis_code": str})
        if "month" in d.columns:
            d = d[d.month == 10]
        cols.append(_region_year(d, col, name))

    spei = pd.read_parquet(IND_DIR / "spei" / "spei_region_timeseries.parquet")
    cols.append(_region_year(spei[spei.month == 9], "spei3_mean", "spei3_sep"))

    frost = pd.read_parquet(IND_DIR / "frost" / "frost_region_timeseries.parquet")
    cols.append(_region_year(frost, "frost_days_mean", "frost_apr_oct"))

    ehf = pd.read_parquet(IND_DIR / "ehf" / "ehf_region_timeseries.parquet")
    cols.append(_region_year(ehf, "ehf_hwdays_mean", "ehf_hwdays_apr_oct"))

    fs = pd.read_parquet(
        IND_DIR / "flowering_stress" / "flowering_stress_region_timeseries.parquet"
    )
    for ind, g in fs.groupby("indicator"):
        cols.append(_region_year(g, "mean", str(ind)))

    return pd.concat(cols, axis=1).sort_index()


def load_yield_panel(commodity: str, *, adequate_only: bool = True) -> pd.DataFrame:
    """ABARES yields with `aagis_code` and `season_year` added.

    `adequate_only` keeps the regions flagged adequate in the Phase 03 yield
    summary (at least the minimum number of reliable seasons).
    """
    rm = pd.read_csv(REGION_MAPPING_CSV, dtype={"aagis_code": str})
    y = load_yield(commodity)
    if adequate_only:
        keep = set(region_yield_summary(commodity).query("adequate").region)
        y = y[y.region.isin(keep)]
    return y.assign(aagis_code=y.region.map(dict(zip(rm.region_name, rm.aagis_code))))


def join_features(
    yields: pd.DataFrame, features: pd.DataFrame | None = None
) -> pd.DataFrame:
    """Left-join region × season features onto a yield table on season_year."""
    features = load_region_season_features() if features is None else features
    if "season_year" not in yields.columns:
        raise KeyError("yields must carry season_year; use load_yield_panel()")
    return yields.merge(
        features.reset_index(),
        on=["aagis_code", "season_year"],
        how="left",
        validate="many_to_one",
    )


__all__ = [
    "load_region_season_features",
    "load_yield_panel",
    "join_features",
]
