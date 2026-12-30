"""Phase 06 Step 06 — the three crops side by side.

Collects the results of Steps 03 to 05 for wheat, barley and canola, all obtained
with the same code. Nothing is fitted here. Wheat carries the verdict; barley and
canola are the replication.

Usage:
    python scripts/phase06_s06_crops.py
    (after the scripts of Steps 03 to 05 for each crop)

Outputs:
    outputs/tables/phase06_s06_crops.csv     verdict, effects and checks per crop
    outputs/figures/phase06_s06_crops.png    water by range and heat in four models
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

from src.paths import TABLES_DIR  # noqa: E402
from src.viz.style import OKABE_ITO, apply_style, savefig  # noqa: E402

CROPS = ("wheat", "barley", "canola")
COLORS = dict(zip(CROPS, (OKABE_ITO[0], OKABE_ITO[3], OKABE_ITO[2])))
RANGES = {
    "slope below -1": "−1 to −2",
    "slope -1 to 0": "0 to −1",
    "slope above 0": "+1 to 0",
}
MODELS = {
    "M1": "Main model",
    "C1": "Region and\nseason effects",
    "C4": "Water piecewise\nlinear",
    "C6": "Poisson",
    "placebo": "Placebo\n(next season)",
}


def read(step: str, crop: str, name: str) -> pd.DataFrame:
    return pd.read_csv(TABLES_DIR / f"phase06_{step}_{crop}_{name}.csv")


def one_unit_drier(row: pd.Series) -> tuple[float, float, float]:
    """Change in yield (%) for one unit less of the index: estimate, low, high."""
    e, low, high = (100 * np.expm1(-row[k]) for k in ("estimate", "high", "low"))
    return e, low, high


def collect() -> pd.DataFrame:
    rows = []
    for crop in CROPS:
        rule = read("s03", crop, "rule").set_index("item")["value"]
        prediction = read("s03", crop, "prediction").set_index("model")
        between = read("s05", crop, "between").set_index("predictor")

        def add(quantity, estimate, low=np.nan, high=np.nan, text=""):
            rows.append(
                {
                    "crop": crop,
                    "quantity": quantity,
                    "estimate": estimate,
                    "low": low,
                    "high": high,
                    "text": text,
                }
            )

        add("verdict on heat", np.nan, text=rule["verdict"])
        add("negative checks of 18", float(rule["negative_checks_of_18"]))
        for r in read("s03", crop, "checks").itertuples():
            if r.model in MODELS:
                add(
                    f"heat, {r.model} (%, one sd)",
                    r.effect_pct_estimate,
                    r.effect_pct_low,
                    r.effect_pct_high,
                )
        shape = read("s04", crop, "water_shape").set_index(["index", "quantity"])
        for quantity, label in RANGES.items():
            add(
                f"SPI-12 {label} (%)",
                *one_unit_drier(shape.loc[("spi12_oct", quantity)]),
            )
        for m in ("rain", "M0", "M1"):
            add(f"error removed, {m} (%)", prediction.loc[m, "error_removed_pct"])
        for name, r in between.iterrows():
            add(f"regions differ, {name} (p)", r["p"], text=str(r["differ"]))
    return pd.DataFrame(rows)


def figure(table: pd.DataFrame) -> None:
    fig, (a, b) = plt.subplots(
        1, 2, figsize=(14, 5.5), width_ratios=[2, 3], layout="constrained"
    )
    panels = (
        (a, [f"SPI-12 {x} (%)" for x in RANGES.values()], list(RANGES.values())),
        (b, [f"heat, {m} (%, one sd)" for m in MODELS], list(MODELS.values())),
    )
    for ax, quantities, labels in panels:
        for k, crop in enumerate(CROPS):
            t = table[table["crop"] == crop].set_index("quantity").loc[quantities]
            x = np.arange(len(t)) + 0.2 * (k - 1)
            ax.vlines(x, t["low"], t["high"], color=COLORS[crop], lw=2)
            ax.plot(
                x, t["estimate"], "o", color=COLORS[crop], ms=6, label=crop.capitalize()
            )
        ax.axhline(0, color="#777777", lw=1)
        ax.set_xticks(np.arange(len(labels)), labels)
        ax.set_ylabel("Difference in yield (%)")
    a.set_xlabel("SPI-12 at October")
    a.set_title("One unit less twelve-month rainfall")
    b.set_title("One standard deviation more hot days at flowering")
    handles, names = a.get_legend_handles_labels()
    fig.legend(handles, names, loc="outside lower right", ncols=3)
    fig.suptitle(
        "Water and heat in three crops, wheat–sheep zone, 95% intervals",
        fontweight="bold",
    )
    savefig(fig, "phase06_s06_crops")
    plt.close(fig)


def main() -> None:
    apply_style()
    table = collect()
    path = TABLES_DIR / "phase06_s06_crops.csv"
    tmp = path.with_suffix(".csv.part")
    table.to_csv(tmp, index=False, float_format="%.4f")
    tmp.replace(path)
    wide = table.assign(
        shown=[
            (
                r.text
                if np.isnan(r.estimate)
                else f"{r.estimate:.3g}"
                + ("" if np.isnan(r.low) else f" [{r.low:.3g}, {r.high:.3g}]")
            )
            for r in table.itertuples()
        ]
    ).pivot(index="quantity", columns="crop", values="shown")
    print(wide.loc[table["quantity"].unique(), list(CROPS)].to_string())
    figure(table)


if __name__ == "__main__":
    main()
