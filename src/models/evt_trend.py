"""
src/models/evt_trend.py — non-stationary GEV by region (Phase 05, Step 04a).

Design: PROJECT_LOG, Phase 05 Step 04 (design). In each region the blocks of up
to 100 evenly spread cells are standardised by the cell's mean and L-scale and
fitted together with one shape and a location linear in time ("location"), or
with location and log-scale both linear in time ("location+scale"). The first
model is also fitted to the region-mean series.

Time runs from -1 (first block) to +1 (last block), and results compare the
climates fitted at these two ends.

Resampling whole seasons keeps the dependence between cells. The resampled
seasons are drawn once per variable and shared by all regions, so replicate b of
one region belongs with replicate b of every other and broadacre summaries can
be formed inside each replicate.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

from src.models import evt
from src.models.block_maxima import BlockVariable
from src.models.evt_stationary import THRESHOLDS

MAX_CELLS: int = 100
MAX_FAILED: float = 0.05  # share of failed samples above which no interval is given
PERIOD: float = 20.0
MODELS: tuple[str, ...] = ("location", "location+scale")
FITS: tuple[tuple[str, str], ...] = (
    ("typical cell", "location"),
    ("typical cell", "location+scale"),
    ("region season", "location"),
)
# Quantities common to every variable, in the order of the result arrays.
QUANTITIES: tuple[str, ...] = (
    "level20_first",
    "level20_last",
    "level20_change",
    "prob_last",  # last-climate probability of the first climate's 1-in-20 level
    "xi",
)


def quantity_names(var: BlockVariable) -> list[str]:
    """QUANTITIES plus three probabilities (first, last, change) per limit."""
    extra = [
        f"p{part}_{limit:g}"
        for limit in THRESHOLDS.get(var.name, ())
        for part in ("first", "last", "change")
    ]
    return [*QUANTITIES, *extra]


def season_time(blocks: np.ndarray) -> np.ndarray:
    """Calendar year scaled to -1 at the first block and +1 at the last."""
    b = np.asarray(blocks, dtype=float)
    return 2 * (b - b[0]) / (b[-1] - b[0]) - 1


def resampled_seasons(n_blocks: int, n_boot: int, seed: int = evt.SEED) -> np.ndarray:
    """(n_boot, n_blocks) season indices, shared by all regions of a variable."""
    return np.random.default_rng(seed).integers(0, n_blocks, (n_boot, n_blocks))


class TrendFit(NamedTuple):
    """Location a0 + a1 t and log-scale b0 + b1 t, on the scale of the data."""

    a: np.ndarray
    b: np.ndarray
    xi: float
    converged: bool


def fit_trend(y: np.ndarray, t: np.ndarray, model: str) -> TrendFit:
    """Independence-likelihood fit to blocks (n_blocks,) or (n_blocks, n_cells)."""
    y = y.reshape(y.shape[0], -1)
    z = np.repeat(np.column_stack([np.ones_like(t), t]), y.shape[1], axis=0)
    one = z[:, :1]
    f = evt.fit_gev_ml(y.ravel(), z, z if model == "location+scale" else one)
    b = f.log_scale_coef if model == "location+scale" else np.r_[f.log_scale_coef, 0.0]
    return TrendFit(f.loc_coef, b, f.xi, f.converged)


def _at(fit: TrendFit, time: float) -> tuple[float, float, float]:
    return fit.a @ [1.0, time], float(np.exp(fit.b @ [1.0, time])), fit.xi


def quantities(
    fit: TrendFit,
    var: BlockVariable,
    mean: np.ndarray,
    spread: np.ndarray,
    weights: np.ndarray,
) -> np.ndarray:
    """Reported quantities, in the order of `quantity_names(var)`.

    `mean`, `spread` and `weights` undo the standardisation of each cell; for a
    region series pass 0, 1 and 1.
    """
    first, last = _at(fit, -1.0), _at(fit, 1.0)
    z = [float(evt.return_level(PERIOD, *par)) for par in (first, last)]
    level = [var.sign * float(weights @ (mean + spread * v)) for v in z]
    out = [*level, level[1] - level[0], 1 - float(evt.gev_cdf(z[0], *last)), fit.xi]
    for limit in THRESHOLDS.get(var.name, ()):
        u = (var.sign * limit - mean) / spread
        p = [float(weights @ (1 - evt.gev_cdf(u, *par))) for par in (first, last)]
        out += [*p, p[1] - p[0]]
    return np.array(out)


def _one_sample(x, t, sub, weights, var) -> tuple[np.ndarray, np.ndarray, list]:
    """Quantities and success flag for each entry of FITS."""
    lm = evt.sample_lmoments(x)
    standard = (x[:, sub] - lm.l1[sub]) / lm.l2[sub]
    series = x @ weights
    unit = np.ones(1)
    values, good, fits = [], [], []
    for product, model in FITS:
        if product == "typical cell":
            f = fit_trend(standard, t, model)
            q = quantities(f, var, lm.l1, lm.l2, weights)
        else:
            f = fit_trend(series, t, model)
            q = quantities(f, var, np.zeros(1), unit, unit)
        ok = f.converged and bool(np.isfinite(q).all())
        values.append(q if ok else np.full_like(q, np.nan))
        good.append(ok)
        fits.append(f)
    return np.array(values), np.array(good), fits


class RegionTrend(NamedTuple):
    estimate: np.ndarray  # (fit, quantity)
    draws: np.ndarray  # (sample, fit, quantity), NaN where a fit failed
    failed: np.ndarray  # share of failed samples per fit
    residuals: np.ndarray  # (block, fitted cell), standard Gumbel, main model


def region_trend(
    x: np.ndarray,
    lat: np.ndarray,
    lon: np.ndarray,
    weights: np.ndarray,
    t: np.ndarray,
    seasons: np.ndarray,
    var: BlockVariable,
) -> RegionTrend:
    """All fits of one region. `x` holds its eligible cells on the fitted scale."""
    x = np.asarray(x, dtype=float)
    sub = evt.thin_cells(lat, lon, MAX_CELLS)
    estimate, _, fits = _one_sample(x, t, sub, weights, var)
    draws = np.empty((seasons.shape[0], *estimate.shape))
    good = np.empty((seasons.shape[0], len(FITS)), dtype=bool)
    for b, idx in enumerate(seasons):
        draws[b], good[b], _ = _one_sample(x[idx], t[idx], sub, weights, var)

    main = fits[0]
    lm = evt.sample_lmoments(x[:, sub])
    loc = (main.a[0] + main.a[1] * t)[:, None]
    scale = np.exp(main.b[0] + main.b[1] * t)[:, None]
    with np.errstate(divide="ignore"):
        cdf = evt.gev_cdf((x[:, sub] - lm.l1) / lm.l2, loc, scale, main.xi)
        residuals = -np.log(-np.log(cdf))
    return RegionTrend(estimate, draws, 1 - good.mean(axis=0), residuals)


def interval(draws: np.ndarray, level: float = 0.95) -> np.ndarray:
    """Percentile interval over axis 0, ignoring failed samples."""
    return np.nanquantile(draws, [(1 - level) / 2, (1 + level) / 2], axis=0)


__all__ = [
    "MAX_CELLS",
    "MAX_FAILED",
    "MODELS",
    "FITS",
    "QUANTITIES",
    "quantity_names",
    "season_time",
    "resampled_seasons",
    "TrendFit",
    "fit_trend",
    "quantities",
    "RegionTrend",
    "region_trend",
    "interval",
]
