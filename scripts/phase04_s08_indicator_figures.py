"""Phase 04 Step 08 — table and figures behind notebooks/04_climate_indicators.ipynb.

Reads the regional series of every indicator, so the notebook itself needs
neither the climate archive nor the grids. Nothing is computed anew except means.

Usage:
    python scripts/phase04_s08_indicator_figures.py

Outputs:
    outputs/tables/phase04_s08_region_season.csv      20 broadacre regions x season
    outputs/figures/phase04_s08_mean_maps.png         average 1991-2020
    outputs/figures/phase04_s08_season_series.png     broadacre mean per season
    outputs/figures/phase04_s08_spi12_heatmap.png     October SPI-12, region x season
    outputs/figures/phase04_s08_ehf_calendar.png      heatwave days by month
    outputs/figures/phase04_s08_yield_partial.png     partial correlation with yield
    outputs/figures/phase04_s08_spei_coverage.png     SPEI gaps before the correction
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.indicators._base import INDICATORS_DIR  # noqa: E402
from src.models.block_maxima import broadacre_codes  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.processing.feature_panel import load_region_season_features  # noqa: E402
from src.viz.maps import REGION_MAPPING_CSV, region_choropleth  # noqa: E402
from src.viz.style import OKABE_ITO, apply_style, savefig  # noqa: E402

BLUE, ORANGE, GREY = OKABE_ITO[0], OKABE_ITO[3], "#777777"
DROUGHTS = (1982, 1994, 2002, 2006, 2018, 2019)
MAPS = (
    ("gdd_apr_oct", "Growing degree days, Apr–Oct", "°C·days", "YlOrRd"),
    ("cdd_apr_oct", "Longest dry spell, Apr–Oct", "days", "YlOrBr"),
    ("hot_days_gt30_sep_oct", "Days above 30 °C, Sep–Oct", "days", "OrRd"),
    ("ehf_hwdays_nov_mar", "Heatwave days (EHF), Nov–Mar", "days", "Reds"),
    ("frost_apr_oct", "Days below 2 °C, Apr–Oct", "days", "Blues"),
    ("frost_days_lt2_aug_oct", "Days below 2 °C, Aug–Oct", "days", "Blues"),
)
YIELD_LABELS = {
    "spi12_oct": "SPI-12, October",
    "spei3_sep": "SPEI-3, September",
    "gdd_apr_oct": "Growing degree days, Apr–Oct",
    "ehf_hwdays_apr_oct": "EHF heatwave days, Apr–Oct",
    "frost_days_lt2_aug_oct": "Days below 2 °C, Aug–Oct",
    "cdd_apr_oct": "Longest dry spell, Apr–Oct",
    "frost_apr_oct": "Days below 2 °C, Apr–Oct",
    "hot_days_gt30_sep_oct": "Days above 30 °C, Sep–Oct",
}


def region_season() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Broadacre table of every indicator, and the monthly heatwave days."""
    codes = broadacre_codes()
    table = load_region_season_features()
    ehf = pd.read_parquet(INDICATORS_DIR / "ehf" / "ehf_region_monthly.parquet")
    ehf["aagis_code"] = ehf["aagis_code"].astype(str)
    ehf = ehf[ehf["aagis_code"].isin(codes)]
    summer = ehf[ehf["month"].isin((11, 12, 1, 2, 3))]
    start = summer["year"] - (summer["month"] <= 3)
    days = summer.groupby([summer["aagis_code"], start.rename("season_year")])[
        "hw_days_mean"
    ].agg(["sum", "size"])
    table["ehf_hwdays_nov_mar"] = days["sum"].where(days["size"] == 5)
    table = table.reset_index()
    return table[table["aagis_code"].isin(codes)], ehf


def mean_maps(table: pd.DataFrame) -> None:
    period = table[table["season_year"].between(1991, 2020)]
    means = period.groupby("aagis_code").mean(numeric_only=True).reset_index()
    fig, axes = plt.subplots(2, 3, figsize=(15, 9), layout="constrained")
    for ax, (column, title, unit, cmap) in zip(axes.flat, MAPS):
        region_choropleth(means, column, ax=ax, cmap=cmap, label=unit, title=title)
    fig.suptitle("Average season, 1991–2020", fontweight="bold")
    savefig(fig, "phase04_s08_mean_maps")
    plt.close(fig)


def season_series(table: pd.DataFrame) -> None:
    mean = table.groupby("season_year").mean(numeric_only=True)
    panels = (
        ("spi12_oct", "Rainfall, November–October (SPI-12)", "index"),
        ("cdd_apr_oct", "Longest dry spell, April–October", "days"),
        ("hot_days_gt30_sep_oct", "Days above 30 °C, September–October", "days"),
        ("ehf_hwdays_nov_mar", "Heatwave days (EHF), November–March", "days"),
    )
    fig, axes = plt.subplots(4, 1, figsize=(11, 10), sharex=True, layout="constrained")
    for ax, (column, title, unit) in zip(axes, panels):
        x = mean[column].dropna()
        ax.plot(x.index, x, color=BLUE, lw=1.3, marker="o", ms=3)
        for year in DROUGHTS:
            ax.axvspan(year - 0.4, year + 0.4, color=ORANGE, alpha=0.18, lw=0)
        if column == "spi12_oct":
            ax.axhline(0, color=GREY, lw=0.8)
        ax.set_title(title, loc="left")
        ax.set_ylabel(unit)
    axes[-1].set_xlabel("Season (for November–March, the year in which it starts)")
    fig.suptitle(
        "Mean of the 20 broadacre regions (shaded: six known drought seasons)",
        fontweight="bold",
    )
    savefig(fig, "phase04_s08_season_series")
    plt.close(fig)


