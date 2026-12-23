"""Phase 05 Step 04a — figures for the non-stationary fits.

Usage:
    python scripts/phase05_s04a_figures.py      (after phase05_s04a_trends.py)

Outputs (outputs/figures/):
    phase05_s04a_level_change.png        change in the 20-season level by region
    phase05_s04a_new_period.png          what a 1-in-20 season has become
    phase05_s04a_level_change_map.png    the same change on the map
    phase05_s04a_qq_{variable}.png       residuals of the main model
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

from src.models.block_maxima import BLOCK_DIR  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.viz.maps import region_choropleth  # noqa: E402
from src.viz.style import CMAP_ANOMALY, OKABE_ITO, apply_style, savefig  # noqa: E402

BLUE, ORANGE, GREY = OKABE_ITO[0], OKABE_ITO[3], "#777777"
LABELS = {
    "cdd_apr_oct": ("Longest dry spell, Apr–Oct", "days"),
    "txx_sep_oct": ("Hottest day, Sep–Oct", "°C"),
    "tnn_aug_oct": ("Coldest night, Aug–Oct", "°C"),
    "ehf_max_jul_jun": ("Maximum EHF, Jul–Jun", "°C²"),
}
MODELS = {"location": (BLUE, "o", -0.14), "location+scale": (ORANGE, "s", 0.14)}


def _short(name: str) -> str:
    return name if len(name) <= 34 else name[:33] + "…"


def forest(regions, summary, quantity: str, title: str, file: str, null: float) -> None:
    """Every broadacre region and the broadacre median, typical cell."""
    fig, axes = plt.subplots(1, 4, figsize=(16, 9), sharey=True, layout="constrained")
    codes = sorted(regions["aagis_code"].unique())
    names = regions.drop_duplicates("aagis_code").set_index("aagis_code")["region_name"]
    rows = {c: i for i, c in enumerate(codes)}
    bottom = len(codes) + 0.6
    for ax, (var, (label, unit)) in zip(axes, LABELS.items()):
        for model, (color, marker, shift) in MODELS.items():
            r = regions[
                (regions["variable"] == var)
                & (regions["product"] == "typical cell")
                & (regions["model"] == model)
                & (regions["quantity"] == quantity)
            ]
            s = summary[
                (summary["variable"] == var)
                & (summary["product"] == "typical cell")
                & (summary["model"] == model)
                & (summary["quantity"] == quantity)
            ]
            y = np.r_[r["aagis_code"].map(rows) + shift, bottom + shift]
            d = pd.concat([r, s])
            size = np.r_[np.full(len(r), 4.0), 7.0]
            ax.hlines(y, d["low"], d["high"], color=color, lw=1.3, alpha=0.8)
            for yi, est, ms in zip(y, d["estimate"], size):
                ax.plot(est, yi, marker, color=color, ms=ms)
        ax.axvline(null, color=GREY, lw=1)
        ax.axhline(len(codes) - 0.2, color=GREY, lw=0.8, ls=":")
        ax.set_title(label)
        if quantity == "new_period":
            ax.set_xscale("log")
            ax.set_xlim(1, 400)
            ax.set_xticks(
                [1, 2, 5, 10, 20, 50, 200], ["1", "2", "5", "10", "20", "50", "200"]
            )
            ax.minorticks_off()
            ax.set_xlabel("seasons")
        else:
            ax.set_xlabel(unit)
    axes[0].set_yticks(
        [*rows.values(), bottom],
        [*(f"{_short(names[c])}  {c}" for c in codes), "BROADACRE MEDIAN"],
    )
    axes[0].set_ylim(bottom + 0.7, -0.7)
    handles = [
        plt.Line2D(
            [], [], color=c, marker=m, label=f"Trend in {k.replace('+', ' and ')}"
        )
        for k, (c, m, _) in MODELS.items()
    ]
    fig.legend(handles=handles, loc="outside lower right", ncols=2)
    fig.suptitle(title, fontweight="bold")
    savefig(fig, file)
    plt.close(fig)


def change_map(regions: pd.DataFrame) -> None:
    fig, axes = plt.subplots(2, 2, figsize=(12, 10), layout="constrained")
    for ax, (var, (label, unit)) in zip(axes.flat, LABELS.items()):
        d = regions[
            (regions["variable"] == var)
            & (regions["product"] == "typical cell")
            & (regions["model"] == "location")
            & (regions["quantity"] == "level20_change")
        ]
        region_choropleth(
            d,
            "estimate",
            ax=ax,
            cmap=CMAP_ANOMALY,
            diverging=True,
            label=unit,
            title=label,
        )
    fig.suptitle(
        "Change in the 20-season level, first to last season (trend in location)",
        fontweight="bold",
    )
    savefig(fig, "phase05_s04a_level_change_map")
    plt.close(fig)


def qq(var: str, codes: list[str], names: pd.Series) -> None:
    data = np.load(BLOCK_DIR.parent / "trend" / f"{var}_residuals.npz")
    fig, axes = plt.subplots(4, 5, figsize=(15, 11.5), layout="constrained")
    for ax, code in zip(axes.flat, codes):
        z = np.sort(np.clip(data[code], -10, 50), axis=0)
        n = z.shape[0]
        q = -np.log(-np.log((np.arange(1, n + 1) - 0.44) / (n + 0.12)))
        lo, mid, hi = np.percentile(z, [10, 50, 90], axis=1)
        ax.plot([-2, 5], [-2, 5], color=GREY, lw=1)
        ax.fill_between(q, lo, hi, color=BLUE, alpha=0.25, lw=0)
        ax.plot(q, mid, ".-", color=BLUE, lw=1, ms=3.5)
        ax.set(xlim=(-2, 5), ylim=(-2.5, 7.5))
        ax.set_title(f"{code} {_short(names[code])}", fontsize=8.5)
    fig.suptitle(
        f"{LABELS[var][0]}: residuals of the trend model (median and 10–90% of cells)",
        fontweight="bold",
    )
    fig.supxlabel("Standard Gumbel quantile")
    fig.supylabel("Ordered residual")
    savefig(fig, f"phase05_s04a_qq_{var}")
    plt.close(fig)


def main() -> None:
    apply_style()
    regions = pd.read_csv(
        TABLES_DIR / "phase05_s04a_region_trends.csv", dtype={"aagis_code": str}
    )
    regions = regions[regions["broadacre"]]
    summary = pd.read_csv(TABLES_DIR / "phase05_s04a_broadacre_summary.csv")
    forest(
        regions,
        summary,
        "level20_change",
        "Change in the 20-season level between the climates of the first and last season",
        "phase05_s04a_level_change",
        0.0,
    )
    forest(
        regions,
        summary,
        "new_period",
        "Return period in the last climate of the level that was 1-in-20 in the first",
        "phase05_s04a_new_period",
        20.0,
    )
    change_map(regions)
    names = regions.drop_duplicates("aagis_code").set_index("aagis_code")["region_name"]
    for var in LABELS:
        qq(var, sorted(names.index), names)
    print("figures written")


if __name__ == "__main__":
    main()
