"""
src/models/regional_effects.py — effects region by region, partly pooled (Phase 06, s05).

Design: PROJECT_LOG, Phase 06 Step 01 (design), §7b. The main model is fitted to each
region by itself. Each coefficient is then drawn towards the mean of the regions,
the more so the less precise it is (random-effects weights, DerSimonian–Laird). The
whole procedure is repeated on every draw of seasons, so that the intervals carry
the weather the regions share.

Do the regions differ? The design named the interval of the between-region standard
deviation. That interval is not usable: resampling adds sampling noise to every
regional estimate, which reads as difference between regions, so the interval tends
to exclude zero also when all regions respond alike (shown in the tests). Settled
before the first run: Cochran's Q is compared with its distribution when all regions
share one coefficient. That distribution comes from the model with common
coefficients, whose residuals keep their size and get one random sign per season
for all regions together.

The intervals of the regional effects follow the design. On synthetic data with 18
regions they contained the true effect in 91% to 96% of cases; holding the spread
between regions at its estimate gave narrower intervals and as little as 82%.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
import pandas as pd

from src.models import season_bootstrap as sb
from src.models import yield_model as ym


class Regions(NamedTuple):
    codes: np.ndarray
    x: list[np.ndarray]  # intercept, trend, predictors
    y: list[np.ndarray]
    season: list[np.ndarray]


def split(panel: pd.DataFrame, spec: ym.Spec = ym.MAIN) -> Regions:
    """One small design per region."""
    codes = np.sort(panel["aagis_code"].unique())
    xs, ys, seasons = [], [], []
    for c in codes:
        d = ym.design(panel[panel["aagis_code"] == c], spec)
        xs.append(np.hstack([d.nuisance, d.x]))
        ys.append(d.y)
        seasons.append(d.season)
    return Regions(codes, xs, ys, seasons)


def region_fits(
    r: Regions, counts: np.ndarray | None = None, y: list[np.ndarray] | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """(region, predictor) coefficients and variances, by ordinary least squares.

    A coefficient that a draw cannot determine (no hot day in any season drawn) gets
    an infinite variance and so no weight.
    """
    b_all, v_all = [], []
    for x, y_r, s in zip(r.x, r.y if y is None else y, r.season):
        w = np.ones(y_r.size) if counts is None else counts[s]
        scale = np.sqrt((w[:, None] * x**2).sum(axis=0))
        known = scale > 1e-9
        xs = x[:, known] / scale[known]
        gram = xs.T @ (w[:, None] * xs)
        inverse = np.linalg.pinv(gram, rcond=1e-9, hermitian=True)
        b = inverse @ (xs.T @ (w * y_r))
        e = y_r - xs @ b
        s2 = (w @ e**2) / max(w.sum() - x.shape[1], 1)
        # a direction the draw cannot determine shows as a loss of the identity
        determined = np.abs(np.diag(inverse @ gram) - 1) < 1e-6
        coef, var = np.zeros(x.shape[1]), np.full(x.shape[1], np.inf)
        found = np.flatnonzero(known)
        coef[found] = np.where(determined, b / scale[known], 0.0)
        var[found] = np.where(
            determined, s2 * np.diag(inverse) / scale[known] ** 2, np.inf
        )
        b_all.append(coef[2:])
        v_all.append(var[2:])
    return np.array(b_all), np.maximum(np.array(v_all), 1e-12)


def pool(b: np.ndarray, v: np.ndarray) -> dict[str, np.ndarray]:
    """Random-effects pooling of each column of (region, predictor) estimates."""
    w = 1 / v
    mean_fixed = (w * b).sum(axis=0) / w.sum(axis=0)
    q = (w * (b - mean_fixed) ** 2).sum(axis=0)
    k = (w > 0).sum(axis=0)
    spread = w.sum(axis=0) - (w**2).sum(axis=0) / w.sum(axis=0)
    tau2 = np.maximum((q - (k - 1)) / spread, 0)
    wr = np.where(np.isfinite(v), 1 / (np.where(np.isfinite(v), v, 1) + tau2), 0)
    mean = (wr * b).sum(axis=0) / wr.sum(axis=0)
    keep = np.where(np.isfinite(v), tau2 / (tau2 + np.where(np.isfinite(v), v, 1)), 0)
    return {
        "mean": mean,
        "tau": np.sqrt(tau2),
        "q": q,
        "weight_on_own": keep,
        "pooled": mean + keep * (b - mean),
    }


def pooled_draws(r: Regions, counts: np.ndarray) -> dict[str, np.ndarray]:
    """The whole procedure on every draw; first axis: draw."""
    found = [pool(*region_fits(r, c)) for c in counts]
    return {k: np.array([f[k] for f in found]) for k in ("mean", "tau", "pooled")}


def q_reference(
    panel: pd.DataFrame,
    r: Regions,
    spec: ym.Spec = ym.MAIN,
    n_draws: int = sb.N_DRAWS,
    seed: int = sb.SEED,
) -> np.ndarray:
    """(draw, predictor) Cochran's Q when every region has the same coefficients."""
    d = ym.design(panel, spec)
    full = np.hstack([d.nuisance, d.x])
    fitted = full @ np.linalg.lstsq(full, d.y, rcond=None)[0]
    code = panel["aagis_code"].to_numpy()[d.rows]
    where = [np.flatnonzero(code == c) for c in r.codes]
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n_draws):
        sign = rng.choice([-1.0, 1.0], sb.SEASONS.size)
        y = fitted + sign[d.season] * (d.y - fitted)
        out.append(pool(*region_fits(r, y=[y[i] for i in where]))["q"])
    return np.array(out)


__all__ = [
    "Regions",
    "split",
    "region_fits",
    "pool",
    "pooled_draws",
    "q_reference",
]
