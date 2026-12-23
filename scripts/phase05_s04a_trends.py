"""Phase 05 Step 04a — non-stationary GEV: how the extremes have changed.

Fits the models of src/models/evt_trend.py to CDD, TXx, TNn and maximum EHF in
every region, with 1,000 season-bootstrap samples, and summarises the change
between the climates fitted at the first and last block. Regions are processed
in parallel; the results do not depend on the number of processes.

Usage:
    python scripts/phase05_s04a_trends.py [--n-boot 1000] [--workers N]
    (after phase05_s02_block_series.py and phase05_s02_screening.py)

Outputs:
    outputs/tables/phase05_s04a_region_trends.csv       per region and model
    outputs/tables/phase05_s04a_broadacre_summary.csv   medians over 20 regions
    data/processed/evt/trend/{variable}_residuals.npz   for the QQ plots

Validation (exit code 1 on failure): every point fit converged; intervals
finite and ordered wherever they are reported.
"""

from __future__ import annotations

import os

# One thread per process: the processes are the parallelism.
for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "1")

import argparse
import logging
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.indicators._base import get_cropping_cells  # noqa: E402
from src.models import evt_trend as tr  # noqa: E402
from src.models.block_maxima import (  # noqa: E402
    BLOCK_DIR,
    BLOCK_VARIABLES,
    broadacre_codes,
    load_block_series,
)
from src.models.evt_screening import MAX_INADEQUATE  # noqa: E402
from src.models.evt_stationary import RegionIndex  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.processing.yield_stats import REGION_MAPPING_CSV  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

VARIABLES = [n for n, v in BLOCK_VARIABLES.items() if v.role == "core"]
OUT_DIR: Path = BLOCK_DIR.parent / "trend"
CHANGES = ("level20_change", "prob_last")  # quantities with a "no change" value
NO_CHANGE = {"level20_change": 0.0, "prob_last": 1 / tr.PERIOD}


def _write_csv(df: pd.DataFrame, name: str) -> None:
    path = TABLES_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.4f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(df))


def _with_periods(df: pd.DataFrame) -> pd.DataFrame:
    """Add the new return period as rows: the inverse of `prob_last`."""
    p = df[df["quantity"] == "prob_last"].copy()
    with np.errstate(divide="ignore"):
        p["estimate"], p["low"], p["high"] = (
            1 / p["estimate"],
            1 / p["high"],
            1 / p["low"],
        )
    return pd.concat([df, p.assign(quantity="new_period")], ignore_index=True)


