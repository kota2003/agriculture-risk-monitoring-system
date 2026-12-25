"""Phase 04 Step 03 — SPEI grid computation (corrected in Step 08).

Computes SPEI-3 and SPEI-12 for 1970–2024 at every cropping cell and the monthly
regional means. Rainfall and pan evaporation are read once for all years; nothing
is held on the full continental grid except one year of output at a time.

Usage:
    python scripts/phase04_s03_spei_grid.py [--dry-run]

Outputs (data/processed/indicators/spei/):
    params/spei_params_k{k}.nc         distribution per cell and calendar month
    annual/{year}.spei{k}.nc           SPEI (month, lat, lon)
    spei_region_timeseries.parquet     regional means per month

Years already on disk are read, not computed again. Files made with another
distribution or estimator are never reused: the script stops and asks for them to
be moved.

Validation (exit code 1 on failure):
  - every mapped cropping cell has a distribution in every calendar month and a
    value in every month whose total lies inside the record;
  - over the baseline, the mean of the index is within ±0.5 of 0 and its standard
    deviation between 0.5 and 1.5.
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
    EVAP,
    INDICATORS_DIR,
    RegionAggregator,
    finite_cell_index,
    get_cropping_cells,
    open_indicator_dataarray,
    open_indicator_dataset,
)
from src.indicators.coverage import complete_months  # noqa: E402
from src.indicators.drought import (  # noqa: E402
    EVAP_BASELINE_END,
    EVAP_BASELINE_START,
    INDEX_BOUND,
    SPEI_DISTRIBUTION,
    SPEI_METHOD,
    SPEI_SCALES,
    fit_spei_params,
    monthly_balance,
    spei_for_year,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

SPEI_YEARS: list[int] = list(range(EVAP_BASELINE_START, 2025))
BASELINE_YEARS: list[int] = list(range(EVAP_BASELINE_START, EVAP_BASELINE_END + 1))

SPEI_DIR: Path = INDICATORS_DIR / "spei"
REGION_TS_PATH: Path = SPEI_DIR / "spei_region_timeseries.parquet"


def _params_path(k: int) -> Path:
    return SPEI_DIR / "params" / f"spei_params_k{k}.nc"


def _annual_path(k: int, year: int) -> Path:
    return SPEI_DIR / "annual" / f"{year}.spei{k}.nc"


def _other_definition() -> list[Path]:
    """Files on disk not made with the present distribution and estimator."""
    paths = [_params_path(k) for k in SPEI_SCALES]
    paths += [_annual_path(k, y) for k in SPEI_SCALES for y in SPEI_YEARS]
    found = []
    for path in filter(Path.exists, paths):
        with open_indicator_dataset(path) as ds:
            attrs = dict(ds.attrs)
            for var in ds.data_vars.values():
                attrs.update(var.attrs)
        made = (attrs.get("distribution"), attrs.get("method"))
        if made != (SPEI_DISTRIBUTION, SPEI_METHOD):
            found.append(path)
    return found


def _save_nc(data, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".nc.part")
    ds = data if hasattr(data, "data_vars") else data.to_dataset()
    ds.to_netcdf(
        tmp, encoding={n: {"zlib": True, "complevel": 4} for n in ds.data_vars}
    )
    tmp.replace(path)


def compute(k: int, balance, flat_idx, cells: pd.DataFrame, dry_run: bool):
    """Grids of one accumulation length: regional means and validation errors."""
    path = _params_path(k)
    if path.exists():
        with open_indicator_dataset(path) as ds:
            params = ds.load()
        log.info("SPEI-%d: parameters read from %s", k, path)
    else:
        params = fit_spei_params(BASELINE_YEARS, k, balance, flat_idx)
        if not dry_run:
            _save_nc(params, path)

    agg = RegionAggregator(cells, params["lat"].values, params["lon"].values)
    no_fit = int(np.isnan(agg.sample(params["l_scale"].values)).sum())
    frames, baseline, gaps, bound, total = [], [], 0, 0, 0
    for year in SPEI_YEARS:
        path = _annual_path(k, year)
        if path.exists():
            with open_indicator_dataarray(path) as da:
                values = da.values
        else:
            da = spei_for_year(year, params, balance, flat_idx)
            values = da.values
            if not dry_run:
                _save_nc(da, path)
        at_cells = agg.sample(values)[complete_months(year, k, SPEI_YEARS[0])]
        gaps += int(np.isnan(at_cells).sum())
        bound += int((np.abs(at_cells) > INDEX_BOUND - 1e-3).sum())
        total += at_cells.size
        if year <= EVAP_BASELINE_END:
            baseline.append(at_cells.ravel())
        for m in range(12):
            rows = agg.summarise(values[m], keep_empty=True)
            frames += [(year, m + 1, r["aagis_code"], r["mean"]) for r in rows]

    base = np.concatenate(baseline).astype(float)
    mean, std = float(np.nanmean(base)), float(np.nanstd(base))
    log.info(
        "SPEI-%d: cell-months without a distribution %d; cell-months without a "
        "value %d of %d; at the bound %d (%.3f%%); baseline mean %.3f, std %.3f",
        k,
        no_fit,
        gaps,
        total,
        bound,
        100 * bound / total,
        mean,
        std,
    )
    errors = []
    if no_fit or gaps:
        errors.append(f"SPEI-{k}: the grid has gaps")
    if not (abs(mean) < 0.5 and 0.5 < std < 1.5):
        errors.append(f"SPEI-{k}: baseline mean {mean:.3f}, std {std:.3f}")
    keys = ["year", "month", "aagis_code"]
    series = pd.DataFrame(frames, columns=[*keys, f"spei{k}_mean"]).set_index(keys)
    return series, errors


def main(dry_run: bool = False) -> None:
    other = _other_definition()
    if other:
        log.error(
            "%d files in %s were made with another definition (first: %s). "
            "Move the folder aside and run again.",
            len(other),
            SPEI_DIR,
            other[0].name,
        )
        sys.exit(1)

    cells = get_cropping_cells()
    flat_idx = finite_cell_index(EVAP, EVAP_BASELINE_START)
    log.info(
        "%d mapped cells; %d cells with data; reading %d years",
        len(cells),
        flat_idx.size,
        len(SPEI_YEARS),
    )
    balance = {y: monthly_balance(y, flat_idx) for y in SPEI_YEARS}
    log.info("Water balance read")

    series, errors = [], []
    for k in SPEI_SCALES:
        s, e = compute(k, balance, flat_idx, cells, dry_run)
        series.append(s)
        errors += e
    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")

    out = pd.concat(series, axis=1).reset_index()
    if dry_run:
        log.info("[DRY-RUN] nothing written; regional series has %d rows", len(out))
        return
    tmp = REGION_TS_PATH.with_suffix(".parquet.part")
    out.to_parquet(tmp, index=False)
    tmp.replace(REGION_TS_PATH)
    log.info("Saved -> %s (%d rows)", REGION_TS_PATH, len(out))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 04 Step 03: SPEI grids")
    parser.add_argument("--dry-run", action="store_true", help="compute, write nothing")
    main(parser.parse_args().dry_run)
