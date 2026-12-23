"""Phase 05 Step 03c — checks behind the reading of the stationary fits.

1. A suspect cold night. One cluster of cells in central-west New South Wales
   has a poor T_min fit caused by a single season (1999). The script shows the
   daily minima around that night and refits after dropping the season at the
   cells within 0.4, 0.8 and 1.2 degrees. A region mean needs every cell, so the
   region-season fit loses the whole 1999 season whatever the radius.
2. Dry spells as a drought measure. For six recognised drought seasons, the
   number of broadacre regions in which the season is among the six driest of
   its record, by longest dry spell and by October SPI-3 and SPI-12.

Usage:
    python scripts/phase05_s03_checks.py      (after phase05_s03_stationary_fits.py)

Outputs:
    outputs/tables/phase05_s03_check_cold_night.csv
    outputs/tables/phase05_s03_check_cold_night_daily.csv
    outputs/tables/phase05_s03_check_drought_seasons.csv
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.indicators._base import (  # noqa: E402
    INDICATORS_DIR,
    TMIN,
    get_cropping_cells,
    load_silo_year,
)
from src.models import evt_stationary as es  # noqa: E402
from src.models.block_maxima import (  # noqa: E402
    BLOCK_VARIABLES,
    broadacre_codes,
    load_block_series,
)
from src.models.evt_checks import (  # noqa: E402
    driest_counts,
    level20,
    without_block,
)
from src.paths import TABLES_DIR  # noqa: E402

CENTRE = (-32.0, 147.9)  # cell with the lowest PPCC of the cluster
SUSPECT_SEASON = 1999
RADII = (0.4, 0.8, 1.2)  # degrees
RING = (0.8, 1.3)  # surrounding cells used for comparison, degrees
DROUGHTS = [1982, 1994, 2002, 2006, 2018, 2019]
N_DRIEST = 6  # about one season in ten
BASELINE_1_IN_20 = -1.645


def _write(df: pd.DataFrame, name: str) -> None:
    path = TABLES_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.4f")
    tmp.replace(path)
    print(f"\n{path.name}\n{df.round(3).to_string(index=False)}")


def cold_night(cells: pd.DataFrame) -> None:
    lat, lon = cells["lat"].to_numpy(), cells["lon"].to_numpy()
    da = load_silo_year(TMIN, SUSPECT_SEASON)
    da = da.sel(time=slice(f"{SUSPECT_SEASON}-08-01", f"{SUSPECT_SEASON}-10-31"))
    centre = da.sel(lat=CENTRE[0], lon=CENTRE[1], method="nearest").load()
    night = int(np.argmin(centre.values))
    window = da.isel(time=slice(max(night - 3, 0), night + 4))
    r = np.hypot(window["lat"] - centre["lat"], window["lon"] - centre["lon"])
    ring = window.where((r > RING[0]) & (r < RING[1]))
    _write(
        pd.DataFrame(
            {
                "date": pd.DatetimeIndex(window["time"].values).strftime("%Y-%m-%d"),
                "tmin_centre": centre.sel(time=window["time"]).values,
                "tmin_surrounding_mean": ring.mean(["lat", "lon"]).values,
            }
        ),
        "phase05_s03_check_cold_night_daily.csv",
    )

    var = BLOCK_VARIABLES["tnn_aug_oct"]
    series = load_block_series(var.name)
    x = series.values.astype(float)
    row = int(np.flatnonzero(series["block"].values == SUSPECT_SEASON)[0])
    index = es.RegionIndex(cells, np.ones(len(cells), bool))
    shapes = pd.read_csv(TABLES_DIR / "phase05_s03_shapes.csv", dtype=str)
    own = shapes[shapes["variable"].eq(var.name) & shapes["treatment"].eq("cell-wise")]
    own_shape = np.isin(index.regions, own["aagis_code"])
    distance = np.hypot(lat - CENTRE[0], lon - CENTRE[1])
    base = level20(x, index, own_shape, var)
    rows = []
    for radius in RADII:
        new = level20(without_block(x, row, distance, radius), index, own_shape, var)
        near = distance < radius
        for code in np.unique(cells["aagis_code"].astype(str)[near]):
            j = index.regions.index(code)
            here = near & (cells["aagis_code"].astype(str) == code).to_numpy()
            rows.append(
                {
                    "radius_deg": radius,
                    "aagis_code": code,
                    "cells_changed": int(here.sum()),
                    "typical_cell_level20": base[1][j],
                    "typical_cell_change": new[1][j] - base[1][j],
                    "region_season_change_1999_dropped": new[2][j] - base[2][j],
                    "largest_cell_change": np.nanmax(np.abs(new[0] - base[0])[here]),
                }
            )
    _write(pd.DataFrame(rows), "phase05_s03_check_cold_night.csv")


def drought_seasons(cells: pd.DataFrame) -> None:
    codes = sorted(broadacre_codes())
    index = es.RegionIndex(cells, np.ones(len(cells), bool))
    cdd = load_block_series("cdd_apr_oct")
    table = pd.DataFrame(
        index.mean(cdd.values.astype(float)), cdd["block"].values, index.regions
    )[codes]
    out = {"cdd_among_driest": driest_counts(table, DROUGHTS, N_DRIEST, True)}
    for k in (3, 12):
        path = INDICATORS_DIR / "region_summaries" / f"spi{k}_region_summary.csv"
        d = pd.read_csv(path, dtype={"aagis_code": str})
        d = d[d["aagis_code"].isin(codes) & d["month"].eq(10)]
        spi = d.pivot(index="year", columns="aagis_code", values=f"spi{k}_mean")
        out[f"spi{k}_oct_among_driest"] = driest_counts(spi, DROUGHTS, N_DRIEST, False)
        out[f"spi{k}_oct_below_1_in_20"] = (spi.loc[DROUGHTS] <= BASELINE_1_IN_20).sum(
            axis=1
        )
    df = pd.DataFrame(out).rename_axis("season").reset_index()
    _write(df.assign(regions=len(codes)), "phase05_s03_check_drought_seasons.csv")


def main() -> None:
    cells = get_cropping_cells()
    cold_night(cells)
    drought_seasons(cells)


if __name__ == "__main__":
    main()
