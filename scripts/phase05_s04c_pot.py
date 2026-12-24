"""Phase 05 Step 04c — peaks over threshold against the block-maxima fits.

Fits the GPD at the sampled cells and compares its 20-season levels with those
of the GEV at the same cells: the level of Step 03 (shape of the region where
that was accepted) and the level of a GEV with the cell's own shape.

Usage:
    python scripts/phase05_s04c_pot.py [--n-boot 1000]
    (after phase05_s04c_sample.py and phase05_s03_stationary_fits.py)

Outputs (outputs/tables/):
    phase05_s04c_cells.csv        every sampled cell, 95th-percentile threshold
    phase05_s04c_summary.csv      POT against GEV, per variable
    phase05_s04c_stability.csv    results by threshold, per variable

Levels are in physical units. Differences are POT minus GEV: for the coldest
night a negative difference means a colder POT level. Regional values are
unweighted means over the sampled cells; the headline is their median over the
broadacre regions. Intervals (95%) resample whole seasons with the threshold
held fixed; both methods and all cells use the same resampled seasons.

`record_beyond_*` marks cells whose own record lies beyond the upper end of the
fitted distribution, which moment-type estimators do not rule out: the fit is then
too short-tailed for the data it was made from.

How the difference is read, fixed before the fits: against the width of the
Step 03 interval. A headline difference below a quarter of that width is called
agreement, one above half of it disagreement. An interval of the difference that
excludes zero is not enough by itself: on simulated data without any real
difference the two methods differ by up to about 0.1 °C or 0.1 days, and the
paired interval is narrow enough to show it.

Validation (exit code 1 on failure): every point fit finite; at least 30 events
at the main threshold; intervals ordered.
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

from src.indicators._base import open_indicator_dataset  # noqa: E402
from src.models import evt, pot  # noqa: E402
from src.models.block_maxima import (  # noqa: E402
    BLOCK_DIR,
    BLOCK_VARIABLES,
    load_block_series,
)
from src.models.evt_trend import interval, resampled_seasons  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

MIN_EVENTS = 30


def _write_csv(df: pd.DataFrame, name: str) -> None:
    path = TABLES_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.4f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(df))


def _gev_own_shape(x: np.ndarray, var) -> np.ndarray:
    lm = evt.sample_lmoments(x)
    xi = evt.xi_from_t3(lm.t3)
    loc, scale = evt.gev_from_lmoments(lm.l1, lm.l2, xi)
    return pot.physical_level(evt.return_level(pot.PERIOD, loc, scale, xi), var)


def _upper_end(start, scale, xi) -> np.ndarray:
    """Upper end of a GEV or GPD on the fitted scale; inf unless xi < 0."""
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(xi < 0, start - scale / xi, np.inf)


def _region_mean(x: np.ndarray, region: np.ndarray) -> np.ndarray:
    """Mean over the sampled cells of each region, on the last axis."""
    return np.stack([x[..., region == r].mean(axis=-1) for r in np.unique(region)], -1)


def main(n_boot: int) -> None:
    with open_indicator_dataset(pot.SAMPLE_FILE) as ds:
        ds = ds.load()
    region = ds["aagis_code"].values
    rows = ds["row"].values
    n_seasons = ds.sizes["season"]
    seasons = resampled_seasons(n_seasons, n_boot)
    times = np.stack([np.bincount(s, minlength=n_seasons) for s in seasons])

    cell_rows, summary_rows, stability_rows, errors = [], [], [], []
    for name in pot.DAILY:
        var = BLOCK_VARIABLES[name]
        daily = ds[name].values
        x = load_block_series(name).values[:, rows].astype(float)
        path = BLOCK_DIR.parent / "stationary" / f"{name}.nc"
        with open_indicator_dataset(path) as fit03:
            at = fit03.isel(cell=rows)
            step03 = at["level"].sel(period=int(pot.PERIOD)).values
            width = np.abs(at["level20_high"] - at["level20_low"]).values
            gev_end = _upper_end(at["loc"].values, at["scale"].values, at["xi"].values)
        gev_passed = x.max(axis=0) > gev_end
        own = _gev_own_shape(x, var)
        own_boot = np.stack([_gev_own_shape(x[s], var) for s in seasons])

        level, by_threshold = {}, []
        boot = np.empty((n_boot, rows.size))
        for pct in pot.PERCENTILES:
            events = [
                pot.cell_events(name, daily[:, :, c], pct) for c in range(rows.size)
            ]
            fits = [pot.fit_gpd(e.excess, n_seasons) for e in events]
            level[pct] = np.array(
                [
                    pot.physical_level(pot.gpd_level(pot.PERIOD, e.threshold, f), var)[
                        0
                    ]
                    for e, f in zip(events, fits)
                ]
            )
            by_threshold.append((pct, events, fits))
            if not np.isfinite(level[pct]).all():
                errors.append(f"{name}, {pct}%: a fit is not finite")
            if pct != pot.MAIN_PERCENTILE:
                continue
            if min(e.excess.size for e in events) < MIN_EVENTS:
                errors.append(f"{name}: a cell has fewer than {MIN_EVENTS} events")
            for c, e in enumerate(events):
                f = pot.fit_gpd(e.excess, n_seasons, times[:, e.season])
                boot[:, c] = pot.physical_level(
                    pot.gpd_level(pot.PERIOD, e.threshold, f), var
                )
            low, high = interval(boot)
            if not (low <= high).all():
                errors.append(f"{name}: intervals not ordered")
            main_level = level[pct]
            pot_passed = np.array(
                [
                    e.excess[-1] > _upper_end(0.0, f.scale[0], f.xi[0])
                    for e, f in zip(events, fits)
                ]
            )
            clustering = [pot.dispersion(e.season, n_seasons) for e in events]
            for c, (e, f) in enumerate(zip(events, fits)):
                cell_rows.append(
                    {
                        "variable": name,
                        "aagis_code": region[c],
                        "lat": ds["lat"].values[c],
                        "lon": ds["lon"].values[c],
                        "threshold": var.sign * e.threshold,
                        "events": e.excess.size,
                        "dispersion": clustering[c],
                        "scale": f.scale[0],
                        "xi": f.xi[0],
                        "level20_pot": main_level[c],
                        "low": low[c],
                        "high": high[c],
                        "level20_step03": step03[c],
                        "level20_gev_own_shape": own[c],
                        "step03_width": width[c],
                        "record_beyond_pot": pot_passed[c],
                        "record_beyond_step03": gev_passed[c],
                    }
                )

        def headline(a):
            return np.median(_region_mean(a, region), axis=-1)

        d_low, d_high = interval(headline(boot - own_boot))
        d03 = main_level - step03
        summary_rows.append(
            {
                "variable": name,
                "cells": rows.size,
                "level20_pot": headline(main_level),
                "level20_step03": headline(step03),
                "pot_minus_step03": headline(d03),
                "p10_cells": np.percentile(d03, 10),
                "p90_cells": np.percentile(d03, 90),
                "step03_width": np.median(width),
                "step03_inside_pot_interval": (
                    (step03 >= low) & (step03 <= high)
                ).mean(),
                "pot_minus_gev_own_shape": headline(main_level - own),
                "own_low": d_low,
                "own_high": d_high,
                "pot_width": np.median(high - low),
                "dispersion": np.median(clustering),
                "record_beyond_pot": pot_passed.mean(),
                "record_beyond_step03": gev_passed.mean(),
            }
        )
        for pct, events, fits in by_threshold:
            change = level[pct] - main_level
            stability_rows.append(
                {
                    "variable": name,
                    "percentile": pct,
                    "events_median": np.median([e.excess.size for e in events]),
                    "events_min": min(e.excess.size for e in events),
                    "xi_median": np.median([f.xi[0] for f in fits]),
                    "level_change_from_95": headline(change),
                    "change_p10_cells": np.percentile(change, 10),
                    "change_p90_cells": np.percentile(change, 90),
                    "level_minus_step03": headline(level[pct] - step03),
                }
            )
        log.info("%s done", name)

    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")
    summary, stability = pd.DataFrame(summary_rows), pd.DataFrame(stability_rows)
    _write_csv(pd.DataFrame(cell_rows), "phase05_s04c_cells.csv")
    _write_csv(summary, "phase05_s04c_summary.csv")
    _write_csv(stability, "phase05_s04c_stability.csv")
    print("\nPOT against GEV, 20-season level:")
    print(summary.set_index("variable").T.round(3).to_string())
    print("\nBy threshold:")
    print(stability.round(3).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 05 Step 04c: POT")
    parser.add_argument("--n-boot", type=int, default=1000)
    main(parser.parse_args().n_boot)
