"""
src/models/evt_stationary.py — stationary GEV fits and region products (Phase 05).

Two products are kept apart (PROJECT_LOG, Phase 05 Step 01, point 3):

  * typical cell   — each cell has its own location and scale and, by default,
                     the shape shared by its region; the region value is the
                     cos(latitude)-weighted mean (and percentiles) of the cells'
                     return levels;
  * region season  — a separate GEV fitted to the region-mean series of the
                     block values. This is the series that can be set beside
                     regional yield.

Where the Step 02 check rejected one shape per region, the cells keep their own
shapes. Intervals come from a bootstrap that resamples years and keeps all cells
of a year together; every replicate re-estimates all parameters, shapes included.

All public results are on the physical scale: for minima a return level is the
low value reached once in T seasons.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
import pandas as pd

from src.indicators._base import cos_lat_weights
from src.models import evt
from src.models.block_maxima import BlockVariable

PERIODS: tuple[int, ...] = (10, 20, 50)
CURVE_PERIODS: np.ndarray = np.round(np.geomspace(1.1, 50, 24), 3)
N_BOOT: int = 1000
LEVEL: float = 0.95
CELL_STATS: tuple[str, ...] = ("mean", "p10", "p50", "p90")

# Limits whose seasonal probability links the temperature extremes to the
# Phase 04 day counts: above 30/32/34 °C, below 2/0 °C.
THRESHOLDS: dict[str, tuple[float, ...]] = {
    "txx_sep_oct": (30.0, 32.0, 34.0),
    "tnn_aug_oct": (2.0, 0.0),
}


class RegionIndex:
    """Eligible cells of each region, with cos(latitude) weights.

    Gives the same statistics as `_base.RegionAggregator` (weighted mean over
    the cells, unweighted percentiles) for arrays that are already per cell and
    carry leading dimensions, so that a whole set of return levels is reduced at
    once inside the bootstrap.
    """

    def __init__(self, cells: pd.DataFrame, eligible: np.ndarray):
        codes = cells["aagis_code"].astype(str).to_numpy()
        lat = cells["lat"].to_numpy(dtype=float)
        eligible = np.asarray(eligible, dtype=bool)
        self.regions = [r for r in np.unique(codes) if eligible[codes == r].any()]
        self.members = [np.flatnonzero((codes == r) & eligible) for r in self.regions]
        self.weights = [cos_lat_weights(lat[m]) for m in self.members]
        self.n_cells = np.array([m.size for m in self.members])
        self.number = np.full(codes.size, -1)
        for i, m in enumerate(self.members):
            self.number[m] = i

    def mean(self, x: np.ndarray) -> np.ndarray:
        """Weighted mean: (..., n_cells) -> (..., n_regions)."""
        cols = [x[..., m] @ w for m, w in zip(self.members, self.weights)]
        return np.stack(cols, axis=-1)

    def stats(self, x: np.ndarray) -> np.ndarray:
        """CELL_STATS on a new first axis: (stat, ..., n_regions)."""
        q = [float(s[1:]) for s in CELL_STATS[1:]]
        pct = [np.percentile(x[..., m], q, axis=-1) for m in self.members]
        return np.concatenate([self.mean(x)[None], np.stack(pct, axis=-1)])


class CellFit(NamedTuple):
    loc: np.ndarray
    scale: np.ndarray
    xi: np.ndarray  # shape used for each cell
    xi_region: np.ndarray  # shared shape of each region


def fit_cells(x: np.ndarray, index: RegionIndex, own_shape: np.ndarray) -> CellFit:
    """L-moment GEV fits of every eligible cell; other cells are NaN.

    `own_shape` flags, per region, those whose cells keep their own shapes. The
    shared shape comes from the unweighted mean of the cells' L-skewness.
    """
    lm = evt.sample_lmoments(x)
    xi_region = evt.xi_from_t3([np.nanmean(lm.t3[m]) for m in index.members])
    inside = index.number >= 0
    xi = np.full(x.shape[1], np.nan)
    num = index.number[inside]
    xi[inside] = np.where(
        np.asarray(own_shape)[num], evt.xi_from_t3(lm.t3[inside]), xi_region[num]
    )
    loc, scale = evt.gev_from_lmoments(lm.l1, lm.l2, xi)
    return CellFit(loc, scale, xi, xi_region)


def levels(periods, loc, scale, xi, var: BlockVariable) -> np.ndarray:
    """Physical return levels, (period, ...), held at the variable's hard bound."""
    t = np.asarray(periods, dtype=float).reshape((-1,) + (1,) * np.ndim(loc))
    z = evt.return_level(t, loc, scale, xi)
    if var.upper is not None:
        z = np.minimum(z, var.upper)
    return var.sign * z


