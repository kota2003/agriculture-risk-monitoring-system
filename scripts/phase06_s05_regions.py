"""Phase 06 Step 05 — effects region by region, partly pooled (exploratory).

Implements PROJECT_LOG, Phase 06 Step 01 (design), §7b, for all broadacre regions
with enough seasons. How differences between regions are judged was settled before
the first run and departs from the design; see `src/models/regional_effects.py`.

Usage:
    python scripts/phase06_s05_regions.py [--crop wheat] [--n-draws 1000]

Outputs (outputs/tables/), with <crop> in the name:
    phase06_s05_<crop>_regions.csv      own and pooled estimate per region
    phase06_s05_<crop>_between.csv      mean, spread between regions and its test

`effect_pct` is the difference in yield, in per cent, for one unit of SPI, or for
one standard deviation of the region's own hot days around their trend (`step`).
Regions are ranked nowhere unless `differ` is true.

Validation (exit code 1 on failure): values finite; every pooled estimate lies
between the region's own estimate and the mean.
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

from src.models import regional_effects as rg  # noqa: E402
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
    tmp = path.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.6f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(df))


def main(crop: str, n_draws: int) -> None:
    panel = ym.load_panel(crop, "all")
    names = panel.groupby("aagis_code")[["region", "zone"]].first()
    r = rg.split(panel)
    log.info("%s: %d regions, %d region-seasons", crop, r.codes.size, len(panel))
    b, v = rg.region_fits(r)
    est = rg.pool(b, v)
    draws = {
        k: rg.pooled_draws(r, sb.season_draws(n_draws, n))
        for k, n in sb.SCHEMES.items()
    }
    log.info("draws done")
    reference = rg.q_reference(panel, r, n_draws=n_draws)
    log.info("reference done")

    def wide(key):
        return sb.wider(*(sb.percentile_interval(draws[k][key]) for k in sb.SCHEMES))

    pooled, mean = wide("pooled"), wide("mean")
    heat = ym.MAIN.predictors.index(ym.HEAT)
    steps = np.ones_like(b)
    steps[:, heat] = [
        yr.typical_departure(panel[panel["aagis_code"] == c], ym.MAIN) for c in r.codes
    ]
    rows, between, errors = [], [], []
    for j, name in enumerate(ym.MAIN.predictors):
        for i, code in enumerate(r.codes):
            values = {
                "own": b[i, j],
                "pooled": est["pooled"][i, j],
                "low": pooled[0, i, j],
                "high": pooled[1, i, j],
            }
            pct = {
                f"effect_pct_{k}": 100 * np.expm1(x * steps[i, j])
                for k, x in values.items()
            }
            rows.append(
                {
                    "predictor": name,
                    "aagis_code": code,
                    "region": names.loc[code, "region"],
                    "zone": names.loc[code, "zone"],
                    "seasons": r.y[i].size,
                    **values,
                    "own_se": np.sqrt(v[i, j]),
                    "weight_on_own": est["weight_on_own"][i, j],
                    "step": steps[i, j],
                    **pct,
                }
            )
            a, z = sorted((b[i, j], est["mean"][j]))
            if not a - 1e-9 <= est["pooled"][i, j] <= z + 1e-9:
                errors.append(f"{name}, {code}: pooled estimate outside its range")
        p = (1 + (reference[:, j] >= est["q"][j]).sum()) / (1 + n_draws)
        zone = names.loc[r.codes, "zone"].to_numpy() == ym.MAIN_ZONE
        between.append(
            {
                "predictor": name,
                "mean": est["mean"][j],
                "low": mean[0, j],
                "high": mean[1, j],
                "tau": est["tau"][j],
                "q": est["q"][j],
                "q_expected": reference[:, j].mean(),
                "p": p,
                "differ": p < 0.05,
                "median_own_wheat_sheep": np.median(b[zone, j]),
                "median_own_high_rainfall": np.median(b[~zone, j]),
                "regions": r.codes.size,
            }
        )
    regions, between = pd.DataFrame(rows), pd.DataFrame(between)
    numbers = regions.select_dtypes("number").to_numpy(dtype=float)
    if not np.isfinite(numbers).all():
        errors.append("values not finite")
    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")
    _write_csv(regions, f"phase06_s05_{crop}_regions.csv")
    _write_csv(between, f"phase06_s05_{crop}_between.csv")

    print("\nBetween regions (log yield per unit):")
    print(between.round(4).to_string(index=False))
    show = ["aagis_code", "zone", "own", "own_se", "weight_on_own", "pooled"]
    show += ["low", "high", "step", "effect_pct_pooled", "effect_pct_low"]
    show += ["effect_pct_high"]
    for name in ym.MAIN.predictors:
        t = regions[regions["predictor"] == name]
        print(f"\n{name}: interval of the pooled effect excludes zero in ", end="")
        print(f"{int(((t['low'] > 0) | (t['high'] < 0)).sum())} of {len(t)} regions")
        print(t[show].round(3).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 06 Step 05: regions")
    parser.add_argument(
        "--crop", default="wheat", choices=["wheat", "barley", "canola"]
    )
    parser.add_argument("--n-draws", type=int, default=sb.N_DRAWS)
    a = parser.parse_args()
    main(a.crop, a.n_draws)
