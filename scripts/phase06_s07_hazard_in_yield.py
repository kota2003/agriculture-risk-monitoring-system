"""Phase 06 Step 07 — the change in climate since 1961 in yield terms (exploratory).

Implements PROJECT_LOG, Phase 06 Step 01 (design), §7c; see
`src/models/hazard_yield.py` for what the figures mean and what was settled before
the first run.

Usage:
    python scripts/phase06_s07_hazard_in_yield.py [--n-draws 1000]

Expected, written before the first run: the water part is negative with an interval
that reaches or includes zero, because the trends in SPI are uncertain (moderate
confidence); the heat part is near zero with a wide interval, because the heat
coefficients are (high); with piecewise water the water part is of similar size or
smaller (low).

Outputs:
    outputs/tables/phase06_s07_hazard_in_yield.csv   per crop, model, unit, component
    outputs/figures/phase06_s07_hazard_in_yield.png  the group figures

Validation (exit code 1 on failure): values finite; the parts add up; for the main
model the result equals coefficient times trend change (Phase 05, Step 06).
"""

from __future__ import annotations

import argparse
import logging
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

from src.models import compound  # noqa: E402
from src.models import hazard_yield as hy  # noqa: E402
from src.models import season_bootstrap as sb  # noqa: E402
from src.models import yield_model as ym  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.processing.feature_panel import load_region_season_features  # noqa: E402
from src.viz.style import OKABE_ITO, apply_style, savefig  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

CROPS = ("wheat", "barley", "canola")
MODELS = {"M1": ym.MAIN, "C4": ym.CHECKS["C4"]}
LABELS = {"M1": "Main model", "C4": "Water piecewise linear"}


def crop_table(crop: str, features: pd.DataFrame, n_draws: int, errors: list):
    panel = ym.load_panel(crop)
    regions = sorted(panel["aagis_code"].unique())
    values, years = hy.climate_values(features, regions)
    rows = []
    for name, spec in MODELS.items():
        est, draws = hy.translate(panel, values, years, spec, n_draws)
        if name == "M1":
            coef = ym.fit(panel, spec)
            direct = coef[ym.HEAT] * compound.trend_change(values[ym.HEAT], years)
            if not np.allclose(direct, est[:, 0], atol=1e-9):
                errors.append(f"{crop}: heat part is not coefficient times change")
        if not np.allclose(est[:, 0] + est[:, 1], est[:, 2]):
            errors.append(f"{crop}, {name}: parts do not add up")
        units = {"all regions": np.arange(len(regions))}
        units |= {c: np.array([i]) for i, c in enumerate(regions)}
        for unit, pick in units.items():
            low, high = sb.wider(
                *(
                    sb.percentile_interval(d[:, pick].mean(axis=1))
                    for d in draws.values()
                )
            )
            for j, component in enumerate(hy.COMPONENTS):
                rows.append(
                    {
                        "crop": crop,
                        "model": name,
                        "unit": unit,
                        "component": component,
                        "effect_pct": 100 * np.expm1(est[pick, j].mean()),
                        "low": 100 * np.expm1(low[j]),
                        "high": 100 * np.expm1(high[j]),
                        "n_regions": pick.size,
                    }
                )
        log.info("%s, %s done", crop, name)
    return pd.DataFrame(rows)


def figure(table: pd.DataFrame) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.8), sharey=True, layout="constrained")
    look = {"M1": (OKABE_ITO[0], "o", -0.12), "C4": ("#888888", "s", 0.12)}
    for ax, crop in zip(axes, CROPS):
        for name, (color, marker, shift) in look.items():
            t = table[
                (table["crop"] == crop)
                & (table["model"] == name)
                & (table["unit"] == "all regions")
            ].set_index("component")
            t = t.loc[list(hy.COMPONENTS)]
            x = np.arange(len(t)) + shift
            ax.vlines(x, t["low"], t["high"], color=color, lw=2)
            ax.plot(x, t["effect_pct"], marker, color=color, ms=6, label=LABELS[name])
        ax.axhline(0, color="#777777", lw=1)
        ax.set_xticks(np.arange(3), ["Hot days", "Rainfall", "Together"])
        ax.set_xlim(-0.5, 2.5)
        ax.set_title(crop.capitalize())
    axes[0].set_ylabel("Difference in yield (%)")
    handles, names = axes[0].get_legend_handles_labels()
    fig.legend(handles, names, loc="outside lower right", ncols=2)
    fig.suptitle(
        "Yield associated with the change in climate along its trend, 1961 to 2023",
        fontweight="bold",
    )
    savefig(fig, "phase06_s07_hazard_in_yield")
    plt.close(fig)


def main(n_draws: int) -> None:
    features, errors = load_region_season_features(), []
    table = pd.concat(
        [crop_table(c, features, n_draws, errors) for c in CROPS], ignore_index=True
    )
    if not np.isfinite(table[["effect_pct", "low", "high"]].to_numpy()).all():
        errors.append("values not finite")
    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")
    path = TABLES_DIR / "phase06_s07_hazard_in_yield.csv"
    tmp = path.with_suffix(".csv.part")
    table.to_csv(tmp, index=False, float_format="%.4f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(table))
    print("\nMean over the regions of the main sample:")
    print(table[table["unit"] == "all regions"].round(1).to_string(index=False))
    single = table[(table["unit"] != "all regions") & (table["component"] != "heat")]
    clear = single[single["high"] < 0].groupby(["crop", "model", "component"]).size()
    print("\nRegions whose interval lies below zero:")
    print(clear.to_string() if len(clear) else "none")
    apply_style()
    figure(table)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 06 Step 07: hazard in yield")
    parser.add_argument("--n-draws", type=int, default=sb.N_DRAWS)
    main(parser.parse_args().n_draws)
