"""Phase 06 Step 02 — the samples of the yield models. No model is fitted.

Usage:
    python scripts/phase06_s02_sample.py

Outputs (outputs/tables/):
    phase06_s02_sample.csv       per crop and broadacre region with enough seasons
    phase06_s02_zero_yields.csv  region-seasons with a yield of zero

Validation (exit code 1 on failure): the main samples have the size stated in the
design (PROJECT_LOG, Phase 06 Step 01, §2) and every predictor of the main model,
the checks and the placebo has a value.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import pandas as pd  # noqa: E402

from src.models import yield_model as ym  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

DESIGN = {"wheat": (12, 420), "barley": (12, 420), "canola": (10, 301)}


def _write_csv(df: pd.DataFrame, name: str) -> None:
    path = TABLES_DIR / name
    tmp = path.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.4f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(df))


def main() -> None:
    specs = (ym.MAIN, ym.PLACEBO, *ym.CHECKS.values(), *ym.PREDICTION.values())
    predictors = sorted({p for s in specs for p in s.predictors})
    rows, zeros, errors = [], [], []
    for crop, expected in DESIGN.items():
        p = ym.load_panel(crop, "all")
        zero = p[p["yield_t_ha"] == 0]
        zeros.append(zero.assign(crop=crop))
        g = p.groupby(["aagis_code", "region", "zone"])
        t = g.agg(
            seasons=("yield_t_ha", "count"),
            zero_yields=("yield_t_ha", lambda y: int((y == 0).sum())),
            first=("season_year", "min"),
            last=("season_year", "max"),
            median_yield=("yield_t_ha", "median"),
            median_production_rse=("production_rse", "median"),
        ).reset_index()
        t.insert(0, "crop", crop)
        t["main_sample"] = t["zone"] == ym.MAIN_ZONE
        rows.append(t)
        main_part = t[t["main_sample"]]
        size = (len(main_part), int(main_part["seasons"].sum()))
        log.info("%s: %d regions, %d region-seasons in the main sample", crop, *size)
        if size != expected:
            errors.append(f"{crop}: main sample {size}, design {expected}")
        gaps = p[predictors].isna().sum()
        for name, n in gaps[gaps > 0].items():
            errors.append(f"{crop}: {name} missing in {n} region-seasons")
    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")

    sample = pd.concat(rows, ignore_index=True)
    columns = ["crop", "aagis_code", "region", "zone", "season_year", "production_rse"]
    zero = pd.concat(zeros, ignore_index=True)[columns]
    _write_csv(sample, "phase06_s02_sample.csv")
    _write_csv(zero, "phase06_s02_zero_yields.csv")
    print(sample.drop(columns="region").round(2).to_string(index=False))
    print("\nZero yields:")
    print(zero.to_string(index=False))


if __name__ == "__main__":
    main()
