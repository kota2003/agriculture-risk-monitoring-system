"""Phase 05 Step 02b — screening of the GEV candidates.

Applies the rule fixed in PROJECT_LOG, Phase 05 Step 01 (point 8) to every
variable, including those excluded on theoretical grounds, so that each
exclusion can be checked (src/models/evt_screening.py). Fits here are
cell-wise; whether one shape per region is tenable is checked separately and
reported by region.

Usage:
    python scripts/phase05_s02_screening.py      (after phase05_s02_block_series.py)

Outputs:
    outputs/tables/phase05_s02_screening.csv           one row per variable
    outputs/tables/phase05_s02_screening_regions.csv   one row per variable, region
    data/processed/evt/screening_cells.parquet         one row per variable, cell
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import pandas as pd  # noqa: E402

from src.indicators._base import get_cropping_cells  # noqa: E402
from src.models.block_maxima import (  # noqa: E402
    BLOCK_DIR,
    BLOCK_VARIABLES,
    block_path,
    broadacre_codes,
    load_block_series,
)
from src.models.evt_screening import (  # noqa: E402
    cell_diagnostics,
    region_diagnostics,
    screen_variable,
)
from src.paths import TABLES_DIR  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

SCREEN_CSV: Path = TABLES_DIR / "phase05_s02_screening.csv"
REGION_CSV: Path = TABLES_DIR / "phase05_s02_screening_regions.csv"
CELLS_PARQUET: Path = BLOCK_DIR.parent / "screening_cells.parquet"


def _write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.4f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(df))


def main() -> None:
    log.info("Phase 05 Step 02b — screening")
    missing = [n for n in BLOCK_VARIABLES if not block_path(n).exists()]
    if missing:
        log.error("Missing series %s; run phase05_s02_block_series.py", missing)
        sys.exit(1)
    cells = get_cropping_cells()
    codes = broadacre_codes()
    broadacre = cells["aagis_code"].isin(codes).to_numpy()

    screen, regions, per_cell = [], [], []
    for name, var in BLOCK_VARIABLES.items():
        values = load_block_series(name).values.astype(float)
        diag = cell_diagnostics(values, var)
        screen.append(screen_variable(diag, broadacre, var))
        region = region_diagnostics(values, diag, cells)
        region.insert(0, "variable", name)
        region.insert(2, "broadacre", region["aagis_code"].isin(codes))
        regions.append(region)
        per_cell.append(
            pd.concat(
                [
                    cells[["lat", "lon", "aagis_code"]].reset_index(drop=True),
                    diag.assign(variable=name),
                ],
                axis=1,
            )
        )
        log.info("%s: %s", name, screen[-1]["status"])

    table, region_table = pd.DataFrame(screen), pd.concat(regions, ignore_index=True)
    _write_csv(table, SCREEN_CSV)
    _write_csv(region_table, REGION_CSV)
    tmp = CELLS_PARQUET.with_suffix(".parquet.part")
    pd.concat(per_cell, ignore_index=True).to_parquet(tmp, index=False)
    tmp.replace(CELLS_PARQUET)
    log.info("Saved -> %s", CELLS_PARQUET)

    print(table.drop(columns="description").set_index("variable").T.to_string())
    b = region_table[region_table.broadacre]
    print("\nBroadacre regions where one shape is rejected (H > 2):")
    for name, g in b.groupby("variable", sort=False):
        bad = g.loc[g.one_shape_tenable.eq(False), "aagis_code"].tolist()
        print(f"  {name}: {len(bad)} of {len(g)} {bad}")


if __name__ == "__main__":
    main()
