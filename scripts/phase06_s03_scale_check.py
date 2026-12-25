"""Phase 06 Step 03 — why the main model and the earlier partial correlations differ.

Written AFTER the result of the main model for wheat had been seen, to explain it;
it is not one of the checks named in the design and does not enter the rule.

Phase 04 Step 06 found a median partial correlation of −0.18 between hot days and
yield. It used yield in t/ha, one region at a time, with annual rainfall and SPI-3
as controls. This script changes one of these choices at a time.

Usage:
    python scripts/phase06_s03_scale_check.py [--crop wheat] [--n-draws 1000]

Output (outputs/tables/):
    phase06_s03_<crop>_scale_check.csv

Validation (exit code 1 on failure): the first row for wheat gives the Phase 04
value again.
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

WATER = {
    "annual rainfall, SPI-3": ("ann_rain", "spi3_oct"),
    "SPI-12, SPI-3": ym.WATER,
    "SPI-12, SPI-3 piecewise": ym.PIECEWISE_WATER,
}


def partial_correlations(panel: pd.DataFrame, spec: ym.Spec) -> np.ndarray:
    """Per region: hot days against the outcome, given trend and water."""
    out = []
    for _, g in panel.groupby("aagis_code"):
        d = ym.design(g, spec)
        rest = np.hstack([d.nuisance, d.x[:, :-1]])
        r = sb.partial_out(rest, np.column_stack([d.x[:, -1], d.y]), d.weights)
        out.append(np.corrcoef(r.T)[0, 1])
    return np.array(out)


def main(crop: str, n_draws: int) -> None:
    counts = [sb.season_draws(n_draws, b) for b in sb.SCHEMES.values()]
    rows = []
    for sample in ("all", "main"):
        panel = ym.load_panel(crop, sample)
        for outcome in ("yield_t_ha", "log_yield"):
            for label, water in WATER.items():
                spec = ym.MAIN._replace(predictors=(*water, ym.HEAT), outcome=outcome)
                r = partial_correlations(panel, spec)
                low, high = sb.wider(
                    *(
                        sb.percentile_interval(ym.bootstrap(panel, spec, c)[:, -1:])
                        for c in counts
                    )
                )[:, 0]
                pooled = (ym.fit(panel, spec)[ym.HEAT], low, high)
                pct = yr.percent_effect(
                    pooled,
                    yr.typical_departure(panel, spec),
                    "t_ha" if outcome == "yield_t_ha" else "log",
                    panel["yield_t_ha"].mean(),
                )
                rows.append(
                    {
                        "sample": sample,
                        "outcome": outcome,
                        "water": label,
                        "regions": r.size,
                        "median_partial_r": np.median(r),
                        "regions_negative": int((r < 0).sum()),
                        "pooled_effect_pct": pct[0],
                        "low": pct[1],
                        "high": pct[2],
                    }
                )
    table = pd.DataFrame(rows)
    if crop == "wheat":
        old = pd.read_csv(TABLES_DIR / "s06_indicator_yield_summary.csv")
        old = old[(old["commodity"] == crop) & (old["indicator"] == ym.HEAT)]
        column = next(c for c in old.columns if "partial" in c and "med" in c)
        before, now = float(old[column].iloc[0]), table["median_partial_r"].iloc[0]
        log.info("median partial correlation: Phase 04 %.4f, here %.4f", before, now)
        if abs(before - now) > 0.005:
            log.error("VALIDATION FAILED: Phase 04 value not reproduced")
            sys.exit(1)
        log.info("Validation PASSED")
    path = TABLES_DIR / f"phase06_s03_{crop}_scale_check.csv"
    tmp = path.with_suffix(".csv.part")
    table.to_csv(tmp, index=False, float_format="%.4f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(table))
    print("\nHot days and yield, by scale and water terms")
    print("(pooled effect and 95% interval: % for one standard deviation more heat):")
    print(table.round(3).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 06 Step 03: scale check")
    parser.add_argument(
        "--crop", default="wheat", choices=["wheat", "barley", "canola"]
    )
    parser.add_argument("--n-draws", type=int, default=sb.N_DRAWS)
    a = parser.parse_args()
    main(a.crop, a.n_draws)
