"""Phase 05 Step 04c — figures for the threshold fits.

Usage:
    python scripts/phase05_s04c_figures.py       (after phase05_s04c_pot.py)

Outputs (outputs/figures/):
    phase05_s04c_levels.png              20-season levels, POT against GEV
    phase05_s04c_mean_excess_{var}.png   mean-residual-life plots by region
    phase05_s04c_qq.png                  excesses against the fitted GPD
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

from src.indicators._base import open_indicator_dataset  # noqa: E402
from src.models import pot  # noqa: E402
from src.models.block_maxima import BLOCK_VARIABLES  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.processing.yield_stats import REGION_MAPPING_CSV  # noqa: E402
from src.viz.style import OKABE_ITO, apply_style, savefig  # noqa: E402

BLUE, GREY = OKABE_ITO[0], "#777777"
LABELS = {
    "txx_sep_oct": ("Hottest day, Sep–Oct", "°C"),
    "tnn_aug_oct": ("Coldest night, Aug–Oct", "°C"),
    "cdd_apr_oct": ("Longest dry spell, Apr–Oct", "days"),
}
GRID = np.arange(80, 99.1, 0.5)


def levels(cells: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(14, 5.2), layout="constrained")
    for ax, (name, (label, unit)) in zip(axes, LABELS.items()):
        d = cells[cells["variable"] == name]
        x, y = d["level20_step03"], d["level20_pot"]
        ax.vlines(x, d["low"], d["high"], color=BLUE, lw=0.6, alpha=0.35)
        ax.plot(x, y, "o", color=BLUE, ms=3.5)
        ends = [min(x.min(), y.min()), max(x.max(), y.max())]
        ax.plot(ends, ends, color=GREY, lw=1)
        ax.set_title(label)
        ax.set_xlabel(f"GEV on season maxima ({unit})")
    axes[0].set_ylabel("Peaks over threshold, with 95% interval")
    fig.suptitle("20-season level at the sampled cells, two methods", fontweight="bold")
    savefig(fig, "phase05_s04c_levels")
    plt.close(fig)


def mean_excess(name: str, daily: np.ndarray, region: np.ndarray, names) -> None:
    fig, axes = plt.subplots(4, 5, figsize=(15, 11), sharex=True, layout="constrained")
    for ax, code in zip(axes.flat, np.unique(region)):
        for c in np.flatnonzero(region == code):
            if name == "cdd_apr_oct":
                v = pot.dry_spells(daily[:, :, c])[0]
            else:
                v = BLOCK_VARIABLES[name].sign * daily[:, :, c]
            ax.plot(GRID, pot.mean_excess(v, GRID), color=BLUE, lw=0.9, alpha=0.6)
        ax.axvline(pot.MAIN_PERCENTILE, color=GREY, lw=1, ls=":")
        ax.set_ylim(bottom=0)
        full = names[str(code)]
        ax.set_title(
            f"{code} {full if len(full) <= 34 else full[:33] + '…'}", fontsize=8.5
        )
    label, unit = LABELS[name]
    fig.suptitle(f"{label}: mean excess over the threshold", fontweight="bold")
    what = "dry spells" if name == "cdd_apr_oct" else "days"
    fig.supxlabel(f"Threshold (percentile of all {what}; dotted: the one used)")
    fig.supylabel(f"Mean excess ({unit})")
    savefig(fig, f"phase05_s04c_mean_excess_{name}")
    plt.close(fig)


def qq(ds) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(14, 5), sharey=True, layout="constrained")
    n_seasons = ds.sizes["season"]
    for ax, (name, (label, _)) in zip(axes, LABELS.items()):
        for c in range(ds.sizes["cell"]):
            e = pot.cell_events(name, ds[name].values[:, :, c], pot.MAIN_PERCENTILE)
            r = pot.exponential_residuals(e, pot.fit_gpd(e.excess, n_seasons))
            q = -np.log(1 - (np.arange(1, r.size + 1) - 0.44) / (r.size + 0.12))
            ax.plot(q, np.clip(r, 0, 12), color=BLUE, lw=0.6, alpha=0.25)
        ax.plot([0, 6], [0, 6], color=GREY, lw=1)
        ax.set(xlim=(0, 6), ylim=(0, 9), title=label)
        ax.set_xlabel("Unit exponential quantile")
    axes[0].set_ylabel("Transformed excess, one line per cell")
    fig.suptitle(
        "Excesses over the threshold against the fitted GPD", fontweight="bold"
    )
    savefig(fig, "phase05_s04c_qq")
    plt.close(fig)


def main() -> None:
    apply_style()
    levels(pd.read_csv(TABLES_DIR / "phase05_s04c_cells.csv"))
    names = pd.read_csv(REGION_MAPPING_CSV, dtype={"aagis_code": str})
    names = names.set_index("aagis_code")["region_name"]
    with open_indicator_dataset(pot.SAMPLE_FILE) as ds:
        ds = ds.load()
    for name in LABELS:
        mean_excess(name, ds[name].values, ds["aagis_code"].values, names)
    qq(ds)


if __name__ == "__main__":
    main()
