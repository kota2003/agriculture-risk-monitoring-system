"""Phase 05 Step 06 — figures for the compound hot and dry seasons.

Usage:
    python scripts/phase05_s06_figures.py   (after phase05_s06_compound_seasons.py)

Outputs (outputs/figures/):
    phase05_s06_season_counts.png    share of regions hot, dry and both, each season
    phase05_s06_late_share.png       compound share from 1991 by region against no change
    phase05_s06_heat_and_water.png   hot days against SPI-12, wheat–sheep zone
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

from src.models import compound as cp  # noqa: E402
from src.models.drought_frequency import LAST_EARLY  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.processing.feature_panel import load_region_season_features  # noqa: E402
from src.viz.style import OKABE_ITO, apply_style, savefig  # noqa: E402

BLUE, ORANGE, GREY = OKABE_ITO[0], OKABE_ITO[3], "#777777"
TITLES = {"hot": "Hot", "dry": "Dry", "compound": "Hot and dry"}


def season_counts(counts: pd.DataFrame) -> None:
    fig, axes = plt.subplots(
        3, 1, figsize=(11, 8.5), sharex=True, sharey=True, layout="constrained"
    )
    n = counts["broadacre_regions"].iloc[0]
    late = (counts["season"] > LAST_EARLY).to_numpy()
    for ax, event in zip(axes, cp.EVENTS):
        share = 100 * counts[f"broadacre_{event}"] / n
        ax.bar(counts["season"], share, color=np.where(late, ORANGE, BLUE), width=0.8)
        for part, color in ((~late, BLUE), (late, ORANGE)):
            s, mean = counts.loc[part, "season"], share[part].mean()
            ax.hlines(mean, s.min() - 0.5, s.max() + 0.5, color=color, lw=2)
            ax.annotate(
                f"mean {mean:.0f}%",
                (s.min() - 0.3, mean),
                xytext=(0, 4),
                textcoords="offset points",
                fontsize=9,
                bbox={"fc": "white", "ec": "none", "alpha": 0.85, "pad": 1.5},
            )
        ax.axvline(LAST_EARLY + 0.5, color=GREY, lw=1, ls=":")
        ax.set_title(TITLES[event])
        ax.set_ylabel(f"% of {n} regions")
    fig.suptitle(
        "Broadacre regions with a hot, a dry, and a hot and dry season",
        fontweight="bold",
    )
    savefig(fig, "phase05_s06_season_counts")
    plt.close(fig)


def late_share(regions: pd.DataFrame, groups: pd.DataFrame) -> None:
    d = regions[regions["event"] == "compound"].sort_values("aagis_code")
    g = groups[(groups["event"] == "compound") & (groups["group"] == "broadacre")]
    y = np.r_[np.arange(len(d)), len(d) + 0.6]
    a = pd.concat([d, g])
    fig, ax = plt.subplots(figsize=(9.5, 8.5), layout="constrained")
    ax.hlines(
        y,
        100 * a["order_low"],
        100 * a["order_high"],
        color="#CCCCCC",
        lw=9,
        label="95% range, seasons in random order",
    )
    ax.plot(100 * a["expected"], y, "|", color=GREY, ms=11, mew=1.8, label="No change")
    ax.hlines(
        y, 100 * a["low"], 100 * a["high"], color=BLUE, lw=1.5, label="95% interval"
    )
    ax.plot(100 * a["late"], y, "o", color=BLUE, ms=5, label="Observed")
    ax.axhline(len(d) - 0.2, color=GREY, lw=0.8, ls=":")
    names = [
        f"{n if len(n) <= 34 else n[:33] + '…'}  {c}"
        for c, n in zip(d["aagis_code"], d["region_name"])
    ]
    ax.set_yticks(y, [*names, "ALL REGION-SEASONS"])
    ax.set_ylim(y[-1] + 0.7, -0.7)
    ax.set_xlim(left=0)
    ax.set_xlabel("% of seasons that are hot and dry, 1991–2024")
    ax.set_title("Hot and dry seasons from 1991, by region")
    fig.legend(loc="outside lower right", ncols=4)
    savefig(fig, "phase05_s06_late_share")
    plt.close(fig)


def heat_and_water(regions: pd.DataFrame) -> None:
    d = regions[(regions["event"] == "hot") & (regions["zone"] == "Wheat Sheep")]
    d = d.sort_values("aagis_code")
    x = load_region_season_features()
    fig, axes = plt.subplots(3, 4, figsize=(13, 9), sharex=True, layout="constrained")
    for ax, r in zip(axes.flat, d.itertuples()):
        s = x.loc[r.aagis_code].loc[slice(*cp.YIELD_SEASONS)]
        heat, water = s["hot_days_gt30_sep_oct"], s["spi12_oct"]
        hot, dry = heat >= r.hot_level_days, water <= r.dry_level_spi12
        for pick, color, label in (
            (~hot, "#BBBBBB", "Not hot"),
            (hot & dry, ORANGE, "Hot and dry"),
            (hot & ~dry, BLUE, "Hot, not dry"),
        ):
            ax.plot(water[pick], heat[pick], "o", color=color, ms=5, label=label)
        ax.axhline(r.hot_level_days, color=GREY, lw=0.8, ls=":")
        ax.axvline(r.dry_level_spi12, color=GREY, lw=0.8, ls=":")
        name = r.region_name
        ax.set_title(name if len(name) <= 30 else name[:29] + "…", fontsize=10)
        ax.set_ylim(bottom=0)
    fig.supxlabel("SPI-12 at October")
    fig.supylabel("Days above 30 °C, September–October")
    handles, labels = axes.flat[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside lower right", ncols=3)
    fig.suptitle(
        "Heat at flowering against water supply, seasons 1989–2023, "
        "wheat–sheep zone",
        fontweight="bold",
    )
    savefig(fig, "phase05_s06_heat_and_water")
    plt.close(fig)


def main() -> None:
    apply_style()
    regions = pd.read_csv(
        TABLES_DIR / "phase05_s06_region_shares.csv", dtype={"aagis_code": str}
    )
    season_counts(pd.read_csv(TABLES_DIR / "phase05_s06_season_counts.csv"))
    late_share(regions, pd.read_csv(TABLES_DIR / "phase05_s06_group_shares.csv"))
    heat_and_water(regions)


if __name__ == "__main__":
    main()
