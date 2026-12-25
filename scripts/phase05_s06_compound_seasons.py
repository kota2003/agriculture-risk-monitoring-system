"""Phase 05 Step 06 — compound hot and dry seasons, and how heat and water move together.

Region series only; no yield is read. Definitions and reference as fixed in
PROJECT_LOG, Phase 06 Step 01 (design), §8; see `src/models/compound.py`.

Usage:
    python scripts/phase05_s06_compound_seasons.py [--n-draws 1000]

Expected, written before the first run: hot seasons are more frequent from 1991
(moderate to high confidence, as the hottest day has risen); dry seasons by SPI-12
somewhat more frequent, inside the range of random orders (moderate, Step 04b);
compound seasons more frequent (moderate); hot days correlate negatively with
both SPI series in most regions (high).

Outputs (outputs/tables/):
    phase05_s06_region_shares.csv      hot, dry and compound shares per region
    phase05_s06_group_shares.csv       the same as shares of region-seasons
    phase05_s06_season_counts.csv      regions hot, dry and compound, each season
    phase05_s06_separability.csv       correlation of hot days with SPI, and the
                                       seasons that are hot and not dry, 1989–2023
    phase05_s06_predictor_change.csv   change along the linear trend, 1961–2023

Groups: the broadacre regions, and the wheat–sheep zone (main sample of Phase 06).
A group share is a mean over region-seasons.

Columns: `low`/`high` are the 95% interval from resampled seasons, the levels held;
`expected` is the mean and `order_low`/`order_high` the 95% range over random
orders of the seasons, the levels estimated again.

Validation (exit code 1 on failure): complete series; shares within 0–1; a
compound share no larger than the hot or the dry share; intervals ordered.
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

from src.models import compound as cp  # noqa: E402
from src.models.drought_frequency import LAST_EARLY  # noqa: E402
from src.models.evt_trend import interval  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402
from src.processing.feature_panel import load_region_season_features  # noqa: E402
from src.processing.yield_stats import (  # noqa: E402
    BROADACRE_ZONES,
    REGION_MAPPING_CSV,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

HOT = "hot_days_gt30_sep_oct"
SERIES = {"hot_days": HOT, "spi12": "spi12_oct", "spi3": "spi3_oct"}


def _write_csv(df: pd.DataFrame, name: str) -> None:
    path = TABLES_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.part")
    df.to_csv(tmp, index=False, float_format="%.4f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(df))


def shares(x, regions, groups, usable, base, late, n_draws):
    """Region and group tables of the shares from 1991."""
    events = cp.season_events(x["hot_days"], x["spi12"], base)
    early = events[:, ~late].mean(axis=1)
    est = cp.late_shares(events, late)
    boot = cp.bootstrap_late_shares(events, late, n_draws)
    order = cp.reordered_late_shares(x["hot_days"], x["spi12"], base, late, n_draws)

    def table(pick, **labels):
        def mean(a):
            return np.nanmean(a[..., pick], axis=-1)

        o = mean(order)
        (lo, hi), (o_lo, o_hi) = interval(mean(boot)), interval(o)
        return [
            {
                **labels,
                "event": event,
                "early": mean(early)[e],
                "late": mean(est)[e],
                "low": lo[e],
                "high": hi[e],
                "expected": o[:, e].mean(),
                "order_low": o_lo[e],
                "order_high": o_hi[e],
                "orders_reaching_late": (o[:, e] >= mean(est)[e] - 1e-12).mean(),
            }
            for e, event in enumerate(cp.EVENTS)
        ]

    region_rows, group_rows = [], []
    for r in np.flatnonzero(usable):
        region_rows += table([r], aagis_code=regions.index[r])
    for name, member in groups.items():
        pick = np.flatnonzero(member & usable)
        group_rows += table(pick, group=name, n_regions=pick.size)
    return events, pd.DataFrame(region_rows), pd.DataFrame(group_rows)


def separability(x, events, regions, groups, usable, years):
    """How far hot days can be told from water supply in the yield seasons."""
    window = (years >= cp.YIELD_SEASONS[0]) & (years <= cp.YIELD_SEASONS[1])
    res = {k: cp.detrend(v[window], years[window]) for k, v in x.items()}
    hot, dry = events[0][window], events[1][window]

    def row(pick, **labels):
        flat = {k: v[:, pick].ravel() for k, v in res.items()}
        water = np.column_stack([flat["spi12"], flat["spi3"]])
        with np.errstate(invalid="ignore"):  # a region may have no hot days
            r2 = cp.explained(flat["hot_days"], water)
            corr = [np.corrcoef(flat["hot_days"], w)[0, 1] for w in water.T]
        ok = [r for r in np.atleast_1d(pick) if usable[r]]
        h, d = hot[:, ok], dry[:, ok]
        return {
            **labels,
            "corr_spi12": corr[0],
            "corr_spi3": corr[1],
            "r2_water": r2,
            "variance_inflation": 1 / (1 - r2),
            "sd_hot_days": flat["hot_days"].std(),
            "sd_hot_days_given_water": flat["hot_days"].std() * np.sqrt(1 - r2),
            "region_seasons": h.size,
            "hot": h.sum(),
            "hot_and_dry": (h * d).sum(),
            "hot_not_dry": (h * (1 - d)).sum(),
            "dry_not_hot": ((1 - h) * d).sum(),
        }

    rows = [
        row(np.flatnonzero(member), unit=name, region_name="")
        for name, member in groups.items()
    ]
    for r, (code, name) in enumerate(regions["region_name"].items()):
        rows.append(row([r], unit=code, region_name=name))
    return pd.DataFrame(rows)


def predictor_change(x, regions, groups, years, n_draws):
    rows = []
    for name, values in x.items():
        est = cp.trend_change(values, years)
        boot = cp.bootstrap_trend_change(values, years, n_draws=n_draws)
        units = {g: np.flatnonzero(m) for g, m in groups.items()}
        units |= {code: [r] for r, code in enumerate(regions.index)}
        for unit, pick in units.items():
            lo, hi = interval(boot[:, pick].mean(axis=1))
            rows.append(
                {
                    "unit": unit,
                    "variable": name,
                    "mean": values[:, pick].mean(),
                    "change": est[pick].mean(),
                    "low": lo,
                    "high": hi,
                    "regions_up": int((est[pick] > 0).sum()),
                    "n_regions": len(pick),
                }
            )
    return pd.DataFrame(rows)


def main(n_draws: int) -> None:
    mapping = pd.read_csv(REGION_MAPPING_CSV, dtype={"aagis_code": str})
    regions = mapping[mapping["zone"].isin(BROADACRE_ZONES)].set_index("aagis_code")
    regions = regions.sort_index()
    groups = {
        "broadacre": np.ones(len(regions), bool),
        "wheat_sheep": (regions["zone"] == "Wheat Sheep").to_numpy(),
    }
    features = load_region_season_features()
    x, errors = {}, []
    for name, column in SERIES.items():
        wide = features[column].unstack("aagis_code")[list(regions.index)]
        x[name] = wide.loc[cp.FIRST_SEASON :]
        if x[name].isna().any().any():
            errors.append(f"{name}: seasons without a value")
    years = x["hot_days"].index.to_numpy()
    if not all(np.array_equal(v.index, years) for v in x.values()):
        errors.append("the series do not cover the same seasons")
    x = {k: v.to_numpy(dtype=float) for k, v in x.items()}
    base = (years >= cp.BASELINE[0]) & (years <= cp.BASELINE[1])
    late = years > LAST_EARLY

    hot_level, dry_level = cp.season_levels(x["hot_days"], x["spi12"], base)
    usable = np.isfinite(hot_level)
    log.info(
        "%d seasons (%d-%d), %d in the baseline, %d from %d; regions without a "
        "hot level: %s",
        years.size,
        years[0],
        years[-1],
        base.sum(),
        late.sum(),
        LAST_EARLY + 1,
        ", ".join(regions.index[~usable]) or "none",
    )

    events, by_region, by_group = shares(
        x, regions, groups, usable, base, late, n_draws
    )
    by_region = by_region.merge(
        regions[["region_name", "zone"]], left_on="aagis_code", right_index=True
    )
    levels = pd.DataFrame(
        {"hot_level_days": hot_level, "dry_level_spi12": dry_level},
        index=regions.index,
    )
    by_region = by_region.merge(levels, left_on="aagis_code", right_index=True)
    counts = pd.DataFrame({"season": years})
    for name, member in groups.items():
        pick = member & usable
        for e, event in enumerate(cp.EVENTS):
            counts[f"{name}_{event}"] = events[e][:, pick].sum(axis=1).astype(int)
        counts[f"{name}_regions"] = int(pick.sum())
    apart = separability(x, events, regions, groups, usable, years)
    change = predictor_change(x, regions, groups, years, n_draws)

    for t in (by_region, by_group):
        if not t[["early", "late"]].stack().between(0, 1).all():
            errors.append("shares outside 0-1")
        if not ((t["low"] <= t["high"]) & (t["order_low"] <= t["order_high"])).all():
            errors.append("intervals not ordered")
        key = "group" if "group" in t else "aagis_code"
        wide = t.pivot(index=key, columns="event", values="late")
        if (wide["compound"] > wide[["hot", "dry"]].min(axis=1) + 1e-9).any():
            errors.append("compound share above the hot or the dry share")
    for e in errors:
        log.error("VALIDATION FAILED: %s", e)
    if errors:
        sys.exit(1)
    log.info("Validation PASSED")

    _write_csv(by_region, "phase05_s06_region_shares.csv")
    _write_csv(by_group, "phase05_s06_group_shares.csv")
    _write_csv(counts, "phase05_s06_season_counts.csv")
    _write_csv(apart, "phase05_s06_separability.csv")
    _write_csv(change, "phase05_s06_predictor_change.csv")

    print("\nShare of region-seasons from 1991:")
    print(by_group.round(3).to_string(index=False))
    outside = by_region[by_region["late"] > by_region["order_high"]]
    print("\nRegions above the range of random orders:")
    print(outside.groupby("event").size().reindex(cp.EVENTS, fill_value=0).to_string())
    print("\nHot days against water supply, 1989-2023, detrended:")
    print(apart.drop(columns="region_name").round(2).to_string(index=False))
    print("\nChange along the linear trend, 1961-2023:")
    head = change[change["unit"].isin(groups)]
    print(head.round(2).to_string(index=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 05 Step 06: compound seasons")
    parser.add_argument("--n-draws", type=int, default=cp.N_DRAWS)
    main(parser.parse_args().n_draws)
