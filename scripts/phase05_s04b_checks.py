"""Phase 05 Step 04b — how far the drought result can be relied on.

Three questions asked after the frequencies had been seen:
  1. Does the broadacre median depend on a single season?
  2. How often do seasons in random order give a median as high as observed?
  3. Which part of the November–October water balance has changed, rainfall or
     pan evaporation?

Usage:
    python scripts/phase05_s04b_checks.py    (after phase05_s04b_accumulations.py)

Outputs (outputs/tables/):
    phase05_s04b_check_single_seasons.csv    questions 1 and 2
    phase05_s04b_check_water_balance.csv     question 3, per broadacre region
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.indicators._base import (
    get_cropping_cells,
    open_indicator_dataset,
)  # noqa: E402
from src.models import drought_frequency as dq  # noqa: E402
from src.models.block_maxima import broadacre_codes  # noqa: E402
from src.models.evt_stationary import RegionIndex  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402


def main() -> None:
    cells = get_cropping_cells()
    index = RegionIndex(cells, np.ones(len(cells), bool))
    codes = broadacre_codes()
    use = np.array([c in codes for c in index.regions])
    with open_indicator_dataset(dq.ACCUMULATION_FILE) as ds:
        totals = ds.load()

    rows = []
    for name, spec in dq.DROUGHT_INDICES.items():
        da = totals[name].sel(season=slice(spec.first, None))
        season = da["season"].values
        base = (season >= spec.baseline[0]) & (season <= spec.baseline[1])
        late = season > dq.LAST_EARLY
        share = index.mean(dq.drought_events(da.values, base, spec.family))[:, use]
        share = share[late]
        full = np.median(share.mean(axis=0))
        without = np.array(
            [
                np.median(np.delete(share, i, axis=0).mean(axis=0))
                for i in range(len(share))
            ]
        )
        order, _ = dq.reordered_shares(da.values, base, late, spec.family, index)
        order = np.median(order[:, 1][:, use], axis=1)
        rows.append(
            {
                "index": name,
                "late_share": full,
                "lowest_without_one_season": without.min(),
                "season_left_out": season[late][without.argmin()],
                "random_orders_at_or_above": (order >= full).mean(),
            }
        )
    single = pd.DataFrame(rows)

    # Rain minus evaporation is the SPEI-12 total, so evaporation is a difference.
    rain = index.mean(totals["spi12"].sel(season=slice(1971, None)).values)
    balance = index.mean(totals["spei12"].sel(season=slice(1971, None)).values)
    late = np.arange(1971, 1971 + len(rain)) > dq.LAST_EARLY
    water = pd.DataFrame({"aagis_code": index.regions})
    for name, v in (("rain", rain), ("evaporation", rain - balance)):
        water[f"{name}_1971_1990_mm"] = v[~late].mean(axis=0)
        water[f"{name}_change_mm"] = v[late].mean(axis=0) - v[~late].mean(axis=0)
    water = water[use]

    for df, name in ((single, "single_seasons"), (water, "water_balance")):
        path = TABLES_DIR / f"phase05_s04b_check_{name}.csv"
        df.to_csv(path, index=False, float_format="%.4f")
        print(f"\n{path.name}")
        print(df.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
