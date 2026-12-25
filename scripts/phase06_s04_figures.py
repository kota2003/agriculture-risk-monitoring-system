"""Phase 06 Step 04 — figures: quantiles, heat by dryness, water shape, bands.

Usage:
    python scripts/phase06_s04_figures.py [--crop wheat]
    (after phase06_s04_tail_and_shape.py)

Outputs (outputs/figures/), with <crop> in the name:
    phase06_s04_<crop>_quantiles.png   water and heat across the yield distribution
    phase06_s04_<crop>_shape.png       water response, heat by dryness, 2 °C bands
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
from src.models import yield_results as yr  # noqa: E402
from src.models.yield_tail import QUANTILES  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.viz.style import OKABE_ITO, apply_style, savefig  # noqa: E402

BLUE, ORANGE, GREY = OKABE_ITO[0], OKABE_ITO[3], "#777777"
COLUMNS = ["estimate", "low", "high"]


def bars(ax, x, table, color) -> None:
    ax.vlines(x, table["low"], table["high"], color=color, lw=1.8)
    ax.plot(x, table["estimate"], "o", color=color, ms=6)
    ax.axhline(0, color=GREY, lw=1)


def quantile_figure(table: pd.DataFrame, heat_step: float, crop: str) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.8), layout="constrained")
    for ax, (name, step, color, title) in zip(
        axes,
        (
            ("spi12_oct", 1.0, BLUE, "One unit more SPI-12"),
            (ym.HEAT, heat_step, ORANGE, f"{heat_step:.1f} more hot days"),
        ),
    ):
        t = table[(table["predictor"] == name) & (table["quantile"] != "0.1 less 0.5")]
        t = t.assign(**{c: 100 * np.expm1(t[c] * step) for c in COLUMNS})
        bars(ax, np.arange(len(QUANTILES)), t, color)
        ax.set_xticks(np.arange(len(QUANTILES)), [str(q) for q in QUANTILES])
        ax.set_xlabel("Quantile of yield, given trend and weather (0.1 = poor)")
        ax.set_ylabel("Difference in yield (%)")
        ax.set_title(title)
    fig.suptitle(f"{crop.capitalize()}: poor against good seasons", fontweight="bold")
    savefig(fig, f"phase06_s04_{crop}_quantiles")
    plt.close(fig)


def shape_figure(water, cross, band, heat_step: float, crop: str) -> None:
    fig, (a, b, c) = plt.subplots(1, 3, figsize=(15, 4.8), layout="constrained")
    for name, label, color in (
        ("spi12_oct", "SPI-12", BLUE),
        ("spi3_oct", "SPI-3", OKABE_ITO[2]),
    ):
        s = water[water["index"] == name].set_index("quantity")["estimate"]
        x = np.array([-2.5, -1, 0, 2])
        rise = np.diff(x) * [
            s["slope below -1"],
            s["slope -1 to 0"],
            s["slope above 0"],
        ]
        y = np.r_[0, np.cumsum(rise)]
        a.plot(x, 100 * np.expm1(y - y[2]), color=color, label=label)
    a.axhline(0, color=GREY, lw=0.8)
    a.set_xlabel("Index at October")
    a.set_ylabel("Yield against index 0 (%)")
    a.set_title("Water response")
    a.legend(loc="lower right")

    t = cross[(cross["outcome"] == "log_yield") & (cross["quantity"] != "interaction")]
    t = t.assign(**{k: 100 * np.expm1(t[k] * heat_step) for k in COLUMNS})
    bars(b, np.arange(3), t, ORANGE)
    b.set_xticks(np.arange(3), ["Dry (−1)", "Average", "Wet (+1)"])
    b.set_xlim(-0.5, 2.5)
    b.set_xlabel("SPI-12 against the regional mean")
    b.set_ylabel("Difference in yield (%)")
    b.set_title(f"{heat_step:.1f} more hot days, by dryness")

    t = band.assign(**{k: 100 * np.expm1(band[k]) for k in COLUMNS})
    bars(c, np.arange(len(t)), t, ORANGE)
    names = [
        n.replace("band_", "").replace("_up", "+").replace("_", "–") for n in t["band"]
    ]
    c.set_xticks(np.arange(len(t)), names)
    c.set_xlabel("Daily maximum, September–October (°C)")
    c.set_ylabel("Difference in yield per day (%)")
    c.set_title("One day in the band instead of below 24 °C")
    fig.suptitle(f"{crop.capitalize()}: shape of the responses", fontweight="bold")
    savefig(fig, f"phase06_s04_{crop}_shape")
    plt.close(fig)


def main(crop: str) -> None:
    apply_style()
    read = {
        k: pd.read_csv(TABLES_DIR / f"phase06_s04_{crop}_{k}.csv")
        for k in ("quantiles", "water_shape", "interaction", "bands")
    }
    step = yr.typical_departure(ym.load_panel(crop), ym.MAIN)
    quantile_figure(read["quantiles"], step, crop)
    shape_figure(read["water_shape"], read["interaction"], read["bands"], step, crop)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 06 Step 04: figures")
    parser.add_argument(
        "--crop", default="wheat", choices=["wheat", "barley", "canola"]
    )
    main(parser.parse_args().crop)
