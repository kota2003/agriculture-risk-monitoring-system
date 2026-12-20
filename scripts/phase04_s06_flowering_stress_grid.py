"""Phase 04 Step 06 — flowering-window heat and frost day counts.

Counts, per SILO cropping cell and year 1961–2024, the days with
tmax > 30/32/34 °C in September–October and tmin < 2/0 °C in August–October
(src/indicators/flowering_stress.py), and summarises them by AAGIS region.

Usage:
    python scripts/phase04_s06_flowering_stress_grid.py [--dry-run]

Outputs (data/processed/indicators/flowering_stress/):
    annual/{year}.flowering_stress.nc          one (lat, lon) variable per indicator
    flowering_stress_region_timeseries.parquet year, aagis_code, indicator,
                                               n_cells, mean, p10, p50, p90, std

`year` is the growing-season (calendar) year. Join to ABARES yields on
`season_year` (src/processing/crop_calendar.py).

Validation (exit code 1 on failure): counts within [0, days in window];
every indicator positive in at least one year.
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

from src.indicators._base import (  # noqa: E402
    INDICATORS_DIR,
    RegionAggregator,
    get_cropping_cells,
    open_indicator_dataset,
)
from src.indicators.flowering_stress import (  # noqa: E402
    FLOWERING_STRESS_SPECS,
    flowering_stress_counts,
    region_stress_summary,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

YEARS: list[int] = list(range(1961, 2025))
OUT_DIR: Path = INDICATORS_DIR / "flowering_stress"
ANNUAL_DIR: Path = OUT_DIR / "annual"
REGION_PATH: Path = OUT_DIR / "flowering_stress_region_timeseries.parquet"
WINDOW_DAYS = {9: 30, 10: 31, 8: 31}


def main(dry_run: bool = False) -> None:
    log.info("Phase 04 Step 06 — flowering-window heat and frost, dry_run=%s", dry_run)
    cells = get_cropping_cells()
    frames: list[pd.DataFrame] = []
    agg: RegionAggregator | None = None
    ever_positive = {s.name: False for s in FLOWERING_STRESS_SPECS}
    max_days = {
        s.name: sum(WINDOW_DAYS[m] for m in s.months) for s in FLOWERING_STRESS_SPECS
    }

    for year in YEARS:
        path = ANNUAL_DIR / f"{year}.flowering_stress.nc"
        if path.exists() and not dry_run:
            ds = open_indicator_dataset(path).load()
        else:
            try:
                ds = flowering_stress_counts(year)
            except FileNotFoundError as exc:
                log.warning("%d: skipped — %s", year, exc)
                continue
            if not dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".nc.part")
                ds.to_netcdf(tmp)
                tmp.replace(path)
        for name in ds.data_vars:
            v = ds[name].values[np.isfinite(ds[name].values)]
            if v.size and (v.min() < 0 or v.max() > max_days[name]):
                log.error("VALIDATION FAILED: %s out of range in %d", name, year)
                sys.exit(1)
            if v.size and v.max() > 0:
                ever_positive[name] = True
        if agg is None:
            agg = RegionAggregator(cells, ds.lat.values, ds.lon.values)
        frames.append(region_stress_summary(ds, cells, year, aggregator=agg))
        log.info("%d done", year)

    missing = [k for k, v in ever_positive.items() if not v]
    if missing:
        log.error("VALIDATION FAILED: never positive: %s", missing)
        sys.exit(1)
    log.info("Validation PASSED")

    df = pd.concat(frames, ignore_index=True).sort_values(
        ["indicator", "year", "aagis_code"]
    )
    if dry_run:
        log.info("[DRY-RUN] would write -> %s (%d rows)", REGION_PATH, len(df))
    else:
        tmp = REGION_PATH.with_suffix(".parquet.part")
        df.to_parquet(tmp, index=False)
        tmp.replace(REGION_PATH)
        log.info("Saved -> %s (%d rows)", REGION_PATH, len(df))
    log.info("Phase 04 Step 06 — complete.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 04 Step 06: flowering stress")
    parser.add_argument("--dry-run", action="store_true")
    main(dry_run=parser.parse_args().dry_run)
