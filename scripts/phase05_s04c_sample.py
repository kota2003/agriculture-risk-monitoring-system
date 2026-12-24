"""Phase 05 Step 04c — daily values of the cell sample for the threshold fits.

Takes about ten evenly spread cells per broadacre region and stores their daily
T_max (Sep–Oct), T_min (Aug–Oct) and rainfall (Apr–Oct), 1961–2024. No threshold
fit is made here.

Usage:
    python scripts/phase05_s04c_sample.py [--workers N]
    (after phase05_s02_block_series.py and phase05_s02_screening.py)

Output:
    data/processed/evt/pot/daily_sample.nc

Validation (exit code 1 on failure): no missing day; the highest value of each
season equals the Step 02 block series at every sampled cell.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import xarray as xr  # noqa: E402

from src.indicators._base import (  # noqa: E402
    RAIN,
    RegionAggregator,
    get_cropping_cells,
    load_silo_year,
)
from src.models import pot  # noqa: E402
from src.models.block_maxima import (  # noqa: E402
    BLOCK_DIR,
    BLOCK_VARIABLES,
    broadacre_codes,
    load_block_series,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

YEARS = range(1961, 2025)


def season_maximum(name: str, daily: np.ndarray) -> np.ndarray:
    """(season, cell) block maxima on the fitted scale from the daily sample."""
    if name != "cdd_apr_oct":
        return (BLOCK_VARIABLES[name].sign * daily).max(axis=1)
    out = np.zeros((daily.shape[0], daily.shape[2]))
    for c in range(daily.shape[2]):
        length, season = pot.dry_spells(daily[:, :, c])
        np.maximum.at(out[:, c], season, length)
    return out


def main(workers: int) -> None:
    cells = get_cropping_cells()
    per_cell = pd.read_parquet(BLOCK_DIR.parent / "screening_cells.parquet")
    use = np.all(
        [
            per_cell.loc[per_cell["variable"] == n, "eligible"].to_numpy(dtype=bool)
            for n in pot.DAILY
        ],
        axis=0,
    )
    rows = pot.sample_cells(cells, use, broadacre_codes())
    sample = cells.iloc[rows]
    n = sample.groupby("aagis_code").size()
    log.info("%d cells in %d regions (%d to %d)", rows.size, n.size, n.min(), n.max())

    grid = load_silo_year(RAIN, 1961)
    agg = RegionAggregator(sample, grid["lat"].values, grid["lon"].values)
    flat = np.ravel_multi_index(
        (agg.li, agg.lo), (grid.sizes["lat"], grid.sizes["lon"])
    )

    errors, arrays = [], {}
    with ProcessPoolExecutor(workers) as pool:
        for name in pot.DAILY:
            jobs = [pool.submit(pot.window_days, name, y, flat) for y in YEARS]
            daily = np.stack([j.result() for j in jobs])
            missing = int(np.isnan(daily).sum())
            block = load_block_series(name).values[:, rows]
            differ = int((np.abs(season_maximum(name, daily) - block) > 1e-4).sum())
            log.info(
                "%s: %d days per season, %d missing; %d of %d season maxima differ "
                "from Step 02",
                name,
                daily.shape[1],
                missing,
                differ,
                block.size,
            )
            if missing or differ:
                errors.append(f"{name}: missing days or different season maxima")
            arrays[name] = (("season", f"day_{name}", "cell"), daily)

    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")

    ds = xr.Dataset(
        arrays,
        coords={
            "season": np.array(YEARS),
            "row": ("cell", rows),
            "lat": ("cell", sample["lat"].to_numpy(dtype=float)),
            "lon": ("cell", sample["lon"].to_numpy(dtype=float)),
            "aagis_code": ("cell", sample["aagis_code"].astype(int).to_numpy()),
        },
        attrs={"note": "daily values in physical units; row = cropping-cell number"},
    )
    path = pot.SAMPLE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".nc.part")
    ds.to_netcdf(tmp, encoding={k: {"zlib": True, "complevel": 4} for k in arrays})
    tmp.replace(path)
    log.info("Saved -> %s", path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 05 Step 04c: daily sample")
    parser.add_argument(
        "--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) // 2))
    )
    main(parser.parse_args().workers)