def spi_heatmap(table: pd.DataFrame, names: pd.Series) -> None:
    grid = table.pivot(index="aagis_code", columns="season_year", values="spi12_oct")
    grid = grid.dropna(axis=1, how="all")
    fig, ax = plt.subplots(figsize=(15, 6.5), layout="constrained")
    image = ax.pcolormesh(
        grid.columns, np.arange(len(grid)), grid, cmap="RdBu", vmin=-3, vmax=3
    )
    ax.set_yticks(
        np.arange(len(grid)), [f"{names[c][:34]}  {c}" for c in grid.index], fontsize=9
    )
    ax.invert_yaxis()
    ax.grid(False)
    ax.set_xlabel("Season")
    fig.colorbar(image, ax=ax, label="SPI-12 at October", extend="both")
    ax.set_title("November–October rainfall by region and season")
    savefig(fig, "phase04_s08_spi12_heatmap")
    plt.close(fig)


def ehf_calendar(ehf: pd.DataFrame) -> None:
    mean = ehf.groupby("month")["hw_days_mean"].mean()
    order = [7, 8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6]
    labels = ["Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    labels += ["Jan", "Feb", "Mar", "Apr", "May", "Jun"]
    colors = [ORANGE if 4 <= m <= 10 else BLUE for m in order]
    fig, ax = plt.subplots(figsize=(9, 4), layout="constrained")
    bars = ax.bar(labels, mean[order], color=colors)
    ax.bar_label(bars, fmt="%.1f", padding=2)
    ax.set_ylim(0, 1.12 * mean.max())
    ax.set_ylabel("Heatwave days per month")
    ax.set_title("EHF heatwaves fall outside the winter-crop season (orange: Apr–Oct)")
    ax.grid(False, axis="x")
    savefig(fig, "phase04_s08_ehf_calendar")
    plt.close(fig)


def yield_partial() -> None:
    link = pd.read_csv(TABLES_DIR / "s06_indicator_yield_linkage.csv")
    fig, axes = plt.subplots(1, 3, figsize=(15, 5.5), sharey=True, layout="constrained")
    rows = {k: i for i, k in enumerate(YIELD_LABELS)}
    for ax, crop in zip(axes, ("wheat", "barley", "canola")):
        d = link[(link["commodity"] == crop) & link["indicator"].isin(rows)]
        y = d["indicator"].map(rows)
        ax.plot(d["partial_r"], y, "o", color=GREY, ms=4, alpha=0.45)
        median = d.groupby("indicator")["partial_r"].median()
        ax.plot(median, median.index.map(rows), "D", color=BLUE, ms=8)
        ax.axvline(0, color=GREY, lw=1)
        ax.set_title(crop.capitalize())
        ax.set_xlabel("partial correlation")
    axes[0].set_yticks(list(rows.values()), list(YIELD_LABELS.values()))
    axes[0].invert_yaxis()
    fig.suptitle(
        "Indicator and yield, rainfall allowed for (dots: regions; diamond: median)",
        fontweight="bold",
    )
    savefig(fig, "phase04_s08_yield_partial")
    plt.close(fig)


def spei_coverage() -> None:
    t = pd.read_csv(TABLES_DIR / "phase04_s08_spei_coverage_before_summary.csv")
    t = t[t["cells"] == "broadacre"]
    fig, axes = plt.subplots(1, 2, figsize=(12, 4), sharey=True, layout="constrained")
    for ax, k in zip(axes, (3, 12)):
        d = t[t["scale"] == k]
        ax.bar(d["month"], 100 * d["share_blank"], color=BLUE)
        ax.plot(
            d["month"],
            100 * d["largest_region_share_blank"],
            "o",
            color=ORANGE,
            label="worst region",
        )
        ax.set_title(f"SPEI-{k}")
        ax.set_xticks(range(1, 13))
        ax.set_xlabel("Calendar month")
        ax.grid(False, axis="x")
    axes[0].set_ylabel("% without a value")
    axes[0].set_ylim(0, 105)
    axes[0].legend(loc="upper left")
    fig.suptitle(
        "Broadacre cell-seasons without a value before the correction (now none)",
        fontweight="bold",
    )
    savefig(fig, "phase04_s08_spei_coverage")
    plt.close(fig)


def main() -> None:
    apply_style()
    table, ehf = region_season()
    path = TABLES_DIR / "phase04_s08_region_season.csv"
    tmp = path.with_suffix(".csv.part")
    table.to_csv(tmp, index=False, float_format="%.5g", lineterminator="\n")
    tmp.replace(path)
    mapping = pd.read_csv(REGION_MAPPING_CSV, dtype={"aagis_code": str})
    mean_maps(table)
    season_series(table)
    spi_heatmap(table, mapping.set_index("aagis_code")["region_name"])
    ehf_calendar(ehf)
    yield_partial()
    spei_coverage()
    print(f"{path.name}: {len(table)} rows; 6 figures")


if __name__ == "__main__":
    main()
