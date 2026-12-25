"""
src/models/compound.py — hot and dry seasons together (Phase 05, Step 06).

Design: PROJECT_LOG, Phase 06 Step 01 (design), §8. The unit is a region and a
growing season. A season is

  * hot when the region's days above 30 °C in September–October are at or above
    their 80th percentile of the baseline (1961–1990), and
  * dry when SPI-12 at October is at or below its 20th percentile of the
    baseline,

and compound when it is both. SPI-12 starts in 1962, so every series here does.

"No change" is not 20%: the levels are estimated from 29 seasons. The reference
is the same as for drought frequency (`drought_frequency.reordered_shares`): the
seasons are put in random order, the levels are estimated again from those that
land in the baseline, and the shares are counted. All regions follow the same
order, so their shared weather is kept.

A region whose 80th percentile of hot days is zero has no level: every season
would be hot. Such a region is left out and reported.

No yield enters this module.
"""

from __future__ import annotations

import numpy as np

from src.models.evt import SEED

FIRST_SEASON: int = 1962
BASELINE: tuple[int, int] = (1961, 1990)
HOT_PERCENTILE: float = 80.0
DRY_PERCENTILE: float = 20.0
N_DRAWS: int = 1000
EVENTS: tuple[str, ...] = ("hot", "dry", "compound")
YIELD_SEASONS: tuple[int, int] = (1989, 2023)
CHANGE_YEARS: tuple[int, int] = (1961, 2023)


def season_levels(
    hot_days: np.ndarray, spi: np.ndarray, in_baseline: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """(hot level, dry level) per region; the hot level is NaN where it is zero."""
    hot = np.percentile(hot_days[in_baseline], HOT_PERCENTILE, axis=0)
    dry = np.percentile(spi[in_baseline], DRY_PERCENTILE, axis=0)
    return np.where(hot > 0, hot, np.nan), dry


def season_events(
    hot_days: np.ndarray, spi: np.ndarray, in_baseline: np.ndarray
) -> np.ndarray:
    """(event, season, region) of 0/1, NaN where a region has no hot level."""
    hot_level, dry_level = season_levels(hot_days, spi, in_baseline)
    none = np.isnan(hot_level)
    hot = np.where(none, np.nan, hot_days >= np.where(none, np.inf, hot_level))
    dry = (spi <= dry_level).astype(float)
    return np.stack([hot, dry, hot * dry])


def late_shares(events: np.ndarray, late: np.ndarray) -> np.ndarray:
    """(event, region) share of the later seasons."""
    return events[:, late].mean(axis=1)


def reordered_late_shares(
    hot_days: np.ndarray,
    spi: np.ndarray,
    in_baseline: np.ndarray,
    late: np.ndarray,
    n_draws: int = N_DRAWS,
    seed: int = SEED,
) -> np.ndarray:
    """(draw, event, region) late shares with the seasons in random order."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n_draws):
        p = rng.permutation(late.size)
        out.append(late_shares(season_events(hot_days[p], spi[p], in_baseline), late))
    return np.array(out)


def bootstrap_late_shares(
    events: np.ndarray, late: np.ndarray, n_draws: int = N_DRAWS, seed: int = SEED
) -> np.ndarray:
    """(draw, event, region) late shares from later seasons resampled whole."""
    rng = np.random.default_rng(seed)
    rows = np.flatnonzero(late)
    pick = rng.choice(rows, (n_draws, rows.size))
    return events[:, pick].mean(axis=2).transpose(1, 0, 2)


# ---------------------------------------------------------------------------
# Can heat and water be told apart?
# ---------------------------------------------------------------------------


def detrend(x: np.ndarray, years: np.ndarray) -> np.ndarray:
    """Residuals from a straight line in time, per column."""
    design = np.column_stack([np.ones(years.size), years - years.mean()])
    return x - design @ np.linalg.lstsq(design, x, rcond=None)[0]


def explained(y: np.ndarray, predictors: np.ndarray) -> float:
    """R² of a regression without intercept on (observation, predictor).

    `y` and the predictors are residuals, so an intercept would be zero. With
    the residuals of all regions stacked this is the R² behind the variance
    inflation of a common coefficient.
    """
    fit = predictors @ np.linalg.lstsq(predictors, y, rcond=None)[0]
    return float(1 - ((y - fit) ** 2).sum() / (y**2).sum())


# ---------------------------------------------------------------------------
# Change of the predictors along their linear trend
# ---------------------------------------------------------------------------


def trend_change(
    x: np.ndarray, years: np.ndarray, span: tuple[int, int] = CHANGE_YEARS
) -> np.ndarray:
    """Difference of the fitted straight line between the two years, per column."""
    t = years - years.mean()
    slope = t @ (x - x.mean(axis=0)) / (t @ t)
    return slope * (span[1] - span[0])


def bootstrap_trend_change(
    x: np.ndarray,
    years: np.ndarray,
    span: tuple[int, int] = CHANGE_YEARS,
    n_draws: int = N_DRAWS,
    seed: int = SEED,
) -> np.ndarray:
    """(draw, column) changes from seasons resampled with their year."""
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, years.size, (n_draws, years.size))
    return np.array([trend_change(x[p], years[p], span) for p in picks])


__all__ = [
    "FIRST_SEASON",
    "BASELINE",
    "HOT_PERCENTILE",
    "DRY_PERCENTILE",
    "N_DRAWS",
    "EVENTS",
    "YIELD_SEASONS",
    "CHANGE_YEARS",
    "season_levels",
    "season_events",
    "late_shares",
    "reordered_late_shares",
    "bootstrap_late_shares",
    "detrend",
    "explained",
    "trend_change",
    "bootstrap_trend_change",
]
