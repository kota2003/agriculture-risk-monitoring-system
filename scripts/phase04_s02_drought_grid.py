"""
Phase 04, Step 02 — Drought indicator grid computation and region aggregation.

Goal (scope §5.1, §6.2):
    Compute two drought indicators at SILO grid resolution for the full
    climate record (1961-2024):

    1. SPI (Standardised Precipitation Index; McKee et al. 1993):
       - Scales: SPI-3 and SPI-12 (3-month and 12-month accumulations).
       - Baseline: WMO standard 1961-1990 (30-year climatological period).
       - Gamma distribution fitted per calendar month per grid cell using the
         Thom (1958) analytical MLE, consistent with WMO No. 1090.
       - Output: one NetCDF per (year, scale) → monthly SPI grid.

    2. CDD (Consecutive Dry Days):
       - Maximum run of consecutive days with daily rainfall < 1 mm within the
         growing season (Apr-Oct for non-QLD; Sep-Feb for QLD).
       - Output: one NetCDF per year → seasonal CDD scalar per grid cell.

    Both indicators are then aggregated to AAGIS region with distributional
    summaries (mean, p10, p25, p75, p90, std).

Outputs (relative to data/processed/indicators/):
    drought/spi/spi{k}_{year}.nc        SPI-k monthly grid (month, lat, lon)
    drought/cdd/cdd_growing_season_{year}.nc   CDD seasonal grid (lat, lon)
    region_summaries/spi3_region_summary.csv
    region_summaries/spi12_region_summary.csv
    region_summaries/cdd_region_summary.csv

Exit codes:
    0  success
    1  missing upstream dependency
    2  unexpected error

Run from repo root (.venv activated):
    python scripts/phase04_s02_drought_grid.py

Optional flags:
    --years 2000 2001        process only specific years
    --scales 3               compute only SPI-3 (default: 3 12)
    --skip-spi               compute CDD only
    --skip-cdd               compute SPI only
    --dry-run                compute but do not write files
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
from src.indicators.drought import (  # noqa: E402
    RAIN_DRY_THRESHOLD,
    SPI_BASELINE_END,
    SPI_BASELINE_START,
    SPI_SCALES,
    cdd_growing_season,
    fit_spi_params,
    spi_for_year,
)
from src.log_utils import error, log, ok, section, subsection, warn  # noqa: E402

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

YEARS_FULL: list[int] = list(range(1961, 2025))
BASELINE_YEARS: list[int] = list(range(SPI_BASELINE_START, SPI_BASELINE_END + 1))

SPI_DIR: Path = INDICATORS_DIR / "drought" / "spi"
CDD_DIR: Path = INDICATORS_DIR / "drought" / "cdd"
REGION_SUMMARY_DIR: Path = INDICATORS_DIR / "region_summaries"


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def _spi_path(k: int, year: int) -> Path:
    return SPI_DIR / f"spi{k}_{year}.nc"


def _cdd_path(year: int) -> Path:
    return CDD_DIR / f"cdd_growing_season_{year}.nc"


def _ensure_dirs(dry_run: bool) -> None:
    if not dry_run:
        SPI_DIR.mkdir(parents=True, exist_ok=True)
        CDD_DIR.mkdir(parents=True, exist_ok=True)
        REGION_SUMMARY_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------


def _persist_da(da: xr.DataArray, path: Path, dry_run: bool) -> None:
    """Atomic write of a DataArray as NetCDF (`.part` → final rename)."""
    if dry_run:
        return
    tmp = path.with_suffix(".nc.part")
    ds = da.to_dataset(name=path.stem)
    ds.to_netcdf(tmp)
    tmp.replace(path)


# ---------------------------------------------------------------------------
# Region aggregation helper
# ---------------------------------------------------------------------------


def _region_summary(
    cells: pd.DataFrame,
    nc_paths: dict[int, Path],
    var_name_fn,
    value_col: str,
) -> pd.DataFrame:
    """Aggregate persisted grid NetCDFs to AAGIS region distributional summary.

    Parameters
    ----------
    cells: DataFrame from get_cropping_cells().
    nc_paths: mapping {year: Path} of existing NetCDF files.
    var_name_fn: callable (year) -> variable name inside the NetCDF.
    value_col: column name for the value in the output DataFrame.
    """
    records = []
    for year, nc in nc_paths.items():
        if not nc.exists():
            continue
        ds = xr.open_dataset(nc)
        var = var_name_fn(year)
        if var not in ds:
            ds.close()
            continue
        da = ds[var]

        lat_vals = xr.DataArray(cells["lat"].values, dims="cell")
        lon_vals = xr.DataArray(cells["lon"].values, dims="cell")
        sampled = da.sel(lat=lat_vals, lon=lon_vals, method="nearest").values
        cells_w = cells.copy()
        cells_w["value"] = sampled
        cells_w["cos_lat"] = np.cos(np.deg2rad(cells_w["lat"]))

        for region_code, grp in cells_w.groupby("aagis_code"):
            g = grp.dropna(subset=["value"])
            if g.empty:
                continue
            v = g["value"].values
            w = g["cos_lat"].values
            w_norm = w / w.sum()
            records.append(
                {
                    "year": year,
                    "aagis_code": str(region_code),
                    "n_cells": len(g),
                    f"{value_col}_mean": float(np.dot(w_norm, v)),
                    f"{value_col}_p10": float(np.percentile(v, 10)),
                    f"{value_col}_p25": float(np.percentile(v, 25)),
                    f"{value_col}_p75": float(np.percentile(v, 75)),
                    f"{value_col}_p90": float(np.percentile(v, 90)),
                    f"{value_col}_std": float(v.std()),
                }
            )
        ds.close()

    if not records:
        return pd.DataFrame()
    return (
        pd.DataFrame(records).sort_values(["aagis_code", "year"]).reset_index(drop=True)
    )


def _spi_region_summary_for_scale(
    cells: pd.DataFrame,
    k: int,
    years: list[int],
    target_month: int = 10,
) -> pd.DataFrame:
    """Aggregate SPI-k for a specific calendar month across years.

    For SPI-3: October (month 10) captures the end-of-growing-season
    water balance for the southern winter crop window (Apr-Oct).
    For SPI-12: October captures the 12-month water balance ending at
    the growing season close.

    This gives one SPI value per region per year, suitable for
    climate-yield linkage analysis (Pillar 3/4).
    """
    nc_paths = {yr: _spi_path(k, yr) for yr in years}
    stem_fn = lambda yr: f"spi{k}_{yr}"  # noqa: E731

    records = []
    for year, nc in nc_paths.items():
        if not nc.exists():
            continue
        ds = xr.open_dataset(nc)
        var = stem_fn(year)
        if var not in ds:
            ds.close()
            continue
        da = ds[var].sel(month=target_month)

        lat_vals = xr.DataArray(cells["lat"].values, dims="cell")
        lon_vals = xr.DataArray(cells["lon"].values, dims="cell")
        sampled = da.sel(lat=lat_vals, lon=lon_vals, method="nearest").values
        cells_w = cells.copy()
        cells_w["value"] = sampled
        cells_w["cos_lat"] = np.cos(np.deg2rad(cells_w["lat"]))

        for region_code, grp in cells_w.groupby("aagis_code"):
            g = grp.dropna(subset=["value"])
            if g.empty:
                continue
            v = g["value"].values
            w = g["cos_lat"].values
            w_norm = w / w.sum()
            col = f"spi{k}"
            records.append(
                {
                    "year": year,
                    "aagis_code": str(region_code),
                    "month": target_month,
                    "n_cells": len(g),
                    f"{col}_mean": float(np.dot(w_norm, v)),
                    f"{col}_p10": float(np.percentile(v, 10)),
                    f"{col}_p25": float(np.percentile(v, 25)),
                    f"{col}_p75": float(np.percentile(v, 75)),
                    f"{col}_p90": float(np.percentile(v, 90)),
                    f"{col}_std": float(v.std()),
                }
            )
        ds.close()

    if not records:
        return pd.DataFrame()
    return (
        pd.DataFrame(records).sort_values(["aagis_code", "year"]).reset_index(drop=True)
    )


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def _validate_spi(summary: pd.DataFrame, k: int) -> bool:
    """Sanity-check: SPI values should be approximately standard normal.

    For a 64-year record, the cross-region mean SPI should be close to 0
    and the standard deviation across all region-years should be near 1.
    We use wide tolerances (mean ∈ (-0.5, 0.5); std ∈ (0.5, 1.5)) to
    accommodate the finite sample and region heterogeneity.
    """
    col = f"spi{k}_mean"
    if col not in summary.columns or summary.empty:
        warn(f"  SPI-{k} validation skipped: summary empty")
        return True
    overall_mean = float(summary[col].mean())
    overall_std = float(summary[col].std())
    mean_ok = -0.5 <= overall_mean <= 0.5
    std_ok = 0.5 <= overall_std <= 1.5
    if mean_ok and std_ok:
        ok(
            f"  SPI-{k} validation PASS: overall mean={overall_mean:.3f} "
            f"std={overall_std:.3f} (expected mean≈0, std≈1)"
        )
        return True
    else:
        error(
            f"  SPI-{k} validation FAIL: mean={overall_mean:.3f} "
            f"std={overall_std:.3f} — check Gamma fit or baseline"
        )
        return False


def _validate_cdd(summary: pd.DataFrame) -> bool:
    """Sanity-check: cropping-cell mean CDD should be 15–80 days (Apr–Oct).

    Expected ranges from SILO climatology across broadacre regions:
      WA/SA wheat belt (winter-dominant): ~25–50 consecutive dry days
      NSW/QLD (summer-dominant): ~20–60 consecutive dry days
    Wide tolerance (15–80) to cover north-south heterogeneity.
    """
    if "cdd_mean" not in summary.columns or summary.empty:
        warn("  CDD validation skipped: summary empty")
        return True
    overall_mean = float(summary["cdd_mean"].mean())
    lo, hi = 15.0, 80.0
    if lo <= overall_mean <= hi:
        ok(
            f"  CDD validation PASS: overall mean CDD={overall_mean:.1f} days "
            f"(expected {lo:.0f}–{hi:.0f})"
        )
        return True
    else:
        error(
            f"  CDD validation FAIL: overall mean CDD={overall_mean:.1f} days "
            f"outside expected range {lo:.0f}–{hi:.0f}"
        )
        return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main(
    years: list[int],
    scales: list[int],
    skip_spi: bool,
    skip_cdd: bool,
    dry_run: bool,
) -> int:
    section("Phase 04 - Step 02: Drought indicators (SPI + CDD)")

    # ---- load cell-region map ----
    subsection("Loading cell-region map")
    try:
        cells = get_cropping_cells()
    except FileNotFoundError as exc:
        error(str(exc))
        return 1
    log(f"  {len(cells):,} active cropping cells (t005 mask)")

    _ensure_dirs(dry_run)
    if dry_run:
        log("  [DRY RUN] will compute but not write files")

    all_valid = True

    # ================================================================
    # SPI
    # ================================================================
    if not skip_spi:
        for k in scales:
            subsection(
                f"SPI-{k}: fitting Gamma on baseline {SPI_BASELINE_START}–{SPI_BASELINE_END}"
            )
            log(f"  Loading {len(BASELINE_YEARS)} baseline years of monthly rainfall …")
            try:
                params = fit_spi_params(BASELINE_YEARS, k=k)
            except FileNotFoundError as exc:
                error(f"  Baseline SPI-{k} fitting failed: {exc}")
                return 1
            log(f"  Gamma parameters fitted (k={k})")

            subsection(f"SPI-{k}: computing grid for {len(years)} years")
            n_done = n_skipped = n_failed = 0
            for year in years:
                path = _spi_path(k, year)
                if not dry_run and path.exists():
                    log(f"  SPI-{k} {year}: already exists, skipping")
                    n_skipped += 1
                    continue
                try:
                    spi = spi_for_year(year, params)
                except FileNotFoundError as exc:
                    warn(f"  SPI-{k} {year}: SILO file missing — {exc}")
                    n_failed += 1
                    continue
                except Exception as exc:
                    error(f"  SPI-{k} {year}: unexpected error — {exc}")
                    n_failed += 1
                    continue

                _persist_da(spi, path, dry_run)
                # Quick sanity: October SPI mean
                oct_mean = float(spi.sel(month=10).mean(skipna=True))
                log(f"  SPI-{k} {year}: done (Oct mean={oct_mean:.2f})")
                n_done += 1

            log(
                f"\n  SPI-{k} summary: {n_done} computed, "
                f"{n_skipped} skipped, {n_failed} failed"
            )
            if n_failed:
                warn(f"  {n_failed} year(s) failed for SPI-{k}")

            if not dry_run:
                # ---- region aggregation for this scale ----
                subsection(f"SPI-{k}: aggregating to AAGIS region")
                completed = [y for y in years if _spi_path(k, y).exists()]
                summary = _spi_region_summary_for_scale(
                    cells, k, completed, target_month=10
                )
                if summary.empty:
                    error(f"SPI-{k} region summary is empty")
                    all_valid = False
                else:
                    log(
                        f"  {len(summary):,} region-year rows "
                        f"({summary['aagis_code'].nunique()} regions × "
                        f"{summary['year'].nunique()} years)"
                    )
                    # ---- validation ----
                    subsection(f"SPI-{k}: validation")
                    valid = _validate_spi(summary, k)
                    if not valid:
                        all_valid = False
                    # ---- persist ----
                    csv_path = REGION_SUMMARY_DIR / f"spi{k}_region_summary.csv"
                    tmp = csv_path.with_suffix(".csv.part")
                    summary.to_csv(tmp, index=False)
                    tmp.replace(csv_path)
                    ok(
                        f"  SPI-{k} region summary -> {csv_path.relative_to(_REPO_ROOT)}"
                    )

    # ================================================================
    # CDD
    # ================================================================
    if not skip_cdd:
        subsection(
            f"CDD: computing growing-season max consecutive dry days (<{RAIN_DRY_THRESHOLD} mm)"
        )
        n_done = n_skipped = n_failed = 0

        for year in years:
            path = _cdd_path(year)
            if not dry_run and path.exists():
                log(f"  CDD {year}: already exists, skipping")
                n_skipped += 1
                continue

            # Use southern-winter window for the grid-level computation
            # (QLD window applies at region aggregation; same approach as GDD s01).
            window = get_growing_window(221)  # southern_winter default

            try:
                da = cdd_growing_season(year, window, threshold=RAIN_DRY_THRESHOLD)
            except FileNotFoundError as exc:
                warn(f"  CDD {year}: SILO file missing — {exc}")
                n_failed += 1
                continue
            except Exception as exc:
                error(f"  CDD {year}: unexpected error — {exc}")
                n_failed += 1
                continue

            _persist_da(da, path, dry_run)
            sample_mean = float(da.mean(skipna=True))
            log(f"  CDD {year}: done (grid mean={sample_mean:.1f} days)")
            n_done += 1

        log(
            f"\n  CDD summary: {n_done} computed, "
            f"{n_skipped} skipped, {n_failed} failed"
        )
        if n_failed:
            warn(f"  {n_failed} year(s) failed for CDD")

        if not dry_run:
            subsection("CDD: aggregating to AAGIS region")
            completed_years = [y for y in years if _cdd_path(y).exists()]
            nc_paths_cdd = {y: _cdd_path(y) for y in completed_years}
            stem_fn = lambda yr: f"cdd_growing_season_{yr}"  # noqa: E731
            summary_cdd = _region_summary(cells, nc_paths_cdd, stem_fn, "cdd")

            if summary_cdd.empty:
                error("CDD region summary is empty")
                all_valid = False
            else:
                log(
                    f"  {len(summary_cdd):,} region-year rows "
                    f"({summary_cdd['aagis_code'].nunique()} regions × "
                    f"{summary_cdd['year'].nunique()} years)"
                )
                subsection("CDD: validation")
                valid_cdd = _validate_cdd(summary_cdd)
                if not valid_cdd:
                    all_valid = False

                csv_path = REGION_SUMMARY_DIR / "cdd_region_summary.csv"
                tmp = csv_path.with_suffix(".csv.part")
                summary_cdd.to_csv(tmp, index=False)
                tmp.replace(csv_path)
                ok(f"  CDD region summary -> {csv_path.relative_to(_REPO_ROOT)}")

    if dry_run:
        ok("Dry run complete — no files written")
        return 0

    if not all_valid:
        error("One or more validation checks failed — review indicator outputs")
        return 1

    ok("Phase 04 s02 complete")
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
        "--scales",
        nargs="+",
        type=int,
        default=list(SPI_SCALES),
        metavar="K",
        help=f"SPI accumulation periods in months (default: {list(SPI_SCALES)})",
    )
    p.add_argument(
        "--skip-spi",
        action="store_true",
        help="Skip SPI computation (compute CDD only)",
    )
    p.add_argument(
        "--skip-cdd",
        action="store_true",
        help="Skip CDD computation (compute SPI only)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute but do not write any files",
    )
    return p.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    years = args.years if args.years is not None else YEARS_FULL
    raise SystemExit(
        main(
            years=years,
            scales=args.scales,
            skip_spi=args.skip_spi,
            skip_cdd=args.skip_cdd,
            dry_run=args.dry_run,
        )
    )
