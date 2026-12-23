"""Phase 05 Step 03a — stationary GEV fits, region products and intervals.

For each of the four retained variables: cell-wise location and scale with one
shape per region (cell-wise shapes where Step 02 rejected a shared one), return
levels for 10, 20 and 50 seasons, a separate fit to each region-mean series, the
seasonal probability of passing the Phase 04 temperature limits, and the return
period of named seasons. 95% intervals from 1,000 year-block bootstrap samples
(src/models/evt_stationary.py).

Usage:
    python scripts/phase05_s03_stationary_fits.py [--n-boot 1000]
    (after phase05_s02_block_series.py and phase05_s02_screening.py)

Outputs:
    outputs/tables/phase05_s03_return_levels.csv
    outputs/tables/phase05_s03_shapes.csv
    outputs/tables/phase05_s03_threshold_probability.csv
    outputs/tables/phase05_s03_named_seasons.csv
    data/processed/evt/stationary/{variable}.nc            per cell
    data/processed/evt/stationary/region_curves.parquet    for the figures

Validation (exit code 1 on failure): return levels ordered by period; point
estimates finite; intervals finite and ordered.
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

from src.indicators._base import get_cropping_cells  # noqa: E402
from src.models import evt  # noqa: E402
from src.models import evt_stationary as es  # noqa: E402
from src.models.block_maxima import (  # noqa: E402
    BLOCK_DIR,
    BLOCK_VARIABLES,
    load_block_series,
)
from src.models.evt_screening import MAX_INADEQUATE, SMALL_REGION  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.processing.yield_stats import REGION_MAPPING_CSV  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

VARIABLES = [n for n, v in BLOCK_VARIABLES.items() if v.role == "core"]
SCREEN_REGIONS: Path = TABLES_DIR / "phase05_s02_screening_regions.csv"
SCREEN_CELLS: Path = BLOCK_DIR.parent / "screening_cells.parquet"
OUT_DIR: Path = BLOCK_DIR.parent / "stationary"

# Seasons named in PROJECT_LOG, Phase 05 Step 01. EHF blocks start in July:
# block 2018 is the summer of 2018-19.
NAMED = {
    "ehf_max_jul_jun": {2018: "summer 2018-19", 2019: "summer 2019-20"},
}
NAMED_DEFAULT = {y: str(y) for y in (2002, 2006, 2018, 2019)}


def _write_csv(df: pd.DataFrame, name: str) -> None:
    path = TABLES_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.4f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(df))


def _rows(result: es.StationaryResult, key: str, labels: list[dict], regions) -> list:
    """Long-form rows for one statistic; leading axes are described by `labels`."""
    est, lo, hi = (
        d[key].reshape(len(labels), len(regions))
        for d in (result.estimate, result.low, result.high)
    )
    return [
        {"aagis_code": r}
        | lab
        | {"estimate": est[i, j], "low": lo[i, j], "high": hi[i, j]}
        for i, lab in enumerate(labels)
        for j, r in enumerate(regions)
    ]


def _validate(name: str, var, result: es.StationaryResult) -> list[str]:
    errors = []
    for key in ("cell_level", "season_level"):
        z = var.sign * result.estimate[key]
        if not np.isfinite(z).all():
            errors.append(f"{name}: non-finite {key}")
        if (np.diff(z, axis=-2) < 0).any():
            errors.append(f"{name}: {key} not ordered by return period")
        lo, hi = result.low[key], result.high[key]
        if not (np.isfinite(lo) & np.isfinite(hi) & (lo <= hi)).all():
            errors.append(f"{name}: bad interval in {key}")
    return errors


def main(n_boot: int) -> None:
    log.info("Phase 05 Step 03a — stationary fits, %d bootstrap samples", n_boot)
    cells = get_cropping_cells()
    names = pd.read_csv(REGION_MAPPING_CSV, dtype={"aagis_code": str})
    screen = pd.read_csv(SCREEN_REGIONS, dtype={"aagis_code": str})
    per_cell = pd.read_parquet(SCREEN_CELLS)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    level_rows, shape_rows, prob_rows, event_rows, curves, errors = (
        [] for _ in "123456"
    )
    for name in VARIABLES:
        var = BLOCK_VARIABLES[name]
        da = load_block_series(name)
        x = da.values.astype(float)
        diag = per_cell[per_cell["variable"] == name]
        index = es.RegionIndex(cells, diag["eligible"].to_numpy())
        verdict = screen[screen["variable"] == name].set_index("aagis_code")
        tenable = verdict["one_shape_tenable"].astype(str).reindex(index.regions)
        own = tenable.eq("False").to_numpy()  # undetermined regions stay pooled
        named = NAMED.get(name, NAMED_DEFAULT)
        rows = [int(np.flatnonzero(da["block"].values == y)[0]) for y in named]
        res = es.stationary_analysis(x, index, own, var, rows, n_boot=n_boot)
        errors += _validate(name, var, res)
        reg = index.regions

        head = {"variable": name}
        cell_labels = [
            head | {"product": "typical cell", "statistic": s, "period": t}
            for s in es.CELL_STATS
            for t in es.PERIODS
        ]
        season_labels = [
            head | {"product": "region season", "statistic": "level", "period": t}
            for t in es.PERIODS
        ]
        level_rows += _rows(res, "cell_level", cell_labels, reg)
        level_rows += _rows(res, "season_level", season_labels, reg)
        curves += _rows(
            res, "season_curve", [head | {"period": t} for t in es.CURVE_PERIODS], reg
        )
        for key, product in (
            ("cell_prob", "typical cell"),
            ("season_prob", "region season"),
        ):
            if key in res.estimate:
                labels = [
                    head | {"product": product, "limit_degC": u}
                    for u in es.THRESHOLDS[name]
                ]
                prob_rows += _rows(res, key, labels, reg)

        # Named seasons: period of the region-season value and of typical cells.
        cell_t = evt.return_period(x[rows], res.fit.loc, res.fit.scale, res.fit.xi)
        for i, label in enumerate(named.values()):
            for j, r in enumerate(reg):
                p, p_lo, p_hi = (
                    d["event_prob"][i, j] for d in (res.estimate, res.low, res.high)
                )
                own_t = cell_t[i, index.members[j]]
                event_rows.append(
                    head
                    | {
                        "aagis_code": r,
                        "season": label,
                        "region_value": var.sign * res.season_series[rows[i], j],
                        "region_period": 1 / p if p > 0 else np.inf,
                        "period_low": 1 / p_hi if p_hi > 0 else np.inf,
                        "period_high": 1 / p_lo if p_lo > 0 else np.inf,
                        "cell_period_median": np.median(own_t),
                        "cells_beyond_20": (own_t >= 20).mean(),
                    }
                )

        # Shapes, and what the choice of shape does to the 20-season level.
        shared = es.fit_cells(x, index, np.zeros(len(reg), bool))
        single = es.fit_cells(x, index, np.ones(len(reg), bool))
        z20 = [
            index.mean(es.levels([20], f.loc, f.scale, f.xi, var))[0]
            for f in (shared, single)
        ]
        k20 = es.PERIODS.index(20)
        season_ppcc = evt.ppcc(res.season_series, res.estimate["xi_season"])
        crit = np.interp(
            res.estimate["xi_season"],
            evt.PPCC_XI_GRID,
            evt.ppcc_critical_values(x.shape[0]),
        )
        raw = evt.return_level(50, res.fit.loc, res.fit.scale, res.fit.xi)
        capped = raw > var.upper if var.upper is not None else np.zeros(raw.size, bool)
        for j, r in enumerate(reg):
            q = np.quantile(single.xi[index.members[j]], [0.1, 0.5, 0.9])
            shape_rows.append(
                head
                | {
                    "aagis_code": r,
                    "n_cells": index.n_cells[j],
                    "treatment": "cell-wise" if own[j] else "shared",
                    "xi_shared": res.estimate["xi_region"][j],
                    "xi_shared_low": res.low["xi_region"][j],
                    "xi_shared_high": res.high["xi_region"][j],
                    "xi_cell_p10": q[0],
                    "xi_cell_p50": q[1],
                    "xi_cell_p90": q[2],
                    "xi_season": res.estimate["xi_season"][j],
                    "xi_season_low": res.low["xi_season"][j],
                    "xi_season_high": res.high["xi_season"][j],
                    "level20_shared": z20[0][j],
                    "level20_cellwise": z20[1][j],
                    "level20_difference": z20[1][j] - z20[0][j],
                    "level20_interval_width": (
                        res.high["cell_level"][0, k20, j]
                        - res.low["cell_level"][0, k20, j]
                    ),
                    "season_ppcc": season_ppcc[j],
                    "season_fit_adequate": bool(season_ppcc[j] >= crit[j]),
                    "cells_capped_at_50": capped[index.members[j]].mean(),
                }
            )

        z = es.levels(es.PERIODS, res.fit.loc, res.fit.scale, res.fit.xi, var)
        ds = xr.Dataset(
            {
                "loc": ("cell", res.fit.loc),
                "scale": ("cell", res.fit.scale),
                "xi": ("cell", res.fit.xi),
                "ppcc": ("cell", evt.ppcc(x, res.fit.xi)),
                "level": (("period", "cell"), z),
                "level20_low": ("cell", res.cell_low),
                "level20_high": ("cell", res.cell_high),
            },
            coords={"period": list(es.PERIODS)}
            | {c: da.coords[c] for c in ("lat", "lon", "aagis_code")},
            attrs={
                "variable": name,
                "physical_units": var.units,
                "note": "loc, scale and xi are on the fitted scale (minima negated)",
                "n_boot": n_boot,
            },
        )
        tmp = OUT_DIR / f"{name}.nc.part"
        ds.to_netcdf(tmp)
        tmp.replace(OUT_DIR / f"{name}.nc")
        log.info(
            "%s: %d regions, %d with cell-wise shapes (%s)",
            name,
            len(reg),
            own.sum(),
            ", ".join(np.array(reg)[own]) or "none",
        )

    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")

    flags = screen[
        ["variable", "aagis_code", "broadacre", "small_region", "inadequate_share"]
    ].copy()
    flags["weak_fit"] = flags.pop("inadequate_share") > MAX_INADEQUATE
    names = names[["aagis_code", "region_name"]]

    def finish(rows: list) -> pd.DataFrame:
        df = pd.DataFrame(rows).merge(names, on="aagis_code", validate="many_to_one")
        df = df.merge(flags, on=["variable", "aagis_code"], validate="many_to_one")
        first = ["variable", "aagis_code", "region_name", "broadacre"]
        return df[first + [c for c in df.columns if c not in first]]

    shapes = finish(shape_rows)
    _write_csv(finish(level_rows), "phase05_s03_return_levels.csv")
    _write_csv(shapes, "phase05_s03_shapes.csv")
    _write_csv(finish(prob_rows), "phase05_s03_threshold_probability.csv")
    _write_csv(finish(event_rows), "phase05_s03_named_seasons.csv")
    tmp = OUT_DIR / "region_curves.parquet.part"
    pd.DataFrame(curves).to_parquet(tmp, index=False)
    tmp.replace(OUT_DIR / "region_curves.parquet")

    b = shapes[shapes["broadacre"]]
    print("\nBroadacre regions, medians:")
    print(
        b.groupby("variable", sort=False)[
            ["xi_shared", "xi_season", "level20_shared", "level20_interval_width"]
        ]
        .median()
        .round(3)
        .to_string()
    )
    print("\nRegions with cell-wise shapes: 20-season level, shared vs cell-wise")
    print(
        b.loc[
            b["treatment"] == "cell-wise",
            [
                "variable",
                "aagis_code",
                "level20_shared",
                "level20_cellwise",
                "level20_difference",
                "level20_interval_width",
            ],
        ]
        .round(3)
        .to_string(index=False)
    )
    bad = b.loc[~b["season_fit_adequate"], ["variable", "aagis_code", "season_ppcc"]]
    print(f"\nRegion-season fits below the PPCC critical value: {len(bad)} of {len(b)}")
    if len(bad):
        print(bad.round(4).to_string(index=False))
    print(
        f"\nSmall broadacre regions (< {SMALL_REGION} cells) are flagged in every table."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 05 Step 03a: stationary fits")
    parser.add_argument("--n-boot", type=int, default=es.N_BOOT)
    main(parser.parse_args().n_boot)
