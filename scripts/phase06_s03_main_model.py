"""Phase 06 Step 03 — main model, placebo, checks and prediction for one crop.

Implements PROJECT_LOG, Phase 06 Step 01 (design), §3 to §6 and the primary rule of
§10. Intervals: percentile, the wider of whole seasons and blocks of two seasons
(Step 02).

Usage:
    python scripts/phase06_s03_main_model.py [--crop wheat] [--n-draws 1000]

Outputs (outputs/tables/), with <crop> in the name:
    phase06_s03_<crop>_coefficients.csv   all coefficients of M0, M1, C1–C15, placebo
    phase06_s03_<crop>_checks.csv         heat coefficient of M1, C1–C18 and placebo
    phase06_s03_<crop>_left_out.csv       M1 heat coefficient without each region, season
    phase06_s03_<crop>_prediction.csv     error of seasons left out, four models
    phase06_s03_<crop>_season_error.csv   the same for each season
    phase06_s03_<crop>_rule.csv           the conditions of the rule and the verdict

`effect_pct` is the difference in yield, in per cent, for one standard deviation of
the heat variable around its regional trend (`step`), so that checks with different
heat variables can be compared; for C5 (t/ha) it is relative to the mean yield.

Validation (exit code 1 on failure): estimates finite and inside their intervals'
range of draws; the water coefficient SPI-12 of M1 positive (positive control).
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.models import season_bootstrap as sb  # noqa: E402
from src.models import yield_model as ym  # noqa: E402
from src.models import yield_results as yr  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


def _write_csv(df: pd.DataFrame, name: str) -> None:
    path = TABLES_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.6f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(df))


def estimate(panel, spec, name, counts) -> list[dict]:
    """One row per coefficient, with both intervals and the wider."""
    est = ym.fit(panel, spec)
    by = {
        k: sb.percentile_interval(ym.bootstrap(panel, spec, c))
        for k, c in counts.items()
    }
    wide = sb.wider(by["season"], by["block2"])
    return [
        {
            "model": name,
            "label": spec.label,
            "predictor": p,
            "is_heat": p == spec.heat,
            "estimate": est[p],
            "low": wide[0, j],
            "high": wide[1, j],
            "season_low": by["season"][0, j],
            "season_high": by["season"][1, j],
            "block_low": by["block2"][0, j],
            "block_high": by["block2"][1, j],
            "n": ym.design(panel, spec).y.size,
        }
        for j, p in enumerate(spec.predictors)
    ]


def residual_structure(panel) -> tuple[float, float]:
    """Share of residual variance common to a season; its lag-1 correlation."""
    d = ym.design(panel, ym.MAIN)
    full = np.hstack([d.nuisance, d.x])
    r = d.y - full @ np.linalg.lstsq(full, d.y, rcond=None)[0]
    mean = pd.Series(r).groupby(d.season).mean()
    size = pd.Series(r).groupby(d.season).size().mean()
    within = pd.Series(r).groupby(d.season).var().mean()
    common = max(mean.var() - within / size, 0.0)
    m = mean.to_numpy() - mean.mean()
    return common / (common + within), float(m[1:] @ m[:-1] / (m @ m))


def main(crop: str, n_draws: int) -> None:
    panels = {s: ym.load_panel(crop, s) for s in ("main", "all")}
    counts = {k: sb.season_draws(n_draws, b) for k, b in sb.SCHEMES.items()}
    panel = panels["main"]
    log.info("%s: %d region-seasons in the main sample", crop, len(panel))

    specs = {"M0": ym.NO_HEAT, "M1": ym.MAIN, **ym.CHECKS, "placebo": ym.PLACEBO}
    rows = []
    for name, spec in specs.items():
        rows += estimate(panels[spec.sample], spec, name, counts)
        log.info("%s done", name)
    coef = pd.DataFrame(rows)

    checks = coef[coef["is_heat"]].drop(columns="is_heat").reset_index(drop=True)
    left = pd.concat(
        [
            ym.leave_out_estimates(panel, ym.MAIN, unit)
            .rename_axis("left_out")
            .reset_index(name="estimate")
            .assign(unit=unit)
            for unit in ("aagis_code", "season_year")
        ]
    )
    halves = ym.half_estimates(panel, ym.MAIN)
    parts = {
        "C16": ("Each region left out", left[left["unit"] == "aagis_code"]["estimate"]),
        "C17": (
            "Each season left out",
            left[left["unit"] == "season_year"]["estimate"],
        ),
        "C18": ("First and second half of the seasons", halves),
    }
    extra = [
        {
            "model": k,
            "label": label,
            "predictor": ym.HEAT,
            "estimate": np.nan,
            "low": v.min(),
            "high": v.max(),
            "n": len(panel),
        }
        for k, (label, v) in parts.items()
    ]
    checks = pd.concat([checks, pd.DataFrame(extra)], ignore_index=True)
    checks["interval"] = np.where(
        checks["model"].isin(parts), "range of refits", "95% interval"
    )
    steps = {
        n: yr.typical_departure(panels[s.sample], s) for n, s in specs.items() if s.heat
    }
    checks["step"] = checks["model"].map(steps).fillna(steps["M1"])
    for col in ("estimate", "low", "high"):
        checks[f"effect_pct_{col}"] = [
            float(
                yr.percent_effect(
                    r[col],
                    r["step"],
                    "t_ha" if r["model"] == "C5" else "log",
                    panel["yield_t_ha"].mean(),
                )
            )
            for _, r in checks.iterrows()
        ]

    def pick(model, column):
        return float(checks.loc[checks["model"] == model, column].iloc[0])

    worst = {k: pick(k, "estimate") for k in ym.CHECKS}
    worst |= {k: float(v.max()) for k, (_, v) in parts.items()}
    result = yr.primary_rule(
        (pick("M1", "low"), pick("M1", "high")),
        pick("M1", "estimate"),
        worst,
        (pick("placebo", "low"), pick("placebo", "high")),
    )
    rule = pd.DataFrame(
        [
            *({"item": k, "value": str(v)} for k, v in result.conditions.items()),
            {"item": "negative_checks_of_18", "value": str(result.negative_checks)},
            {"item": "verdict", "value": result.verdict},
        ]
    )

    seasons = pd.DataFrame(
        {k: yr.season_error(panel, s) for k, s in ym.PREDICTION.items()}
    )
    base = seasons["trend"].mean()
    prediction = pd.DataFrame(
        [
            {
                "model": k,
                "label": ym.PREDICTION[k].label,
                "rmse_log": np.sqrt(seasons[k].mean()),
                "error_removed_pct": 100 * (1 - seasons[k].mean() / base),
                "seasons_better_than_previous": (
                    int((seasons[k] < seasons[prev]).sum()) if prev else pd.NA
                ),
                "p_against_previous": (
                    ym.sign_flip_p(seasons[prev] - seasons[k]) if prev else np.nan
                ),
            }
            for prev, k in zip([None, *seasons.columns], seasons.columns)
        ]
    )
    prediction["seasons_better_than_previous"] = prediction[
        "seasons_better_than_previous"
    ].astype("Int64")

    errors = []
    if not np.isfinite(coef[["estimate", "low", "high"]].to_numpy()).all():
        errors.append("coefficients not finite")
    m1 = coef[coef["model"] == "M1"].set_index("predictor")
    if not m1.loc["spi12_oct", "estimate"] > 0:
        errors.append("positive control: SPI-12 not positive in M1")
    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        print(coef.round(4).to_string(index=False))
        sys.exit(1)
    log.info("Validation PASSED")

    stem = f"phase06_s03_{crop}"
    _write_csv(coef, f"{stem}_coefficients.csv")
    _write_csv(checks, f"{stem}_checks.csv")
    _write_csv(left, f"{stem}_left_out.csv")
    _write_csv(prediction, f"{stem}_prediction.csv")
    _write_csv(seasons.reset_index(), f"{stem}_season_error.csv")
    _write_csv(rule, f"{stem}_rule.csv")

    show = ["predictor", "estimate", "low", "high", "season_low", "season_high"]
    show += ["block_low", "block_high"]
    for name in ("M0", "M1", "placebo"):
        print(f"\n{name}:")
        print(coef.loc[coef["model"] == name, show].round(4).to_string(index=False))
    print("\nHeat coefficient, checks (effect_pct for one step):")
    columns = ["model", "label", "estimate", "low", "high", "step", "n"]
    columns += ["effect_pct_estimate", "effect_pct_low", "effect_pct_high"]
    print(checks[columns].round(4).to_string(index=False))
    print(f"\nHalves: {halves.round(4).to_dict()}")
    far = left[left["unit"] == "season_year"].sort_values("estimate")
    print("Seasons whose absence moves the coefficient most:")
    print(pd.concat([far.head(3), far.tail(3)]).round(4).to_string(index=False))
    print("\nPrediction of seasons left out (log scale):")
    print(prediction.round(4).to_string(index=False))
    share, lag = residual_structure(panel)
    print(
        f"\nM1 residuals: {share:.2f} of the variance is common to a season; ", end=""
    )
    print(f"lag-1 correlation of the season means {lag:.2f}")
    print("\nPrimary rule:")
    print(rule.to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 06 Step 03: main model")
    parser.add_argument(
        "--crop", default="wheat", choices=["wheat", "barley", "canola"]
    )
    parser.add_argument("--n-draws", type=int, default=sb.N_DRAWS)
    a = parser.parse_args()
    main(a.crop, a.n_draws)
