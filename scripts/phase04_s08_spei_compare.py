"""Phase 04 Step 08 — the corrected SPEI grids against the former ones.

Usage:
    python scripts/phase04_s08_spei_compare.py --former DIR

DIR is the folder the former grids were moved to (it holds params/ and annual/).

Two things changed: the distribution (cells without a value now have one) and the
estimator (unbiased moments instead of plotting positions). They are separated.

Rules fixed before the comparison is run:
  1. The new code with the former estimator reproduces the former grid: every
     value it had, within 1e-4 index units where the index is within ±3 and
     within 1e-2 beyond. Near the end of a fitted distribution the index is so
     steep that the single precision of the climate files is magnified (seen on
     synthetic data). This checks the rewrite.
  2. The change of estimator is then reported as a difference and not judged.
  3. Totals beyond the end of the fitted distribution carry the bound of SPI
     (±4.753). As a sensitivity, regional means are also computed with every cell
     held within ±3; the difference is reported and changes nothing.

Outputs (outputs/tables/):
    phase04_s08_spei_compare.csv     one row per scale, calendar month and region
                                     (20 broadacre regions)
    phase04_s08_spei_estimator.csv   spread and drought share over the baseline
                                     and since 1991, by estimator, all cells filled

Exit code 1 if rule 1 fails.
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
    cos_lat_weights,
    finite_cell_index,
    get_cropping_cells,
    open_indicator_dataarray,
)
from src.indicators.coverage import complete_months  # noqa: E402
from src.indicators.drought import (  # noqa: E402
    EVAP_BASELINE_END,
    EVAP_BASELINE_START,
    INDEX_BOUND,
    SPEI_SCALES,
    fit_spei_params,
    monthly_balance,
    spei_for_year,
)
from src.models.block_maxima import broadacre_codes  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

TOLERANCE, TOLERANCE_TAIL = 1e-4, 1e-2
CAP = 3.0
DROUGHT = -1.645
YEARS = np.arange(EVAP_BASELINE_START, 2025)


def _read(folder: Path, k: int, cells: pd.DataFrame):
    """(year, month, cell) index values."""
    out, agg = None, None
    for i, year in enumerate(YEARS):
        with open_indicator_dataarray(folder / "annual" / f"{year}.spei{k}.nc") as da:
            if agg is None:
                agg = RegionAggregator.for_grid(cells, da)
                out = np.empty((YEARS.size, 12, len(cells)))
            out[i] = agg.sample(da.values)
    return out


def _former_estimator(k: int, balance, flat_idx, cells: pd.DataFrame):
    """(year, month, cell) index from the new code with the former estimator."""
    base = list(range(EVAP_BASELINE_START, EVAP_BASELINE_END + 1))
    params = fit_spei_params(base, k, balance, flat_idx, "plotting-position")
    agg = RegionAggregator(cells, params["lat"].values, params["lon"].values)
    return np.stack(
        [
            agg.sample(spei_for_year(int(y), params, balance, flat_idx).values)
            for y in YEARS
        ]
    ).astype(float)


def _spread(k: int, values: dict[str, np.ndarray], cells: pd.DataFrame):
    """Spread and drought share of the broadacre cells, per estimator and month."""
    broad = cells["aagis_code"].isin(broadacre_codes()).to_numpy()
    possible = np.array([complete_months(y, k, YEARS[0]) for y in YEARS])
    rows = []
    for name, x in values.items():
        for m in range(12):
            base = x[possible[:, m] & (YEARS <= EVAP_BASELINE_END), m][:, broad]
            late = x[YEARS >= 1991, m][:, broad]
            rows.append(
                {
                    "scale": k,
                    "month": m + 1,
                    "estimator": name,
                    "baseline_mean": base.mean(),
                    "baseline_std": base.std(),
                    "baseline_drought_share": (base <= DROUGHT).mean(),
                    "drought_share_from_1991": (late <= DROUGHT).mean(),
                    "share_at_bound": (
                        np.abs(x[possible[:, m], m][:, broad]) > INDEX_BOUND - 1e-3
                    ).mean(),
                }
            )
    return pd.DataFrame(rows)


def _mean(x: np.ndarray, lats: np.ndarray) -> np.ndarray:
    """cos(latitude)-weighted mean over the cells with a value, per season."""
    w = np.where(np.isfinite(x), cos_lat_weights(lats), 0.0)
    with np.errstate(invalid="ignore"):
        return (np.nan_to_num(x) * w).sum(axis=1) / w.sum(axis=1)


def compare(k: int, former: np.ndarray, new: np.ndarray, cells: pd.DataFrame):
    codes = cells["aagis_code"].to_numpy()
    lats = cells["lat"].to_numpy(dtype=float)
    possible = np.array([complete_months(y, k, YEARS[0]) for y in YEARS])
    rows = []
    for m in range(12):
        use = possible[:, m]
        for code in sorted(broadacre_codes()):
            c = codes == code
            a, b = former[use, m][:, c], new[use, m][:, c]
            old = np.isfinite(a)
            filled = b[~old]
            ma, mb = _mean(a, lats[c]), _mean(b, lats[c])
            both = np.isfinite(ma)
            cap = _mean(np.clip(b, -CAP, CAP), lats[c])
            r = np.corrcoef(ma[both], mb[both])[0, 1] if both.sum() > 2 else np.nan
            rows.append(
                {
                    "scale": k,
                    "month": m + 1,
                    "aagis_code": code,
                    "values_compared": int(old.sum()),
                    "median_change": (
                        np.median(np.abs(a - b)[old]) if old.any() else np.nan
                    ),
                    "largest_change": np.abs(a - b)[old].max() if old.any() else np.nan,
                    "values_filled": filled.size,
                    "filled_in_drought": int((filled <= DROUGHT).sum()),
                    "filled_at_bound": int((np.abs(filled) > INDEX_BOUND - 1e-3).sum()),
                    "mean_series_r": r,
                    "mean_series_largest_change": (
                        np.abs(ma - mb)[both].max() if both.any() else np.nan
                    ),
                    "cap3_largest_change": np.abs(cap - mb).max(),
                }
            )
    return pd.DataFrame(rows)


def _save(table: pd.DataFrame, name: str) -> None:
    path = TABLES_DIR / name
    tmp = path.with_suffix(".csv.part")
    table.to_csv(tmp, index=False, float_format="%.6g", lineterminator="\n")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(table))


def main(former_dir: Path) -> None:
    cells = get_cropping_cells()
    flat_idx = finite_cell_index(EVAP, EVAP_BASELINE_START)
    balance = {int(y): monthly_balance(int(y), flat_idx) for y in YEARS}
    log.info("Water balance read")
    tables, spreads, failed = [], [], False
    for k in SPEI_SCALES:
        former = _read(former_dir, k, cells)
        same = _former_estimator(k, balance, flat_idx, cells)
        old = np.isfinite(former)
        diff = np.abs(same - former)[old]
        inner = np.abs(former[old]) <= CAP
        lost = int(np.isnan(diff).sum())
        over = int((diff > np.where(inner, TOLERANCE, TOLERANCE_TAIL)).sum())
        log.info(
            "SPEI-%d, former estimator: %d values compared; largest difference %.1e "
            "within 3 and %.1e beyond; outside tolerance: %d; lost: %d; filled: %d",
            k,
            diff.size,
            np.nanmax(diff[inner]),
            np.nanmax(diff[~inner]),
            over,
            lost,
            int((~old & np.isfinite(same)).sum()),
        )
        failed |= bool(over or lost)
        new = _read(INDICATORS_DIR / "spei", k, cells)
        tables.append(compare(k, former, new, cells))
        spreads.append(_spread(k, {"plotting-position": same, "unbiased": new}, cells))
    table, spread = pd.concat(tables), pd.concat(spreads)
    _save(table, "phase04_s08_spei_compare.csv")
    _save(spread, "phase04_s08_spei_estimator.csv")

    for (k, name), t in spread.groupby(["scale", "estimator"]):
        log.info(
            "SPEI-%-2d %-17s  baseline std %.3f to %.3f; baseline drought share "
            "%.1f%% to %.1f%%; from 1991 %.1f%% to %.1f%% (range over months)",
            k,
            name,
            t.baseline_std.min(),
            t.baseline_std.max(),
            100 * t.baseline_drought_share.min(),
            100 * t.baseline_drought_share.max(),
            100 * t.drought_share_from_1991.min(),
            100 * t.drought_share_from_1991.max(),
        )
    for (k, month), t in table.groupby(["scale", "month"]):
        log.info(
            "SPEI-%-2d month %-2d  regional series, former against new: median r %.3f, "
            "lowest %.3f; largest change %.2f; held within 3: largest change %.2f",
            k,
            month,
            t.mean_series_r.median(),
            t.mean_series_r.min(),
            t.mean_series_largest_change.max(),
            t.cap3_largest_change.max(),
        )
    if failed:
        log.error("VALIDATION FAILED: the new code does not reproduce the former grid")
        sys.exit(1)
    log.info("Validation PASSED")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 04 Step 08: SPEI comparison")
    parser.add_argument("--former", type=Path, required=True)
    main(parser.parse_args().former)
