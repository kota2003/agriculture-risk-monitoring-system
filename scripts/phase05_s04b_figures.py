"""Phase 05 Step 04b — figures for the drought frequencies.

Usage:
    python scripts/phase05_s04b_figures.py   (after phase05_s04b_drought_frequency.py)

Outputs (outputs/figures/):
    phase05_s04b_area_in_drought.png   broadacre area in drought, each season
    phase05_s04b_late_share.png        share from 1991 by region against no change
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

from src.models.drought_frequency import LAST_EARLY  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.viz.style import OKABE_ITO, apply_style, savefig  # noqa: E402

BLUE, ORANGE, GREY = OKABE_ITO[0], OKABE_ITO[3], "#777777"
LABELS = {
    "spi12": "SPI-12, November–October",
    "spi3": "SPI-3, August–October",
    "spei12": "SPEI-12, November–October (from 1971)",
}


def area(seasons: pd.DataFrame) -> None:
    fig, axes = plt.subplots(
        3, 1, figsize=(11, 8.5), sharex=True, sharey=True, layout="constrained"
    )
    for ax, (name, label) in zip(axes, LABELS.items()):
        d = seasons[seasons["index"] == name]
        late = d["season"] > LAST_EARLY
        share = 100 * d["area_in_drought"]
        ax.bar(d["season"], share, color=np.where(late, ORANGE, BLUE), width=0.8)
        for part, color in ((~late, BLUE), (late, ORANGE)):
            s = d.loc[part, "season"]
            mean = share[part].mean()
            ax.hlines(mean, s.min() - 0.5, s.max() + 0.5, color=color, lw=2)
            ax.annotate(
                f"mean {mean:.1f}%",
                (s.min() - 0.3, mean),
                xytext=(0, 4),
                textcoords="offset points",
                fontsize=9,
                bbox={"fc": "white", "ec": "none", "alpha": 0.85, "pad": 1.5},
            )
        ax.axvline(LAST_EARLY + 0.5, color=GREY, lw=1, ls=":")
        ax.set_title(label)
        ax.set_ylabel("% of cropping area")
    fig.suptitle(
        "Broadacre cropping area at or below the baseline 1-in-20 level",
        fontweight="bold",
    )
    savefig(fig, "phase05_s04b_area_in_drought")
    plt.close(fig)


def late_share(regions: pd.DataFrame, summary: pd.DataFrame) -> None:
    regions = regions[regions["broadacre"]]
    codes = sorted(regions["aagis_code"].unique())
    names = regions.drop_duplicates("aagis_code").set_index("aagis_code")["region_name"]
    bottom = len(codes) + 0.6
    y = np.r_[np.arange(len(codes)), bottom]
    fig, axes = plt.subplots(1, 3, figsize=(14, 9), sharey=True, layout="constrained")
    for ax, (name, label) in zip(axes, LABELS.items()):
        r = regions[(regions["index"] == name) & (regions["quantity"] == "late")]
        s = summary[(summary["index"] == name) & (summary["quantity"] == "late")]
        d = pd.concat([r.sort_values("aagis_code"), s])
        ax.hlines(y, 100 * d["order_low"], 100 * d["order_high"], color="#CCCCCC", lw=9)
        ax.plot(100 * d["expected_late"], y, "|", color=GREY, ms=11, mew=1.8)
        ax.hlines(y, 100 * d["low"], 100 * d["high"], color=BLUE, lw=1.5)
        ax.plot(100 * d["estimate"], y, "o", color=BLUE, ms=5)
        ax.axhline(len(codes) - 0.2, color=GREY, lw=0.8, ls=":")
        ax.set_xlim(left=0)
        ax.set_title(label)
        ax.set_xlabel("% of seasons in drought, 1991–2024")
    axes[0].set_yticks(
        y,
        [
            *(
                f"{n if len(n) <= 34 else n[:33] + '…'}  {c}"
                for c, n in names[codes].items()
            ),
            "BROADACRE MEDIAN",
        ],
    )
    axes[0].set_ylim(bottom + 0.7, -0.7)
    handles = [
        plt.Line2D([], [], color=BLUE, marker="o", label="Observed, 95% interval"),
        plt.Line2D(
            [], [], color=GREY, marker="|", ls="", ms=11, label="Expected, no change"
        ),
        plt.Line2D(
            [], [], color="#CCCCCC", lw=9, label="95% range, seasons in random order"
        ),
    ]
    fig.legend(handles=handles, loc="outside lower right", ncols=3)
    fig.suptitle("Share of seasons in drought from 1991, by region", fontweight="bold")
    savefig(fig, "phase05_s04b_late_share")
    plt.close(fig)


def main() -> None:
    apply_style()
    read = {"dtype": {"aagis_code": str}}
    regions = pd.read_csv(TABLES_DIR / "phase05_s04b_region_drought.csv", **read)
    summary = pd.read_csv(TABLES_DIR / "phase05_s04b_broadacre_drought.csv")
    area(pd.read_csv(TABLES_DIR / "phase05_s04b_season_shares.csv"))
    late_share(regions, summary)


if __name__ == "__main__":
    main()
