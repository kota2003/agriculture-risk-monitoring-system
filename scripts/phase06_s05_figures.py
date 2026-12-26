"""Phase 06 Step 05 — figure: water and heat effects by region.

Usage:
    python scripts/phase06_s05_figures.py [--crop wheat]   (after phase06_s05_regions.py)

Output (outputs/figures/):
    phase06_s05_<crop>_regions.png
"""

from __future__ import annotations

import argparse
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

from src.models import yield_model as ym  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.viz.style import OKABE_ITO, apply_style, savefig  # noqa: E402

COLORS = {ym.MAIN_ZONE: OKABE_ITO[0], "High Rainfall": OKABE_ITO[2]}
LABELS = {ym.MAIN_ZONE: "Wheat–sheep zone", "High Rainfall": "High-rainfall zone"}


def main(crop: str) -> None:
    apply_style()
    table = pd.read_csv(
        TABLES_DIR / f"phase06_s05_{crop}_regions.csv", dtype={"aagis_code": str}
    )
    panels = (
        ("spi12_oct", "One unit more SPI-12"),
        (ym.HEAT, "One standard deviation more hot days"),
    )
    fig, axes = plt.subplots(1, 2, figsize=(13, 7.5), sharey=True, layout="constrained")
    for ax, (name, title) in zip(axes, panels):
        t = table[table["predictor"] == name]
        # by zone, then by code: an order that says nothing about the size
        t = t.sort_values(["zone", "aagis_code"], ascending=[False, True])
        y = np.arange(len(t)) + 0.8 * (t["zone"] != ym.MAIN_ZONE).to_numpy()
        color = t["zone"].map(COLORS)
        ax.hlines(y, t["effect_pct_low"], t["effect_pct_high"], color=color, lw=2)
        ax.scatter(t["effect_pct_pooled"], y, color=color, s=32, zorder=3)
        low, high = t["effect_pct_low"].min(), t["effect_pct_high"].max()
        room = 0.25 * (high - low)
        own = t["effect_pct_own"].clip(low - room, high + room)
        ax.scatter(own, y, facecolors="none", edgecolors="#999999", s=26, zorder=2)
        ax.axvline(0, color="#777777", lw=1)
        ax.set_xlabel("Difference in yield (%)")
        ax.set_title(title)
    names = [
        f"{n if len(n) <= 36 else n[:35] + '…'}  {c}"
        for c, n in zip(t["aagis_code"], t["region"])
    ]
    axes[0].set_yticks(y, names)
    axes[0].set_ylim(y[-1] + 0.7, -0.7)
    marker = {"marker": "o", "ls": "", "ms": 6}
    handles = [
        plt.Line2D([], [], color=COLORS[z], marker="o", lw=2, label=LABELS[z])
        for z in COLORS
    ]
    handles.append(
        plt.Line2D([], [], color="#999999", mfc="none", label="Region alone", **marker)
    )
    fig.legend(handles=handles, loc="outside lower right", ncols=3)
    fig.suptitle(
        f"{crop.capitalize()}: effects by region, partly pooled, 95% intervals",
        fontweight="bold",
    )
    savefig(fig, f"phase06_s05_{crop}_regions")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 06 Step 05: figure")
    parser.add_argument(
        "--crop", default="wheat", choices=["wheat", "barley", "canola"]
    )
    main(parser.parse_args().crop)
