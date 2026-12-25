"""
src/models/drought_frequency.py — how often a season is in drought (Phase 05, Step 04b).

Design: PROJECT_LOG, Phase 05 Step 04 (design). A cell is in drought in a season
when its October index is at or below -1.645, the 1-in-20 level under the
baseline. The share of cell-seasons in drought is compared between the seasons
up to 1990 and those from 1991.

Three things decide what that comparison means:

  * The 1-in-20 level is estimated from about 30 seasons, so seasons outside the
    baseline fall below it more often than 1 time in 20 even without any change,
    and seasons inside it less often. `expected_shares` gives both frequencies
    for an unchanged climate whose totals follow the fitted distribution.
  * Resampling seasons within a period (`bootstrap_shares`) holds the estimated
    level fixed. `reordered_shares` adds what that leaves out: the seasons of the
    whole record are put in random order, the level is estimated again from the
    seasons that land in the baseline, and the shares are counted. This is the
    result when the order of the seasons carries no information, with the
    dependence between cells kept and without assuming that the fitted
    distribution is right in the dry tail. Its mean is the reference for "no
    change" and its spread the range to judge a difference by. It treats seasons
    as independent, so droughts lasting several years make it somewhat narrow.
  * A season is in drought when its accumulation is at or below the level itself,
    which gives the same answer as the stored index grids and lets the level be
    estimated again for every order of the seasons.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

import numpy as np
from scipy import special, stats

from src.indicators.drought import logistic_fit, logistic_quantile, monthly_cells
from src.models.evt import SEED
from src.models.evt_stationary import RegionIndex
from src.paths import DATA_PROCESSED

ACCUMULATION_FILE: Path = (
    DATA_PROCESSED / "evt" / "drought" / "october_accumulations.nc"
)
EVENT_LEVEL: float = -1.645
EVENT_PROB: float = float(stats.norm.cdf(EVENT_LEVEL))
LAST_EARLY: int = 1990
N_DRAWS: int = 1000
PERIODS: tuple[str, str] = ("early", "late")


class DroughtIndex(NamedTuple):
    name: str
    role: str
    family: str  # distribution behind the index
    months: int  # accumulation, ending in October
    first: int  # first season with a complete accumulation
    baseline: tuple[int, int]


DROUGHT_INDICES: dict[str, DroughtIndex] = {
    d.name: d
    for d in (
        DroughtIndex("spi12", "main", "gamma", 12, 1962, (1961, 1990)),
        DroughtIndex("spi3", "second", "gamma", 3, 1961, (1961, 1990)),
        DroughtIndex("spei12", "sensitivity", "logistic", 12, 1971, (1970, 1999)),
    )
}


# ---------------------------------------------------------------------------
# Accumulations
# ---------------------------------------------------------------------------


def october_totals(
    monthly: dict[int, np.ndarray], months: int, first: int, last: int
) -> np.ndarray:
    """(season, cell) totals of the `months` months that end in October."""
    out = []
    for year in range(first, last + 1):
        now = monthly[year][max(0, 10 - months) : 10].sum(axis=0)
        if months > 10:
            now = now + monthly[year - 1][10 - months :].sum(axis=0)
        out.append(now)
    return np.array(out)


# ---------------------------------------------------------------------------
# The drought level under a baseline
# ---------------------------------------------------------------------------


def gamma_fit(base: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Shape, scale and probability of zero per column, as in `fit_spi_params`."""
    wet = base > 0
    n = wet.sum(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        mean = np.where(wet, base, 0).sum(axis=0) / n
        a = np.log(mean) - np.log(np.where(wet, base, 1)).sum(axis=0) / n
        shape = (1 + np.sqrt(1 + 4 * a / 3)) / (4 * a)
        scale = mean / shape
    bad = (n < 4) | ~(a > 0)
    zero = 1 - n / base.shape[0]
    return np.where(bad, np.nan, shape), np.where(bad, np.nan, scale), zero


def drought_level(base: np.ndarray, family: str) -> np.ndarray:
    """Accumulation at which the index equals EVENT_LEVEL, per column.

    -inf where zero totals alone are more likely than the event probability
    (no total can then be an event); NaN where the distribution has no fit.
    """
    if family == "gamma":
        shape, scale, zero = gamma_fit(base)
        p = np.clip((EVENT_PROB - zero) / (1 - np.minimum(zero, 0.99)), 0, 1)
        level = scale * special.gammaincinv(shape, p)
        return np.where(zero <= EVENT_PROB, level, np.where(zero < 1, -np.inf, np.nan))
    if family == "logistic":
        return logistic_quantile(EVENT_PROB, *logistic_fit(base))
    raise ValueError(f"unknown family {family!r}")


def drought_events(
    totals: np.ndarray, in_baseline: np.ndarray, family: str
) -> np.ndarray:
    """1 where a season is in drought, 0 where not, NaN where there is no fit."""
    level = drought_level(totals[in_baseline], family)
    return np.where(np.isfinite(totals) & ~np.isnan(level), totals <= level, np.nan)


# ---------------------------------------------------------------------------
# What an unchanged climate would give
# ---------------------------------------------------------------------------

# Gamma shape, and L-skewness of the logistic. Wide enough for the cropping cells;
# values outside are held at the ends.
SHAPE_GRID = {
    "gamma": np.geomspace(0.5, 200, 14),
    "logistic": np.linspace(-0.5, 0.5, 11),
}


def period_shares(events: np.ndarray, late: np.ndarray) -> np.ndarray:
    """Mean over the seasons of each period, on a new first axis."""
    return np.stack([events[~late].mean(axis=0), events[late].mean(axis=0)])


def expected_shares(
    shape: np.ndarray,
    in_baseline: np.ndarray,
    late: np.ndarray,
    family: str,
    n_sim: int = 20_000,
    seed: int = SEED,
) -> np.ndarray:
    """(period, cell) share of seasons in drought when nothing changes.

    The frequencies depend on the shape of the distribution only, not on its
    scale or origin. They are simulated on SHAPE_GRID and interpolated.
    """
    rng = np.random.default_rng(seed)
    grid = SHAPE_GRID[family]
    size = (in_baseline.size, n_sim)
    out = []
    for value in grid:
        if family == "gamma":
            x = rng.standard_gamma(value, size)
        else:
            x = logistic_quantile(rng.random(size), value, 1.0, 0.0)
        e = drought_events(x, in_baseline, family)
        out.append(
            [np.nanmean(e[~late]), np.nanmean(e[late])]
        )  # over seasons and samples; samples without a fit are left out
    out = np.array(out)
    return np.stack([np.interp(shape, grid, out[:, p]) for p in (0, 1)])


def reordered_shares(
    totals: np.ndarray,
    in_baseline: np.ndarray,
    late: np.ndarray,
    family: str,
    index: RegionIndex,
    n_draws: int = N_DRAWS,
    seed: int = SEED,
) -> tuple[np.ndarray, float]:
    """(draw, period, region) shares with the seasons in random order.

    Also returns the share of cell fits that failed; those cells are left out of
    the regional mean of that draw.
    """
    rng = np.random.default_rng(seed)
    out, failed = [], 0.0
    for _ in range(n_draws):
        e = drought_events(totals[rng.permutation(late.size)], in_baseline, family)
        share = period_shares(e, late)
        ok = np.isfinite(share)
        failed += 1 - ok.mean()
        with np.errstate(invalid="ignore"):
            out.append(index.mean(np.where(ok, share, 0)) / index.mean(ok * 1.0))
    return np.array(out), failed / n_draws


def bootstrap_shares(
    season_share: np.ndarray,
    late: np.ndarray,
    n_draws: int = N_DRAWS,
    seed: int = SEED,
) -> np.ndarray:
    """(draw, period, region) shares from seasons resampled within each period.

    `season_share` is (season, region); all regions use the same seasons.
    """
    rng = np.random.default_rng(seed)
    out = []
    for rows in (np.flatnonzero(~late), np.flatnonzero(late)):
        pick = rng.choice(rows, (n_draws, rows.size))
        out.append(season_share[pick].mean(axis=1))
    return np.stack(out, axis=1)


__all__ = [
    "ACCUMULATION_FILE",
    "EVENT_LEVEL",
    "EVENT_PROB",
    "LAST_EARLY",
    "N_DRAWS",
    "PERIODS",
    "DroughtIndex",
    "DROUGHT_INDICES",
    "monthly_cells",
    "october_totals",
    "gamma_fit",
    "logistic_fit",
    "logistic_quantile",
    "drought_level",
    "drought_events",
    "period_shares",
    "expected_shares",
    "reordered_shares",
    "bootstrap_shares",
]
