"""
src/models/pot.py — peaks over threshold at a sample of cells (Phase 05, Step 04c).

Design: PROJECT_LOG, Phase 05 Steps 01 and 04 (design). The generalised Pareto
distribution (GPD) is fitted to the hottest days, the coldest nights and the
longest dry spells of about ten cells per broadacre region, as a check on the
block-maxima fits of Step 03 that uses more of the data than one value a season.

Conventions:
  * Values are on the fitted scale of `block_maxima` (minima negated).
  * The threshold is a percentile of all days of the window, or of all dry
    spells. For spells, which are whole days, it is moved to the middle between
    two whole numbers, so that an excess is not systematically half a day short.
  * Threshold days fewer than MIN_GAP days apart belong to one event, which is
    represented by its highest value. Events do not run across seasons.
  * The GPD is fitted by L-moments, like the GEV of Step 03.
  * The T-season level is the value that the highest event of a season exceeds
    with probability 1/T, with events arriving as a Poisson process. This is the
    definition behind the GEV levels; a level "exceeded once in T seasons on
    average" would be lower for short periods and would not be comparable.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
import pandas as pd

from src.indicators._base import RAIN, TMAX, TMIN, read_cells
from src.indicators.drought import RAIN_DRY_THRESHOLD
from src.models import evt
from src.models.block_maxima import BLOCK_DIR, BLOCK_VARIABLES, BlockVariable

SAMPLE_FILE = BLOCK_DIR.parent / "pot" / "daily_sample.nc"
CELLS_PER_REGION: int = 10
PERCENTILES: tuple[float, ...] = (90.0, 92.5, 95.0, 97.5)
MAIN_PERCENTILE: float = 95.0
MIN_GAP: int = 3
PERIOD: float = 20.0
DAILY: dict[str, str] = {"txx_sep_oct": TMAX, "tnn_aug_oct": TMIN, "cdd_apr_oct": RAIN}


# ---------------------------------------------------------------------------
# Sample and daily data
# ---------------------------------------------------------------------------


def sample_cells(cells: pd.DataFrame, use: np.ndarray, codes: set[str]) -> np.ndarray:
    """Row numbers of at most CELLS_PER_REGION evenly spread cells per region."""
    region = cells["aagis_code"].astype(str).to_numpy()
    lat, lon = cells["lat"].to_numpy(dtype=float), cells["lon"].to_numpy(dtype=float)
    out = []
    for code in sorted(codes):
        m = np.flatnonzero((region == code) & use)
        out.append(m[evt.thin_cells(lat[m], lon[m], CELLS_PER_REGION)])
    return np.concatenate(out)


def window_days(name: str, year: int, flat_idx: np.ndarray, loader=None) -> np.ndarray:
    """(day, cell) values of the variable's window in one year, physical units."""
    var = BLOCK_VARIABLES[name]
    values, times = read_cells(DAILY[name], year, flat_idx, loader=loader)
    return values[np.isin(pd.DatetimeIndex(times).month, var.months)]


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


class Events(NamedTuple):
    """Peaks above a threshold at one cell, in ascending order."""

    threshold: float
    excess: np.ndarray
    season: np.ndarray  # season number of each event


