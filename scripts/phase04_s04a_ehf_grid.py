"""Phase 04 Step 04a — EHF grid computation (definition revised in Step 06).

Computes the Excess Heat Factor (Nairn & Fawcett 2015) per SILO cropping cell
for 1961–2024 and stores monthly heatwave-day counts and monthly maximum EHF,
then aggregates them to AAGIS regions.

Definition (src/indicators/heat.py): threshold = 95th percentile of daily
T_mean over 1971–2000, all days pooled; heatwave days = every day of a
three-day period with EHF > 0. EHF is a summer heatwave measure; it is not a
winter-crop heat-stress index (see scripts/phase04_s06_flowering_stress_grid.py).

Usage:
    python scripts/phase04_s04a_ehf_grid.py [--dry-run]

Outputs (data/processed/indicators/ehf/):
    threshold_t95_1971_2000.nc       EHF threshold per cell (lat, lon)
    monthly/{year}.ehf_monthly.nc    hw_days, ehf_max (month, lat, lon)
    ehf_region_monthly.parquet       year, month, aagis_code, hw_days_mean, ehf_max_mean
    ehf_region_timeseries.parquet    year, aagis_code, ehf_hwdays_mean (Apr–Oct total)

Outputs written by the pre-Step-06 definition (t90_baseline.nc, annual/) are
not read. If a cached threshold file exists with a different percentile or
baseline, the script stops rather than mix definitions.

Validation (exit code 1 on failure): threshold within 15–45 °C; monthly
heatwave days within [0, days in month]; heatwave days present in some
December–February.

Reference: Nairn, J.R. & Fawcett, R.G. (2015). The Excess Heat Factor: a metric
for heatwave intensity and its use in classifying heatwave severity.
Int. J. Environ. Res. Public Health 12(1), 227–253.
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
import xarray as xr  # noqa: E402

from src.indicators._base import (  # noqa: E402
    INDICATORS_DIR,
    cos_lat_weights,
    get_cropping_cells,
)
from src.indicators.heat import (  # noqa: E402
    EHF_BASELINE_END,
    EHF_BASELINE_START,
    EHF_THRESHOLD_PERCENTILE,
    compute_ehf_threshold,
    ehf_monthly_summary,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

EHF_YEARS: list[int] = list(range(1961, 2025))
BASELINE_YEARS: list[int] = list(range(EHF_BASELINE_START, EHF_BASELINE_END + 1))

EHF_DIR: Path = INDICATORS_DIR / "ehf"
MONTHLY_DIR: Path = EHF_DIR / "monthly"
_THRESHOLD_TAG = (
    f"t{EHF_THRESHOLD_PERCENTILE:g}_{EHF_BASELINE_START}_{EHF_BASELINE_END}"
)
THRESHOLD_PATH: Path = EHF_DIR / f"threshold_{_THRESHOLD_TAG}.nc"
REGION_MONTHLY_PATH: Path = EHF_DIR / "ehf_region_monthly.parquet"
REGION_SEASON_PATH: Path = EHF_DIR / "ehf_region_timeseries.parquet"
SEASON_MONTHS: tuple[int, ...] = tuple(range(4, 11))  # Apr–Oct


def _save_nc(obj, path: Path, dry_run: bool) -> None:
    if dry_run:
        log.info("[DRY-RUN] would write -> %s", path)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    obj.to_netcdf(tmp)
    tmp.replace(path)  # atomic write (PROJECT_WORKFLOW §8.4)
    log.info("Saved -> %s", path)


def _save_parquet(df: pd.DataFrame, path: Path, dry_run: bool) -> None:
    if dry_run:
        log.info("[DRY-RUN] would write -> %s (%d rows)", path, len(df))
        return
    tmp = path.with_suffix(".parquet.part")
    df.to_parquet(tmp, index=False)
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(df))


def _load_or_compute_threshold(dry_run: bool) -> xr.DataArray:
    if THRESHOLD_PATH.exists():
        thr = xr.open_dataarray(THRESHOLD_PATH).load()
        same = (
            float(thr.attrs.get("percentile", -1)) == EHF_THRESHOLD_PERCENTILE
            and int(thr.attrs.get("baseline_start", -1)) == EHF_BASELINE_START
            and int(thr.attrs.get("baseline_end", -1)) == EHF_BASELINE_END
        )
        if not same:
            log.error(
                "Cached threshold %s has a different definition; delete it.",
                THRESHOLD_PATH,
            )
            sys.exit(1)
        log.info("Loaded cached threshold %s", THRESHOLD_PATH)
        return thr
    log.info(
        "Computing EHF threshold: %g th percentile of daily T_mean, %d–%d …",
        EHF_THRESHOLD_PERCENTILE,
        EHF_BASELINE_START,
        EHF_BASELINE_END,
    )
    thr = compute_ehf_threshold(baseline_years=BASELINE_YEARS)
    _save_nc(thr, THRESHOLD_PATH, dry_run)
    return thr


class _RegionMapper:
    """Maps the cropping cells onto a grid once and averages by region."""

    def __init__(self, cells: pd.DataFrame, lat: np.ndarray, lon: np.ndarray):
        self.li = np.abs(lat[:, None] - cells["lat"].to_numpy()[None, :]).argmin(0)
        self.lo = np.abs(lon[:, None] - cells["lon"].to_numpy()[None, :]).argmin(0)
        self.codes = cells["aagis_code"].astype(str).to_numpy()
        self.lats = cells["lat"].to_numpy()
        self.groups = {
            c: np.flatnonzero(self.codes == c) for c in np.unique(self.codes)
        }

    def means(self, grid: np.ndarray) -> dict[str, float]:
        vals = np.asarray(grid)[self.li, self.lo]
        out = {}
        for code, idx in self.groups.items():
            v = vals[idx]
            ok = np.isfinite(v)
            if ok.any():
                out[code] = float(np.sum(cos_lat_weights(self.lats[idx][ok]) * v[ok]))
        return out


def main(dry_run: bool = False) -> None:
    log.info("Phase 04 Step 04a — EHF (Nairn & Fawcett 2015), dry_run=%s", dry_run)
    cells = get_cropping_cells()
    log.info(
        "Cropping cells: %d, regions: %d", len(cells), cells["aagis_code"].nunique()
    )

    thr = _load_or_compute_threshold(dry_run)
    tv = thr.values[np.isfinite(thr.values)]
    log.info("Threshold range: %.1f – %.1f °C (cells: %d)", tv.min(), tv.max(), tv.size)
    if not (15.0 < tv.min() and tv.max() < 45.0):
        log.error("VALIDATION FAILED: threshold outside 15–45 °C")
        sys.exit(1)

    mapper = _RegionMapper(cells, thr.lat.values, thr.lon.values)
    monthly_rows: list[dict] = []
    season_rows: list[dict] = []
    summer_positive = False
    days_in_month = np.array([31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])

    for year in EHF_YEARS:
        path = MONTHLY_DIR / f"{year}.ehf_monthly.nc"
        if path.exists() and not dry_run:
            ds = xr.open_dataset(path).load()
        else:
            try:
                log.info("EHF %d …", year)
                ds = ehf_monthly_summary(year, thr)
            except FileNotFoundError as exc:
                log.warning("EHF %d: skipped — %s", year, exc)
                continue
            _save_nc(ds, path, dry_run)

        hw = ds["hw_days"].values
        finite = hw[np.isfinite(hw)]
        if finite.size and (finite.min() < 0):
            log.error("VALIDATION FAILED: negative heatwave days in %d", year)
            sys.exit(1)
        over = np.nanmax(hw, axis=(1, 2)) > days_in_month
        if np.any(over):
            log.error(
                "VALIDATION FAILED: heatwave days exceed month length in %d", year
            )
            sys.exit(1)
        if np.nansum(hw[[0, 1, 11]]) > 0:
            summer_positive = True

        for m in range(12):
            hw_mean = mapper.means(hw[m])
            mx_mean = mapper.means(ds["ehf_max"].values[m])
            for code, v in hw_mean.items():
                monthly_rows.append(
                    {
                        "year": year,
                        "month": m + 1,
                        "aagis_code": code,
                        "hw_days_mean": v,
                        "ehf_max_mean": mx_mean.get(code, np.nan),
                    }
                )
        season_total = np.nansum(hw[[m - 1 for m in SEASON_MONTHS]], axis=0)
        season_total[np.all(np.isnan(hw[[m - 1 for m in SEASON_MONTHS]]), axis=0)] = (
            np.nan
        )
        for code, v in mapper.means(season_total).items():
            season_rows.append({"year": year, "aagis_code": code, "ehf_hwdays_mean": v})

    if not summer_positive:
        log.error("VALIDATION FAILED: no heatwave days in any December–February")
        sys.exit(1)
    log.info("Validation PASSED: heatwave days present in summer months")

    monthly = pd.DataFrame(monthly_rows).sort_values(["year", "month", "aagis_code"])
    season = pd.DataFrame(season_rows).sort_values(["year", "aagis_code"])
    _save_parquet(monthly, REGION_MONTHLY_PATH, dry_run)
    _save_parquet(season, REGION_SEASON_PATH, dry_run)
    log.info("Phase 04 Step 04a — EHF computation complete.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Phase 04 Step 04a: EHF grid computation"
    )
    parser.add_argument("--dry-run", action="store_true")
    main(dry_run=parser.parse_args().dry_run)
