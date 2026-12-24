"""Phase 05 Step 04b — October accumulations per cropping cell.

Writes the totals behind the October SPI-12, SPI-3 (rainfall) and SPEI-12
(rainfall minus pan evaporation) for the 28,577 cropping cells, and checks them
against the stored index grids of Phase 04. No drought frequency is computed.

Usage:
    python scripts/phase05_s04b_accumulations.py [--workers N]

Output:
    data/processed/evt/drought/october_accumulations.nc

Validation (exit code 1 on failure): the index computed from each total agrees
with the stored grid, and drought is assigned identically by index and by total,
wherever the grid has a value; every gap in the grid is either a cell without a
log-logistic fit or a total below the lower end of that fit. The gaps are counted.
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
import xarray as xr  # noqa: E402
from scipy import stats  # noqa: E402

from src.indicators._base import (  # noqa: E402
    EVAP,
    INDICATORS_DIR,
    RAIN,
    RegionAggregator,
    get_cropping_cells,
    load_silo_year,
    open_indicator_dataset,
)
from src.indicators.drought import _loglogistic_fit  # noqa: E402
from src.models import drought_frequency as dq  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

LAST = 2024
FIRST = {RAIN: 1961, EVAP: 1970}
TOLERANCE = 1e-3  # index units; the stored grids are single precision


def _stored(index: dq.DroughtIndex, li, lo) -> np.ndarray:
    """(season, cell) October values of the Phase 04 grids."""
    out = []
    for year in range(index.first, LAST + 1):
        if index.family == "gamma":
            path = INDICATORS_DIR / "drought" / "spi" / f"{index.name}_{year}.nc"
        else:
            path = INDICATORS_DIR / "spei" / "annual" / f"{year}.{index.name}.nc"
        with open_indicator_dataset(path) as ds:
            da = ds[next(iter(ds.data_vars))].sel(month=10)
            out.append(np.asarray(da.values)[li, lo])
    return np.array(out)


def _index_values(x: np.ndarray, base: np.ndarray, family: str):
    """The index as Phase 04 defines it, cells it cannot fit, totals it leaves out."""
    if family == "gamma":
        shape, scale, zero = dq.gamma_fit(x[base])
        h = zero + (1 - zero) * stats.gamma.cdf(x, shape, scale=scale)
        no_fit, below = np.isnan(shape), np.zeros(x.shape, bool)
    else:
        fits = np.array([_loglogistic_fit(c) for c in x[base].T])
        alpha, beta, origin = fits.T
        no_fit, below = np.isnan(beta), x <= origin
        h = np.where(below, np.nan, stats.fisk.cdf(x - origin, beta, scale=alpha))
    return stats.norm.ppf(np.clip(h, 1e-6, 1 - 1e-6)), no_fit, below


def main(workers: int) -> None:
    cells = get_cropping_cells()
    grid = load_silo_year(RAIN, 1961)
    agg = RegionAggregator(cells, grid["lat"].values, grid["lon"].values)
    flat = np.ravel_multi_index(
        (agg.li, agg.lo), (grid.sizes["lat"], grid.sizes["lon"])
    )

    monthly: dict[str, dict[int, np.ndarray]] = {}
    with ProcessPoolExecutor(workers) as pool:
        for variable, first in FIRST.items():
            years = range(first, LAST + 1)
            jobs = {y: pool.submit(dq.monthly_cells, variable, y, flat) for y in years}
            monthly[variable] = {y: j.result() for y, j in jobs.items()}
            log.info("%s: %d years read", variable, len(jobs))
    balance = {y: monthly[RAIN][y] - e for y, e in monthly[EVAP].items()}

    errors, arrays = [], {}
    for name, index in dq.DROUGHT_INDICES.items():
        source = monthly[RAIN] if index.family == "gamma" else balance
        x = dq.october_totals(source, index.months, index.first, LAST)
        season = np.arange(index.first, LAST + 1)
        base = (season >= index.baseline[0]) & (season <= index.baseline[1])
        ours, no_fit, below = _index_values(x, base, index.family)
        stored = _stored(index, agg.li, agg.lo)
        gaps = np.isnan(stored)
        diff = float(np.nanmax(np.abs(ours - stored)))
        event = dq.drought_events(x, base, index.family)
        same = gaps | ((stored <= dq.EVENT_LEVEL) == (event == 1))
        log.info(
            "%s: %d seasons (%d in the baseline); largest difference from the grid "
            "%.1e; %d of %d cell-seasons assigned differently; no value in the grid: "
            "%d cells without a fit, %d cell-seasons below the support",
            name,
            season.size,
            base.sum(),
            diff,
            (~same).sum(),
            same.size,
            no_fit.sum(),
            below.sum(),
        )
        if diff > TOLERANCE:
            errors.append(f"{name}: differs from the stored grid by {diff:.4f}")
        if (~same).mean() > 1e-5:
            errors.append(f"{name}: drought assigned differently")
        if (gaps != (below | no_fit)).any():
            errors.append(f"{name}: unexplained gaps in the stored grid")
        if np.isnan(x).any():
            errors.append(f"{name}: missing totals")
        full = np.full((LAST - 1961 + 1, len(cells)), np.nan)
        full[index.first - 1961 :] = x
        arrays[name] = (("season", "cell"), full)

    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")

    ds = xr.Dataset(
        arrays,
        coords={
            "season": np.arange(1961, LAST + 1),
            "lat": ("cell", cells["lat"].to_numpy(dtype=float)),
            "lon": ("cell", cells["lon"].to_numpy(dtype=float)),
            "aagis_code": ("cell", cells["aagis_code"].astype(int).to_numpy()),
        },
        attrs={"long_name": "Totals ending in October", "amount": "mm"},
    )
    path = dq.ACCUMULATION_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".nc.part")
    ds.to_netcdf(tmp, encoding={n: {"zlib": True, "complevel": 4} for n in arrays})
    tmp.replace(path)
    log.info("Saved -> %s", path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 05 Step 04b: accumulations")
    parser.add_argument(
        "--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) // 2))
    )
    main(parser.parse_args().workers)
