"""Phase 06 Step 03 — figures for the main model of one crop.

Usage:
    python scripts/phase06_s03_figures.py [--crop wheat]
    (after phase06_s03_main_model.py)

Outputs (outputs/figures/), with <crop> in the name:
    phase06_s03_<crop>_checks.png       heat effect in M1, the 18 checks, the placebo
    phase06_s03_<crop>_given_water.png  yield against hot days, both given water
    phase06_s03_<crop>_prediction.png   prediction of seasons left out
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

from src.models import season_bootstrap as sb  # noqa: E402
from src.models import yield_model as ym  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.viz.style import OKABE_ITO, apply_style, savefig  # noqa: E402

BLUE, ORANGE, GREY = OKABE_ITO[0], OKABE_ITO[3], "#777777"


def checks(table: pd.DataFrame, crop: str) -> None:
    order = ["M1", *(f"C{i}" for i in range(1, 19)), "placebo"]
    d = table.set_index("model").loc[order]
    y = np.arange(len(d), dtype=float)
    y[1:] += 0.5
    y[-1] += 0.5
    color = [BLUE, *["#444444"] * 18, ORANGE]
    refit = (d["interval"] == "range of refits").to_numpy()
    fig, ax = plt.subplots(figsize=(10, 8.5), layout="constrained")
    for i, r in enumerate(d.itertuples()):
        ax.hlines(
            y[i],
            r.effect_pct_low,
            r.effect_pct_high,
            color=color[i],
            lw=6 if refit[i] else 1.6,
            alpha=0.35 if refit[i] else 1,
        )
        if not refit[i]:
            ax.plot(r.effect_pct_estimate, y[i], "o", color=color[i], ms=5)
    ax.axvline(0, color=GREY, lw=1)
    names = {"M1": "MAIN MODEL", "placebo": "PLACEBO: weather of the next season"}
    ax.set_yticks(y, [names.get(m, f"{m}  {r}") for m, r in d["label"].items()])
    ax.set_ylim(y[-1] + 0.7, -0.7)
    ax.set_xlabel(
        "Difference in yield for one standard deviation more heat at flowering (%)"
    )
    ax.set_title(f"{crop.capitalize()}: heat at flowering and yield, at given rainfall")
    handles = [
        plt.Line2D([], [], color="#444444", marker="o", lw=1.6, label="95% interval"),
        plt.Line2D([], [], color="#444444", lw=6, alpha=0.35, label="Range of refits"),
    ]
    fig.legend(handles=handles, loc="outside lower right", ncols=2)
    savefig(fig, f"phase06_s03_{crop}_checks")
    plt.close(fig)


def given_water(panel: pd.DataFrame, crop: str) -> None:
    """Added-variable plot; its slope is the heat coefficient of the main model."""
    d = ym.design(panel, ym.MAIN)
    rest = np.hstack([d.nuisance, d.x[:, :2]])
    r = sb.partial_out(rest, np.column_stack([d.x[:, 2], d.y]), np.ones(d.y.size))
    year = sb.SEASONS[d.season]
    slope = (r[:, 0] @ r[:, 1]) / (r[:, 0] @ r[:, 0])
    fig, ax = plt.subplots(figsize=(8.5, 6), layout="constrained")
    ax.plot(r[:, 0], 100 * r[:, 1], "o", color="#BBBBBB", ms=4, label="Region-season")
    m = pd.DataFrame(r, index=year).groupby(level=0).mean()
    ax.plot(m[0], 100 * m[1], "o", color=BLUE, ms=6, label="Mean of a season")
    far = m[1].abs().nlargest(6).index.union(m[0].abs().nlargest(4).index)
    # labels right and left in turn, from top to bottom, so that they do not overlap
    for k, s in enumerate(m.loc[far, 1].sort_values().index):
        right = k % 2 == 0
        ax.annotate(
            str(s),
            (m.loc[s, 0], 100 * m.loc[s, 1]),
            xytext=(7 if right else -7, 0),
            textcoords="offset points",
            fontsize=9,
            ha="left" if right else "right",
            va="center",
            bbox={"fc": "white", "ec": "none", "alpha": 0.8, "pad": 0.8},
        )
    x = np.array([r[:, 0].min(), r[:, 0].max()])
    ax.plot(x, 100 * slope * x, color=ORANGE, label="Main model")
    ax.axhline(0, color=GREY, lw=0.8)
    ax.axvline(0, color=GREY, lw=0.8)
    ax.set_xlabel("Hot days more or fewer than expected from trend and rainfall")
    ax.set_ylabel("Log yield against expectation (× 100)")
    ax.set_title(f"{crop.capitalize()}: what is left after trend and rainfall")
    fig.legend(loc="outside lower right", ncols=3)
    savefig(fig, f"phase06_s03_{crop}_given_water")
    plt.close(fig)


def prediction(summary: pd.DataFrame, seasons: pd.DataFrame, crop: str) -> None:
    fig, (a, b) = plt.subplots(
        1, 2, figsize=(12, 4.8), width_ratios=[1, 2], layout="constrained"
    )
    labels = ["Trend only", "+ annual rainfall", "SPI-12, SPI-3", "+ hot days"]
    a.bar(labels, summary["rmse_log"], color=["#BBBBBB"] * 3 + [BLUE], width=0.65)
    for i, v in enumerate(summary["rmse_log"]):
        a.annotate(f"{v:.3f}", (i, v), ha="center", va="bottom", fontsize=9)
    a.set_ylabel("Error of prediction (RMSE of log yield)")
    a.tick_params(axis="x", rotation=25)
    a.set_title("Seasons left out")
    gain = 100 * (seasons["M0"] - seasons["M1"])
    b.bar(seasons["season_year"], gain, color=np.where(gain > 0, BLUE, ORANGE))
    b.axhline(0, color=GREY, lw=0.8)
    b.set_ylabel("Fall in squared error (× 100)")
    b.set_title("What hot days add, season by season (above zero: better)")
    fig.suptitle(
        f"{crop.capitalize()}: prediction of seasons left out", fontweight="bold"
    )
    savefig(fig, f"phase06_s03_{crop}_prediction")
    plt.close(fig)


def main(crop: str) -> None:
    apply_style()
    stem = f"phase06_s03_{crop}"
    checks(pd.read_csv(TABLES_DIR / f"{stem}_checks.csv"), crop)
    given_water(ym.load_panel(crop), crop)
    prediction(
        pd.read_csv(TABLES_DIR / f"{stem}_prediction.csv"),
        pd.read_csv(TABLES_DIR / f"{stem}_season_error.csv"),
        crop,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 06 Step 03: figures")
    parser.add_argument(
        "--crop", default="wheat", choices=["wheat", "barley", "canola"]
    )
    main(parser.parse_args().crop)