def dry_spells(rain: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Lengths and season numbers of all dry spells: rain is (season, day)."""
    dry = np.pad(rain < RAIN_DRY_THRESHOLD, ((0, 0), (1, 1))).astype(np.int8)
    step = np.diff(dry, axis=1)
    season, start = np.nonzero(step == 1)
    _, end = np.nonzero(step == -1)
    return end - start, season


def threshold_events(x: np.ndarray, percentile: float) -> Events:
    """Declustered peaks of daily values x (season, day) on the fitted scale."""
    u = float(np.percentile(x, percentile))
    season, day = np.nonzero(x > u)
    new = np.r_[True, (np.diff(season) != 0) | (np.diff(day) >= MIN_GAP)]
    starts = np.flatnonzero(new)
    peak = np.maximum.reduceat(x[season, day], starts)
    order = np.argsort(peak, kind="stable")
    return Events(u, peak[order] - u, season[starts][order])


def spell_events(rain: np.ndarray, percentile: float) -> Events:
    """Dry spells longer than a percentile of all spells of the cell."""
    length, season = dry_spells(rain)
    u = np.floor(np.percentile(length, percentile)) + 0.5
    over = length > u
    length, season = length[over], season[over]
    order = np.argsort(length, kind="stable")
    return Events(float(u), length[order] - u, season[order])


def cell_events(name: str, daily: np.ndarray, percentile: float) -> Events:
    """Events of one cell from its physical daily values (season, day)."""
    if name == "cdd_apr_oct":
        return spell_events(daily, percentile)
    return threshold_events(BLOCK_VARIABLES[name].sign * daily, percentile)


def dispersion(season: np.ndarray, n_seasons: int) -> float:
    """Variance over mean of the events per season; 1 for a Poisson process."""
    n = np.bincount(season, minlength=n_seasons)
    return float(n.var(ddof=1) / n.mean())


# ---------------------------------------------------------------------------
# Generalised Pareto distribution
# ---------------------------------------------------------------------------


class GpdFit(NamedTuple):
    rate: np.ndarray  # events per season
    scale: np.ndarray
    xi: np.ndarray


def fit_gpd(excess: np.ndarray, n_seasons: int, counts=None) -> GpdFit:
    """L-moment fit to ascending excesses.

    `counts` (sample, event) says how often each event occurs in each bootstrap
    sample; every sample is then fitted at once.
    """
    if counts is None:
        counts = np.ones((1, excess.size))
    counts = np.asarray(counts, dtype=float)
    n = counts.sum(axis=1)
    before = np.cumsum(counts, axis=1) - counts
    ranks = counts * before + counts * (counts - 1) / 2  # sum of (rank - 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        b0 = counts @ excess / n
        l2 = 2 * (ranks @ excess) / (n * (n - 1)) - b0
        ratio = b0 / l2
    return GpdFit(n / n_seasons, b0 * (ratio - 1), 2 - ratio)


def gpd_level(period: float, threshold: float, fit: GpdFit) -> np.ndarray:
    """Value exceeded by the highest event of a season with probability 1/period."""
    y = fit.rate / -np.log1p(-1 / period)
    small = np.abs(fit.xi) < 1e-9
    xi = np.where(small, 1.0, fit.xi)
    return threshold + fit.scale * np.where(small, np.log(y), (y**xi - 1) / xi)


def physical_level(z: np.ndarray, var: BlockVariable) -> np.ndarray:
    """From the fitted to the physical scale, held at the variable's bound."""
    return var.sign * (z if var.upper is None else np.minimum(z, var.upper))


def exponential_residuals(events: Events, fit: GpdFit) -> np.ndarray:
    """Excesses transformed to the unit exponential distribution."""
    xi, scale = float(fit.xi[0]), float(fit.scale[0])
    if abs(xi) < 1e-9:
        return events.excess / scale
    with np.errstate(divide="ignore"):
        return np.log(np.maximum(1 + xi * events.excess / scale, 0)) / xi


def mean_excess(values: np.ndarray, percentiles: np.ndarray) -> np.ndarray:
    """Mean excess of all values over each percentile (mean residual life)."""
    v = np.ravel(values)
    return np.array([(v[v > u] - u).mean() for u in np.percentile(v, percentiles)])


__all__ = [
    "SAMPLE_FILE",
    "CELLS_PER_REGION",
    "PERCENTILES",
    "MAIN_PERCENTILE",
    "MIN_GAP",
    "PERIOD",
    "DAILY",
    "sample_cells",
    "window_days",
    "Events",
    "dry_spells",
    "threshold_events",
    "spell_events",
    "cell_events",
    "dispersion",
    "GpdFit",
    "fit_gpd",
    "gpd_level",
    "physical_level",
    "exponential_residuals",
    "mean_excess",
]
