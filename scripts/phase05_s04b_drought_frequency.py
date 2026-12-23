"""Phase 05 Step 04b — has the share of seasons in drought changed?

Compares the share of cell-seasons at or below the baseline 1-in-20 level up to
1990 and from 1991, for October SPI-12 (main), SPI-3 (second) and SPEI-12
(sensitivity), with the share an unchanged climate would give.

Usage:
    python scripts/phase05_s04b_drought_frequency.py [--n-draws 1000]
    (after phase05_s04b_accumulations.py)

Outputs (outputs/tables/):
    phase05_s04b_region_drought.csv      per index and region
    phase05_s04b_broadacre_drought.csv   medians over the 20 broadacre regions
    phase05_s04b_season_shares.csv       broadacre area in drought, each season

Without change, the expected share is the mean over random orders of the seasons,
with the level estimated again each time (`expected_*`). The share simulated from
the fitted distribution is given beside it (`simulated_*`); the two differ where
the distribution does not describe the dry tail of the data.

Columns: `low`/`high` are the 95% interval from seasons resampled within each
period; `order_low`/`order_high` are the 95% range of the same quantity when the
seasons are put in random order and the level is estimated again.
Quantities: `early` and `late` (shares), `late_excess` (late minus the share
expected without change), `late_ratio` (late over expected).

Validation (exit code 1 on failure): every cell has a fit, also in the random
orders; shares within 0-1; intervals ordered.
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
    cos_lat_weights,
    get_cropping_cells,
    open_indicator_dataset,
)
from src.models import drought_frequency as dq  # noqa: E402
from src.models.block_maxima import broadacre_codes  # noqa: E402
from src.models.evt_stationary import RegionIndex  # noqa: E402
from src.models.evt_trend import interval  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.processing.yield_stats import REGION_MAPPING_CSV  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

QUANTITIES = ("early", "late", "late_excess", "late_ratio")


def _write_csv(df: pd.DataFrame, name: str) -> None:
    path = TABLES_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.4f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(df))


def _quantities(shares: np.ndarray, expected: np.ndarray) -> np.ndarray:
    """(..., period, region) -> (..., quantity, region)."""
    early, late = shares[..., 0, :], shares[..., 1, :]
    excess, ratio = late - expected[1], late / expected[1]
    return np.stack([early, late, excess, ratio], axis=-2)


def main(n_draws: int) -> None:
    cells = get_cropping_cells()
    index = RegionIndex(cells, np.ones(len(cells), bool))
    codes = broadacre_codes()
    use = np.array([c in codes for c in index.regions])
    broad_cells = cells["aagis_code"].astype(str).isin(codes).to_numpy()
    broad_weights = cos_lat_weights(cells["lat"].to_numpy(dtype=float)[broad_cells])

    region_rows, summary_rows, season_rows, errors = [], [], [], []
    with open_indicator_dataset(dq.ACCUMULATION_FILE) as ds:
        totals = ds.load()
    for name, spec in dq.DROUGHT_INDICES.items():
        da = totals[name].sel(season=slice(spec.first, None))
        season, x = da["season"].values, da.values
        base = (season >= spec.baseline[0]) & (season <= spec.baseline[1])
        late = season > dq.LAST_EARLY

        events = dq.drought_events(x, base, spec.family)
        if np.isnan(events).any():
            errors.append(f"{name}: cells without a fit")
        by_season = index.mean(events)  # (season, region)
        fit = dq.gamma_fit if spec.family == "gamma" else dq.logistic_fit
        shape = fit(x[base])[0]
        grid = dq.SHAPE_GRID[spec.family]
        simulated = index.mean(dq.expected_shares(shape, base, late, spec.family))
        order, failed = dq.reordered_shares(x, base, late, spec.family, index, n_draws)
        expected = order.mean(axis=0)

        est = _quantities(dq.period_shares(by_season, late), expected)
        boot = _quantities(dq.bootstrap_shares(by_season, late, n_draws), expected)
        order = _quantities(order, expected)
        log.info(
            "%s: %d + %d seasons; shapes %.2f to %.2f (%.2f%% outside the grid); "
            "expected late share %.4f (simulated %.4f); "
            "failed cell fits %.2f%%",
            name,
            (~late).sum(),
            late.sum(),
            shape.min(),
            shape.max(),
            100 * ((shape < grid[0]) | (shape > grid[-1])).mean(),
            np.median(expected[1, use]),
            np.median(simulated[1, use]),
            100 * failed,
        )
        if failed:
            errors.append(f"{name}: random orders with failed fits")
        if not ((est[:2] >= 0) & (est[:2] <= 1)).all():
            errors.append(f"{name}: shares outside 0-1")

        (lo, hi), (o_lo, o_hi) = interval(boot), interval(order)
        if not (lo <= hi).all():
            errors.append(f"{name}: intervals not ordered")
        for r, code in enumerate(index.regions):
            for q, quantity in enumerate(QUANTITIES):
                region_rows.append(
                    {
                        "index": name,
                        "aagis_code": code,
                        "broadacre": bool(use[r]),
                        "quantity": quantity,
                        "estimate": est[q, r],
                        "low": lo[q, r],
                        "high": hi[q, r],
                        "order_low": o_lo[q, r],
                        "order_high": o_hi[q, r],
                        "expected_early": expected[0, r],
                        "expected_late": expected[1, r],
                        "simulated_early": simulated[0, r],
                        "simulated_late": simulated[1, r],
                    }
                )

        def median(a):
            return np.median(a[..., use], axis=-1)

        (lo_m, hi_m), (o_lo_m, o_hi_m) = interval(median(boot)), interval(median(order))
        for q, quantity in enumerate(QUANTITIES):
            row = {
                "index": name,
                "role": spec.role,
                "quantity": quantity,
                "estimate": median(est)[q],
                "low": lo_m[q],
                "high": hi_m[q],
                "order_low": o_lo_m[q],
                "order_high": o_hi_m[q],
                "expected_early": median(expected)[0],
                "expected_late": median(expected)[1],
                "simulated_early": median(simulated)[0],
                "simulated_late": median(simulated)[1],
            }
            if quantity == "late_excess":
                row["regions_up"] = int((est[q, use] > 0).sum())
                row["above_order_range"] = int((est[q] > o_hi[q])[use].sum())
                row["below_order_range"] = int((est[q] < o_lo[q])[use].sum())
            summary_rows.append(row)
        for s, share in zip(season, events[:, broad_cells] @ broad_weights):
            season_rows.append({"index": name, "season": s, "area_in_drought": share})

    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")

    names = pd.read_csv(REGION_MAPPING_CSV, dtype={"aagis_code": str})
    regions = pd.DataFrame(region_rows).merge(
        names[["aagis_code", "region_name"]], on="aagis_code", validate="m:1"
    )
    summary = pd.DataFrame(summary_rows)
    counts = ["regions_up", "above_order_range", "below_order_range"]
    summary[counts] = summary[counts].astype("Int64")
    _write_csv(regions, "phase05_s04b_region_drought.csv")
    _write_csv(summary, "phase05_s04b_broadacre_drought.csv")
    _write_csv(pd.DataFrame(season_rows), "phase05_s04b_season_shares.csv")

    print("\nMedian over the broadacre regions:")
    print(summary.drop(columns="role").round(3).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 05 Step 04b: drought frequency")
    parser.add_argument("--n-draws", type=int, default=dq.N_DRAWS)
    main(parser.parse_args().n_draws)
