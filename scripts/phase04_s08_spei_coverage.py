"""Phase 04 Step 08 — how much of the SPEI grids has no value.

Counts, per accumulation length, calendar month and region, the cropping cells
without a fitted distribution and the cell-seasons without a value. Run once on
the grids of Step 03 (--label before) and once on the corrected ones
(--label after). It reads the stored grids only and changes nothing.

Usage:
    python scripts/phase04_s08_spei_coverage.py --label before
    python scripts/phase04_s08_spei_coverage.py --label after

Outputs (outputs/tables/):
    phase04_s08_spei_coverage_{label}_regions.csv    30 regions
    phase04_s08_spei_coverage_{label}_summary.csv    20 broadacre / all regions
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
    open_indicator_dataarray,
    open_indicator_dataset,
)
from src.indicators.coverage import (  # noqa: E402
    complete_months,
    gap_table,
    pool_regions,
)
from src.indicators.drought import EVAP_BASELINE_START, SPEI_SCALES  # noqa: E402
from src.models.block_maxima import broadacre_codes  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

YEARS = np.arange(EVAP_BASELINE_START, 2025)


def measure(spei_dir: Path, k: int, cells: pd.DataFrame) -> pd.DataFrame:
    """Gap counts per calendar month and region for one accumulation length."""
    with open_indicator_dataset(spei_dir / "params" / f"spei_params_k{k}.nc") as ds:
        agg = RegionAggregator(cells, ds["lat"].values, ds["lon"].values)
        fitted = np.ones((12, len(cells)), bool)
        for name in ds.data_vars:
            fitted &= np.isfinite(agg.sample(ds[name].values))
    blank = np.empty((YEARS.size, 12, len(cells)), bool)
    for i, year in enumerate(YEARS):
        path = spei_dir / "annual" / f"{year}.spei{k}.nc"
        with open_indicator_dataarray(path) as da:
            blank[i] = ~np.isfinite(agg.sample(da.values))
    possible = np.array([complete_months(y, k, YEARS[0]) for y in YEARS])
    if not blank[~possible].all():
        raise ValueError(f"SPEI-{k} has values where the total is incomplete")
    if not blank[:, ~fitted].all():
        raise ValueError(f"SPEI-{k} has values in cells without a fit")
    table = gap_table(blank, fitted, possible, YEARS, agg.codes)
    table.insert(0, "scale", k)
    return table


def _save(table: pd.DataFrame, name: str) -> None:
    path = TABLES_DIR / name
    tmp = path.with_suffix(".csv.part")
    table.to_csv(tmp, index=False, float_format="%.6g", lineterminator="\n")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(table))


def main(label: str, spei_dir: Path) -> None:
    cells = get_cropping_cells()
    regions = pd.concat([measure(spei_dir, k, cells) for k in SPEI_SCALES])
    broad = regions.aagis_code.isin(broadacre_codes())
    regions.insert(3, "broadacre", broad)
    summary = pd.concat(
        [
            pool_regions(part, ["scale", "month"]).assign(cells=group)
            for group, part in (("broadacre", regions[broad]), ("all", regions))
        ]
    )
    _save(regions, f"phase04_s08_spei_coverage_{label}_regions.csv")
    _save(summary, f"phase04_s08_spei_coverage_{label}_summary.csv")

    for row in summary.itertuples():
        log.info(
            "SPEI-%-2d month %-2d %-9s  cells without a fit %5.1f%%  "
            "cell-seasons without a value %5.1f%% (beyond the fit: %d)  "
            "worst region %5.1f%%",
            row.scale,
            row.month,
            row.cells,
            100 * row.share_cells_no_fit,
            100 * row.share_blank,
            row.blank_outside_fit,
            100 * row.largest_region_share_blank,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 04 Step 08: SPEI coverage")
    parser.add_argument("--label", choices=("before", "after"), required=True)
    parser.add_argument("--spei-dir", type=Path, default=INDICATORS_DIR / "spei")
    args = parser.parse_args()
    main(args.label, args.spei_dir)
