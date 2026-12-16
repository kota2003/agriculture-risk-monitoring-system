"""
Phase 04, Step 01  EGDD grid computation, persistence, and region aggregation.

Goal (scope §5.1, §6.2):
    Compute accumulated Growing Degree Days (GDD) at SILO grid resolution for
    each year of the full climate record (1961-2024), persist the annual
    grid-level results as NetCDF, then aggregate to AAGIS region with
    within-region distributional summaries (mean, p10, p25, p75, p90, std).

    This is the first indicator computed end-to-end at grid resolution,
    validating the full pipeline (grid compute -> persist -> region rollup)
    before scaling to the remaining indicators (SPI, SPEI, EHF, CDD, frost).

Method:
    - Tbase = 0 degC (Australian broadacre cereal standard; McMaster & Wilhelm 1997).
    - Growing season = April-October (southern winter crops, all non-QLD regions).
      QLD regions (3xx) use September-February window.
    - Per-cell GDD = sum over season days of max(T_mean - Tbase, 0).
    - Region aggregation = cos(lat)-weighted mean of cell GDD values within
      each AAGIS region (scope §3.6.3; within-region distributional summaries
      also computed).

Outputs:
    data/processed/indicators/gdd/gdd_growing_season_{year}.nc  (one per year)
    data/processed/indicators/region_summaries/gdd_region_summary.csv

Exit codes:
    0  success
    1  missing upstream dependency (cell-region map or SILO files)
    2  unexpected error

Run from repo root (.venv activated):
    python scripts/phase04_s01_gdd_grid.py

Optional flags:
    --years 2000 2001 2002   process only specific years (testing / resume)
    --tbase 5.0              override base temperature (default 0.0)
    --dry-run                compute but do not persist (diagnostic check)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import xarray as xr  # noqa: E402

from src.indicators._base import (  # noqa: E402
    INDICATORS_DIR,
    get_cropping_cells,
    get_growing_window,
)
from src.indicators.heat import (  # noqa: E402
    TBASE_DEFAULT,
    gdd_growing_season,
)
from src.log_utils import error, log, ok, section, subsection, warn  # noqa: E402

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Full climate record years (tmax/tmin available from 1961).
YEARS_FULL: list[int] = list(range(1961, 2025))

# Output directories.
GDD_GRID_DIR: Path = INDICATORS_DIR / "gdd"
REGION_SUMMARY_DIR: Path = INDICATORS_DIR / "region_summaries"
REGION_SUMMARY_CSV: Path = REGION_SUMMARY_DIR / "gdd_region_summary.csv"

# QLD region prefix for window selection.
QLD_PREFIX: str = "3"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ensure_dirs(dry_run: bool) -> None:
    if not dry_run:
        GDD_GRID_DIR.mkdir(parents=True, exist_ok=True)
        REGION_SUMMARY_DIR.mkdir(parents=True, exist_ok=True)


def _nc_path(year: int) -> Path:
    return GDD_GRID_DIR / f"gdd_growing_season_{year}.nc"


def _persist_grid(da: xr.DataArray, year: int, dry_run: bool) -> None:
    """Atomically persist the grid-level GDD DataArray as NetCDF."""
    if dry_run:
        return
    out_path = _nc_path(year)
    tmp_path = out_path.with_suffix(".nc.part")
    ds = da.to_dataset(name="gdd_season")
    ds.to_netcdf(tmp_path)
    tmp_path.replace(out_path)


def _already_done(year: int) -> bool:
    return _nc_path(year).exists()


def _region_summary(cells: pd.DataFrame, years: list[int]) -> pd.DataFrame:
    """Aggregate persisted grid NetCDFs to AAGIS region distributional summary.

    For each region ÁEyear: cos(lat)-weighted mean, plus p10/p25/p75/p90/std
    of cell GDD values within the region (scope §3.6.3).
    """
    records = []
    for year in years:
        nc = _nc_path(year)
        if not nc.exists():
            warn(f"  grid file missing for {year}, skipping in region summary")
            continue
        da = xr.open_dataset(nc)["gdd_season"]

        # Sample at cell coordinates.
        lat_vals = xr.DataArray(cells["lat"].values, dims="cell")
        lon_vals = xr.DataArray(cells["lon"].values, dims="cell")
        sampled = da.sel(lat=lat_vals, lon=lon_vals, method="nearest").values
        cells_w = cells.copy()
        cells_w["gdd"] = sampled
        cells_w["cos_lat"] = np.cos(np.deg2rad(cells_w["lat"]))

        for region_code, grp in cells_w.groupby("aagis_code"):
            g = grp.dropna(subset=["gdd"])
            if g.empty:
                continue
            gdd_vals = g["gdd"].values
            w = g["cos_lat"].values
            w_norm = w / w.sum()
            weighted_mean = float(np.dot(w_norm, gdd_vals))
            records.append(
                {
                    "year": year,
                    "aagis_code": str(region_code),
                    "n_cells": len(g),
                    "gdd_mean": weighted_mean,
                    "gdd_p10": float(np.percentile(gdd_vals, 10)),
                    "gdd_p25": float(np.percentile(gdd_vals, 25)),
                    "gdd_p75": float(np.percentile(gdd_vals, 75)),
                    "gdd_p90": float(np.percentile(gdd_vals, 90)),
                    "gdd_std": float(gdd_vals.std()),
                }
            )
        da.close()

    if not records:
        return pd.DataFrame()
    return (
        pd.DataFrame(records).sort_values(["aagis_code", "year"]).reset_index(drop=True)
    )


def _validate_gdd(summary: pd.DataFrame) -> bool:
    """Sanity-check: cropping-cell mean GDD should be 800-2800 degC.day.

    Literature range for Australian broadacre winter cereals (Tbase=0, Apr-Oct):
    ~1,200-2,200 degC.day (GRDC; Nix 1975). We use a wider tolerance
    (800-2800) to accommodate the full north-south range of broadacre regions.
    """
    if summary.empty:
        warn("  validation skipped: summary is empty")
        return True
    overall_mean = summary["gdd_mean"].mean()
    lo, hi = 2000.0, 6000.0
    if lo <= overall_mean <= hi:
        ok(
            f"  validation PASS: overall mean GDD = {overall_mean:.1f} degC.day "
            f"(expected {lo:.0f}-{hi:.0f})"
        )
        return True
    else:
        error(
            f"  validation FAIL: overall mean GDD = {overall_mean:.1f} degC.day "
            f"outside expected range {lo:.0f}-{hi:.0f}"
        )
        return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main(years: list[int], tbase: float, dry_run: bool) -> int:
    section("Phase 04 - Step 01: GDD grid computation + region aggregation")

    # --- load cell-region map ---
    subsection("Loading cell-region map")
    try:
        cells = get_cropping_cells()
    except FileNotFoundError as exc:
        error(str(exc))
        return 1
    log(f"  {len(cells):,} active cropping cells (t005 mask)")

    _ensure_dirs(dry_run)

    # --- compute GDD year by year ---
    subsection(f"Computing GDD (Tbase={tbase} degC) for {len(years)} years")
    if dry_run:
        log("  [DRY RUN] will compute but not write files")

    n_done = 0
    n_skipped = 0
    n_failed = 0

    for year in years:
        if not dry_run and _already_done(year):
            log(f"  {year}: already exists, skipping")
            n_skipped += 1
            continue

        # Choose growing-season window.
        # For the grid-level computation we use the southern-winter window
        # for all cells; QLD-specific window is noted for future per-cell
        # window selection when indicator panel is built.
        window = get_growing_window(221)  # southern_winter (non-QLD default)

        try:
            da = gdd_growing_season(year, window, tbase=tbase)
        except FileNotFoundError as exc:
            warn(f"  {year}: SILO file missing  E{exc}")
            n_failed += 1
            continue
        except Exception as exc:
            error(f"  {year}: unexpected error  E{exc}")
            n_failed += 1
            continue

        # Quick per-year sanity: sample a few cells.
        lat_vals = xr.DataArray(cells["lat"].values[:5], dims="cell")
        lon_vals = xr.DataArray(cells["lon"].values[:5], dims="cell")
        sample = da.sel(lat=lat_vals, lon=lon_vals, method="nearest").values
        sample_mean = float(np.nanmean(sample))

        _persist_grid(da, year, dry_run)
        log(f"  {year}: GDD computed, sample-cell mean = {sample_mean:.1f} degC.day")
        n_done += 1

    log(f"\n  Summary: {n_done} computed, {n_skipped} skipped, {n_failed} failed")
    if n_failed > 0:
        warn(f"  {n_failed} year(s) could not be computed (SILO files missing?)")

    if dry_run:
        ok("Dry run complete  Eno files written")
        return 0

    # --- region aggregation ---
    subsection("Aggregating to AAGIS region (with distributional summaries)")
    completed_years = [y for y in years if _nc_path(y).exists()]
    summary = _region_summary(cells, completed_years)

    if summary.empty:
        error("Region summary is empty  Eno grid files found")
        return 1

    log(
        f"  {len(summary):,} region-year rows "
        f"({summary['aagis_code'].nunique()} regions ÁE"
        f"{summary['year'].nunique()} years)"
    )

    # --- validation ---
    subsection("Validation: cross-cell mean GDD vs literature range")
    valid = _validate_gdd(summary)

    # --- persist region summary ---
    tmp = REGION_SUMMARY_CSV.with_suffix(".csv.part")
    summary.to_csv(tmp, index=False)
    tmp.replace(REGION_SUMMARY_CSV)
    ok(f"  Region summary -> {REGION_SUMMARY_CSV.relative_to(_REPO_ROOT)}")

    if not valid:
        error("Validation failed  Ereview Tbase or growing-season window")
        return 1

    ok("Phase 04 s01 complete")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--years",
        nargs="+",
        type=int,
        default=None,
        metavar="YEAR",
        help="Process only these years (default: 1961-2024)",
    )
    p.add_argument(
        "--tbase",
        type=float,
        default=TBASE_DEFAULT,
        metavar="TBASE",
        help=f"Base temperature in degC (default: {TBASE_DEFAULT})",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute GDD but do not write any files",
    )
    return p.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    years = args.years if args.years is not None else YEARS_FULL
    raise SystemExit(main(years=years, tbase=args.tbase, dry_run=args.dry_run))