def main(n_boot: int, workers: int) -> None:
    log.info("Phase 05 Step 04a — %d samples, %d processes", n_boot, workers)
    cells = get_cropping_cells()
    lat, lon = cells["lat"].to_numpy(), cells["lon"].to_numpy()
    codes = broadacre_codes()
    per_cell = pd.read_parquet(BLOCK_DIR.parent / "screening_cells.parquet")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    region_rows, summary_rows, errors = [], [], []
    with ProcessPoolExecutor(workers) as pool:
        for name in VARIABLES:
            var = BLOCK_VARIABLES[name]
            da = load_block_series(name)
            x = da.values
            t = tr.season_time(da["block"].values)
            seasons = tr.resampled_seasons(t.size, n_boot)
            eligible = per_cell.loc[per_cell["variable"] == name, "eligible"]
            index = RegionIndex(cells, eligible.to_numpy())
            jobs = [
                pool.submit(
                    tr.region_trend, x[:, m], lat[m], lon[m], w, t, seasons, var
                )
                for m, w in zip(index.members, index.weights)
            ]
            res = [j.result() for j in jobs]
            np.savez_compressed(
                OUT_DIR / f"{name}_residuals.npz",
                **{c: r.residuals.astype("f4") for c, r in zip(index.regions, res)},
            )

            names = tr.quantity_names(var)
            for code, r in zip(index.regions, res):
                if not np.isfinite(r.estimate).all():
                    errors.append(f"{name} {code}: a point fit did not converge")
                low, high = tr.interval(r.draws)
                for f, (product, model) in enumerate(tr.FITS):
                    given = r.failed[f] <= tr.MAX_FAILED
                    for q, quantity in enumerate(names):
                        lo, hi = (low[f, q], high[f, q]) if given else (np.nan,) * 2
                        if given and not lo <= hi:
                            errors.append(f"{name} {code} {quantity}: bad interval")
                        region_rows.append(
                            {
                                "variable": name,
                                "aagis_code": code,
                                "product": product,
                                "model": model,
                                "quantity": quantity,
                                "estimate": r.estimate[f, q],
                                "low": lo,
                                "high": hi,
                                "failed_samples": r.failed[f],
                            }
                        )

            use = [i for i, c in enumerate(index.regions) if c in codes]
            for f, (product, model) in enumerate(tr.FITS):
                keep = [i for i in use if res[i].failed[f] <= tr.MAX_FAILED]
                est = np.array([res[i].estimate[f] for i in keep])
                draws = np.stack([res[i].draws[:, f] for i in keep], axis=1)
                lo, hi = tr.interval(np.nanmedian(draws, axis=1))
                own = np.array([tr.interval(res[i].draws[:, f]) for i in keep])
                for q, quantity in enumerate(names):
                    row = {
                        "variable": name,
                        "product": product,
                        "model": model,
                        "quantity": quantity,
                        "regions": len(keep),
                        "estimate": np.median(est[:, q]),
                        "low": lo[q],
                        "high": hi[q],
                    }
                    null = NO_CHANGE.get(quantity, 0.0)
                    if quantity in CHANGES or quantity.startswith("pchange"):
                        row["regions_up"] = int((est[:, q] > null).sum())
                        row["interval_above"] = int((own[:, 0, q] > null).sum())
                        row["interval_below"] = int((own[:, 1, q] < null).sum())
                    summary_rows.append(row)
            worst = max(float(r.failed.max()) for r in res)
            log.info(
                "%s: %d regions, worst failure rate %.1f%%", name, len(res), 100 * worst
            )

    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")

    names = pd.read_csv(REGION_MAPPING_CSV, dtype={"aagis_code": str})
    screen = pd.read_csv(
        TABLES_DIR / "phase05_s02_screening_regions.csv", dtype={"aagis_code": str}
    )
    flags = screen[["variable", "aagis_code", "broadacre", "small_region"]].assign(
        weak_fit=screen["inadequate_share"] > MAX_INADEQUATE,
        shared_shape_rejected=screen["one_shape_tenable"].astype(str).eq("False"),
    )
    regions = _with_periods(pd.DataFrame(region_rows))
    regions = regions.merge(names[["aagis_code", "region_name"]], on="aagis_code")
    regions = regions.merge(flags, on=["variable", "aagis_code"], validate="m:1")
    order = ["variable", "aagis_code", "region_name", "broadacre"]
    regions = regions[order + [c for c in regions.columns if c not in order]]
    summary = _with_periods(pd.DataFrame(summary_rows))
    counts = ["regions_up", "interval_above", "interval_below"]
    summary[counts] = summary[counts].astype("Int64")
    summary.loc[summary["quantity"] == "new_period", counts] = pd.NA
    _write_csv(regions, "phase05_s04a_region_trends.csv")
    _write_csv(summary, "phase05_s04a_broadacre_summary.csv")

    show = summary[summary["quantity"].isin(["level20_change", "new_period"])]
    print("\nMedian over the broadacre regions, last against first climate:")
    print(show.round(2).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 05 Step 04a: trends")
    parser.add_argument("--n-boot", type=int, default=1000)
    parser.add_argument(
        "--workers", type=int, default=max(1, min(8, (os.cpu_count() or 2) // 2))
    )
    args = parser.parse_args()
    main(args.n_boot, args.workers)