def exceedance(limits, loc, scale, xi, var: BlockVariable) -> np.ndarray:
    """Seasonal probability of passing each physical limit, (limit, ...).

    Passing means above it for maxima and below it for minima.
    """
    u = var.sign * np.asarray(limits, dtype=float).reshape((-1,) + (1,) * np.ndim(loc))
    return 1 - evt.gev_cdf(u, loc, scale, xi)


def _statistics(
    x: np.ndarray,
    index: RegionIndex,
    own_shape: np.ndarray,
    var: BlockVariable,
    events: np.ndarray,
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Every reported region quantity for one (possibly resampled) series.

    `events` holds the region-season values (fitted scale) of the named seasons,
    taken from the original data and so fixed across replicates.
    """
    fit = fit_cells(x, index, own_shape)
    cell_levels = levels(PERIODS, fit.loc, fit.scale, fit.xi, var)
    series = index.mean(x)
    lm = evt.sample_lmoments(series)
    xi = evt.xi_from_t3(lm.t3)
    season = (*evt.gev_from_lmoments(lm.l1, lm.l2, xi), xi)
    out = {
        "cell_level": index.stats(cell_levels),
        "season_level": levels(PERIODS, *season, var),
        "season_curve": levels(CURVE_PERIODS, *season, var),
        "xi_region": fit.xi_region,
        "xi_season": xi,
        "event_prob": 1 - evt.gev_cdf(events, *season),
    }
    limits = THRESHOLDS.get(var.name)
    if limits:
        p = exceedance(limits, fit.loc, fit.scale, fit.xi, var)
        out["cell_prob"] = index.mean(p)
        out["season_prob"] = exceedance(limits, *season, var)
    return out, cell_levels[PERIODS.index(20)]


class StationaryResult(NamedTuple):
    fit: CellFit
    estimate: dict[str, np.ndarray]
    low: dict[str, np.ndarray]
    high: dict[str, np.ndarray]
    cell_low: np.ndarray  # interval of each cell's 20-season level
    cell_high: np.ndarray
    season_series: np.ndarray  # (block, region), fitted scale


def stationary_analysis(
    x: np.ndarray,
    index: RegionIndex,
    own_shape: np.ndarray,
    var: BlockVariable,
    event_rows: list[int],
    n_boot: int = N_BOOT,
    seed: int = evt.SEED,
) -> StationaryResult:
    """Point estimates and percentile intervals for one variable."""
    x = np.asarray(x, dtype=float)
    series = index.mean(x)
    events = series[list(event_rows)]
    estimate, _ = _statistics(x, index, own_shape, var, events)
    rng = np.random.default_rng(seed)
    n = x.shape[0]
    draws: dict[str, list] = {k: [] for k in estimate}
    cell = np.empty((n_boot, x.shape[1]), dtype=np.float32)
    for b in range(n_boot):
        stats, cell[b] = _statistics(
            x[rng.integers(0, n, n)], index, own_shape, var, events
        )
        for k, v in stats.items():
            draws[k].append(v)
    tail = [(1 - LEVEL) / 2, (1 + LEVEL) / 2]
    bounds = {k: np.quantile(np.stack(v), tail, axis=0) for k, v in draws.items()}
    cell_low, cell_high = np.quantile(cell, tail, axis=0)
    return StationaryResult(
        fit_cells(x, index, own_shape),
        estimate,
        {k: v[0] for k, v in bounds.items()},
        {k: v[1] for k, v in bounds.items()},
        cell_low,
        cell_high,
        series,
    )


def gumbel_residuals(x: np.ndarray, fit: CellFit) -> np.ndarray:
    """Blocks mapped to the standard Gumbel scale through each cell's own fit.

    Under a correct fit every cell's values are standard Gumbel whatever its
    parameters, so cells with different shapes can share one QQ plot.
    """
    with np.errstate(divide="ignore", invalid="ignore"):
        return -np.log(-np.log(evt.gev_cdf(x, fit.loc, fit.scale, fit.xi)))


__all__ = [
    "PERIODS",
    "CURVE_PERIODS",
    "N_BOOT",
    "CELL_STATS",
    "THRESHOLDS",
    "RegionIndex",
    "CellFit",
    "fit_cells",
    "levels",
    "exceedance",
    "StationaryResult",
    "stationary_analysis",
    "gumbel_residuals",
]
