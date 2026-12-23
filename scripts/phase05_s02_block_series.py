"""Phase 05 Step 02a — seasonal block series per cropping cell.

Builds the (block x cell) series of the four GEV variables and the three
screened candidates (src/models/block_maxima.py), checks them, and tabulates
the facts to be known before anything is fitted: blocks per cell, blocks on a
hard bound, and ties.

Usage:
    python scripts/phase05_s02_block_series.py [--force]

Series already on disk are not rebuilt unless --force is given. T_max and T_min
extremes read the SILO daily archive; the others read Phase 04 grids.

Outputs:
    data/processed/evt/blocks/{variable}.nc     (block, cell), fitted scale
    outputs/tables/phase05_s02_block_facts.csv  one row per variable and scope

Validation (exit code 1 on failure): values within their hard bounds; T_max and
T_min extremes agree with the Phase 04 day counts in every cell and year (the
seasonal maximum is above 30 °C exactly when at least one day is counted above
30 °C, and likewise for minima below 2 °C).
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

from src.indicators._base import get_cropping_cells  # noqa: E402
from src.models.block_maxima import (  # noqa: E402
    BLOCK_VARIABLES,
    block_path,
    broadacre_codes,
    build_block_series,
    load_block_series,
    on_bound,
    save_block_series,
)
from src.paths import TABLES_DIR  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

FACTS_CSV: Path = TABLES_DIR / "phase05_s02_block_facts.csv"


def facts(values: np.ndarray, var) -> dict:
    finite = np.isfinite(values)
    n = finite.sum(axis=0)
    hit = on_bound(values, var) & finite
    low = hit & (values <= (var.lower if var.lower is not None else -np.inf) + 1e-4)
    distinct = 1 + (np.diff(np.sort(values, axis=0), axis=0) > 0).sum(axis=0)
    physical = np.sort(var.sign * np.array([np.nanmin(values), np.nanmax(values)]))
    return {
        "blocks": values.shape[0],
        "cells": values.shape[1],
        "min_blocks_per_cell": int(n.min()),
        "missing_blocks": int((~finite).sum()),
        "physical_min": round(float(physical[0]), 3),
        "physical_max": round(float(physical[1]), 3),
        "blocks_on_lower_bound": low.sum() / finite.sum(),
        "blocks_on_upper_bound": (hit & ~low).sum() / finite.sum(),
        "cells_with_10pct_on_bound": float((hit.sum(axis=0) >= 0.1 * n).mean()),
        "median_distinct_values": float(np.median(distinct)),
    }


def validate(series: dict[str, np.ndarray]) -> list[str]:
    errors = []
    for name, v in series.items():
        var = BLOCK_VARIABLES[name]
        if var.lower is not None and np.nanmin(v) < var.lower - 1e-4:
            errors.append(f"{name}: below its lower bound")
        if var.upper is not None and np.nanmax(v) > var.upper + 1e-4:
            errors.append(f"{name}: above its upper bound")
    for ext, count, limit in (
        ("txx_sep_oct", "hot_days_gt30_sep_oct", 30.0),
        ("tnn_aug_oct", "frost_days_lt2_aug_oct", -2.0),
    ):
        x, c = series[ext], series[count]
        ok = np.isfinite(x) & np.isfinite(c)
        clash = int(((x > limit) != (c > 0))[ok].sum())
        log.info("%s vs %s: %d of %d blocks disagree", ext, count, clash, ok.sum())
        if clash:
            errors.append(f"{ext} disagrees with {count} in {clash} blocks")
    return errors


def main(force: bool = False) -> None:
    log.info("Phase 05 Step 02a — block series")
    cells = get_cropping_cells()
    broadacre = cells["aagis_code"].isin(broadacre_codes()).to_numpy()
    series, rows = {}, []
    for name, var in BLOCK_VARIABLES.items():
        if block_path(name).exists() and not force:
            log.info("%s: on disk", name)
        else:
            log.info("%s: building %d–%d", name, var.first, var.last)
            save_block_series(build_block_series(var, cells))
        da = load_block_series(name)
        if not np.array_equal(
            da["aagis_code"].values, cells["aagis_code"].astype(int).to_numpy()
        ):
            log.error("%s: cells do not match the cell-region map; use --force", name)
            sys.exit(1)
        series[name] = da.values
        for scope, sel in (("all", slice(None)), ("broadacre", broadacre)):
            rows.append(
                {"variable": name, "role": var.role, "scope": scope}
                | facts(da.values[:, sel], var)
            )

    errors = validate(series)
    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")

    df = pd.DataFrame(rows)
    FACTS_CSV.parent.mkdir(parents=True, exist_ok=True)
    tmp = FACTS_CSV.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.6g")
    tmp.replace(FACTS_CSV)
    log.info("Saved -> %s", FACTS_CSV)
    b = df[df.scope == "broadacre"].drop(columns=["scope", "role"])
    print(b.set_index("variable").T.to_string(float_format="%.4g"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 05 Step 02a: block series")
    parser.add_argument("--force", action="store_true", help="rebuild every series")
    main(force=parser.parse_args().force)
