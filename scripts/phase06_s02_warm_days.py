"""Phase 06 Step 02 — warm days at flowering above six thresholds.

Counts, per cropping cell and season 1989–2023, the days with tmax above 24, 26,
28, 30, 32 and 34 °C in September–October and takes the regional means. Their
differences are the 2 °C bands of the design (PROJECT_LOG, Phase 06 Step 01, §7a);
the regional mean of a difference is the difference of the regional means.

Usage:
    python scripts/phase06_s02_warm_days.py

Output (data/processed/indicators/flowering_stress/):
    warm_days_region.parquet   aagis_code, season_year, warm_gt24 … warm_gt34

Validation (exit code 1 on failure): counts within 0–61 and not rising with the
threshold; the counts above 30, 32 and 34 °C equal those of Phase 04 Step 06.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.indicators._base import (  # noqa: E402
    TMAX,
    RegionAggregator,
    get_cropping_cells,
)
from src.indicators.flowering_stress import (  # noqa: E402
    StressSpec,
    flowering_stress_counts,
    region_stress_summary,
)
from src.models.season_bootstrap import SEASONS  # noqa: E402
from src.models.yield_model import BAND_THRESHOLDS, BANDS_PARQUET  # noqa: E402
from src.processing.feature_panel import load_region_season_features  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

SPECS = tuple(
    StressSpec(f"warm_gt{t}", TMAX, "gt", float(t), (9, 10), f"Days with tmax > {t} °C")
    for t in BAND_THRESHOLDS
)


def main() -> None:
    cells = get_cropping_cells()
    agg, frames = None, []
    for year in SEASONS:
        ds = flowering_stress_counts(int(year), SPECS)
        if agg is None:
            agg = RegionAggregator(cells, ds.lat.values, ds.lon.values)
        frames.append(region_stress_summary(ds, cells, int(year), aggregator=agg))
        log.info("%d done", year)
    long = pd.concat(frames, ignore_index=True)
    wide = (
        long.assign(aagis_code=long["aagis_code"].astype(str))
        .rename(columns={"year": "season_year"})
        .pivot(index=["aagis_code", "season_year"], columns="indicator", values="mean")
    )[[s.name for s in SPECS]]

    errors = []
    v = wide.to_numpy()
    if not (np.isfinite(v).all() and v.min() >= 0 and v.max() <= 61 + 1e-6):
        errors.append("counts missing or outside 0-61")
    if (np.diff(v, axis=1) > 1e-6).any():
        errors.append("counts rise with the threshold")
    old = load_region_season_features().reindex(wide.index)
    for t in (30, 32, 34):
        gap = (wide[f"warm_gt{t}"] - old[f"hot_days_gt{t}_sep_oct"]).abs().max()
        log.info("above %d °C: largest difference from Phase 04 %.2e days", t, gap)
        if not gap < 1e-3:
            errors.append(f"counts above {t} °C differ from Phase 04")
    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")

    tmp = BANDS_PARQUET.with_suffix(".parquet.part")
    wide.reset_index().rename_axis(columns=None).to_parquet(tmp, index=False)
    tmp.replace(BANDS_PARQUET)
    log.info("Saved -> %s (%d rows)", BANDS_PARQUET, len(wide))


if __name__ == "__main__":
    main()
