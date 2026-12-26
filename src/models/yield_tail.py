"""
src/models/yield_tail.py — poor seasons, interaction and shape (Phase 06, Step 04).

Design: PROJECT_LOG, Phase 06 Step 01 (design), §7a. Intervals and p-values rest on
the same draws of whole seasons as the main model.

Settled here, before the first run, beyond the design:

  * Quantile regression is fitted to yield and predictors after removal of the
    region intercepts and trends, with one common intercept; the removal is
    repeated in every draw.
  * A p-value from the draws is twice the smaller share of draws on either side of
    zero; the larger of the values from the two kinds of draws is used.
  * The interaction is the product of hot days and SPI-12, each less its regional
    mean over the sample.
  * A poor season is judged on log yield, after removal of the region intercept and
    trend; the labels are fixed once and not drawn again.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import linprog

from src.models import season_bootstrap as sb
from src.models import yield_model as ym

QUANTILES: tuple[float, ...] = (0.1, 0.25, 0.5, 0.75, 0.9)
POOR_SHARE: float = 0.20
INTERACTION: str = "heat_x_spi12"


# ---------------------------------------------------------------------------
# Quantile regression
# ---------------------------------------------------------------------------


def quantile_fit(
    x: np.ndarray, y: np.ndarray, tau: float, weights: np.ndarray
) -> np.ndarray:
    """Weighted quantile regression, solved exactly as a linear programme.

    The dual is used: it has one bounded variable per observation and one
    constraint per coefficient, and the coefficients are its multipliers.
    """
    used = weights > 0
    w = weights[used]
    out = linprog(
        -y[used],
        A_eq=x[used].T,
        b_eq=np.zeros(x.shape[1]),
        bounds=np.column_stack([-(1 - tau) * w, tau * w]),
        method="highs",
    )
    if out.status != 0:
        raise RuntimeError(f"quantile regression failed: {out.message}")
    return -out.eqlin.marginals


def quantile_coefficients(
    d: ym.Design, weights: np.ndarray, quantiles: tuple[float, ...] = QUANTILES
) -> np.ndarray:
    """(quantile, predictor) coefficients after removal of the nuisance terms."""
    r = sb.partial_out(d.nuisance, np.column_stack([d.x, d.y]), weights)
    x = np.column_stack([np.ones(len(r)), r[:, :-1]])
    return np.array([quantile_fit(x, r[:, -1], q, weights)[1:] for q in quantiles])


def quantile_draws(
    d: ym.Design, counts: np.ndarray, quantiles: tuple[float, ...] = QUANTILES
) -> np.ndarray:
    """(draw, quantile, predictor)."""
    return np.array(
        [quantile_coefficients(d, d.weights * c[d.season], quantiles) for c in counts]
    )


# ---------------------------------------------------------------------------
# Probability of a poor season
# ---------------------------------------------------------------------------


def poor_seasons(d: ym.Design, region: np.ndarray) -> np.ndarray:
    """1 where the detrended outcome is at or below the region's 20th percentile."""
    r = sb.partial_out(d.nuisance, d.y[:, None], np.ones(d.y.size))[:, 0]
    level = pd.Series(r).groupby(region).transform(lambda v: v.quantile(POOR_SHARE))
    return (r <= level.to_numpy() + 1e-12).astype(float)


def logistic_fit(
    x: np.ndarray, y: np.ndarray, weights: np.ndarray, max_iter: int = 60
) -> np.ndarray:
    """Weighted logistic regression by Newton's method; x includes an intercept."""
    b = np.zeros(x.shape[1])
    for _ in range(max_iter):
        p = 1 / (1 + np.exp(-np.clip(x @ b, -30, 30)))
        step = np.linalg.solve(
            x.T @ ((weights * p * (1 - p))[:, None] * x), x.T @ (weights * (y - p))
        )
        b = b + step * min(1.0, 5 / max(np.abs(step).max(), 1e-12))
        if np.abs(step).max() < 1e-8:
            return b
    raise RuntimeError("logistic regression did not converge")


# ---------------------------------------------------------------------------
# Panel columns
# ---------------------------------------------------------------------------


def add_interaction(panel: pd.DataFrame) -> pd.DataFrame:
    """Adds the product of hot days and SPI-12, each less its regional mean."""
    by = panel.groupby("aagis_code")
    parts = [panel[c] - by[c].transform("mean") for c in (ym.HEAT, "spi12_oct")]
    return panel.assign(**{INTERACTION: parts[0] * parts[1]})


def add_bands(panel: pd.DataFrame, warm_days: pd.DataFrame) -> pd.DataFrame:
    """Adds days in 2 °C bands from the table of days above each threshold."""
    key = ["aagis_code", "season_year"]
    bands = pd.concat([warm_days[key], ym.warm_day_bands(warm_days)], axis=1)
    out = panel.merge(bands, on=key, how="left", validate="1:1")
    if out[bands.columns.drop(key)].isna().any().any():
        raise ValueError("region-seasons without warm-day counts")
    return out


# ---------------------------------------------------------------------------
# Inference from the draws
# ---------------------------------------------------------------------------


def p_from_draws(draws: np.ndarray) -> float:
    """Two-sided p-value of zero from the draws of one quantity."""
    n = draws.size
    low, high = (draws <= 0).sum(), (draws >= 0).sum()
    return float(min(1.0, 2 * (1 + min(low, high)) / (1 + n)))


def holm(p: dict[str, float]) -> dict[str, float]:
    """Holm-adjusted p-values."""
    out, running = {}, 0.0
    for i, k in enumerate(sorted(p, key=p.get)):
        running = max(running, min(1.0, (len(p) - i) * p[k]))
        out[k] = running
    return {k: out[k] for k in p}


def summary(estimate, draws: dict[str, np.ndarray]) -> dict[str, float]:
    """Estimate, the wider interval and the larger p-value for one quantity."""
    low, high = sb.wider(*(sb.percentile_interval(v)[:, None] for v in draws.values()))[
        :, 0
    ]
    p = max(p_from_draws(v) for v in draws.values())
    return {"estimate": float(estimate), "low": low, "high": high, "p": p}


__all__ = [
    "QUANTILES",
    "POOR_SHARE",
    "INTERACTION",
    "quantile_fit",
    "quantile_coefficients",
    "quantile_draws",
    "poor_seasons",
    "logistic_fit",
    "add_interaction",
    "add_bands",
    "p_from_draws",
    "holm",
    "summary",
]
