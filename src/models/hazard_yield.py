"""
src/models/hazard_yield.py — the change in climate since 1961 in yield terms (Phase 06).

Design: PROJECT_LOG, Phase 06 Step 01 (design), §7c. The seasons of each region are
moved along the linear trend of each predictor, once to the level of 1961 and once
to that of 2023; the difference in expected log yield under a fitted yield model is
the result. For a linear model it equals coefficient times change.

What it is not: an effect caused by the change, or a forecast. It assumes that the
response to a season-to-season difference also holds for a lasting one, with no
adaptation.

Settled before the first run, beyond the design:

  * The averages over moved seasons allow models that are not linear. The main model
    gives the result; the model with piecewise water (C4) is the sensitivity,
    because Step 04 found the response to water to be one-sided.
  * Climate and yield seasons are drawn separately. Given the weather, the error of
    a yield coefficient does not depend on that of a climate trend.
  * A group figure is the mean over regions of the log effect, not weighted.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.models import season_bootstrap as sb
from src.models import yield_model as ym

SPAN: tuple[int, int] = (1961, 2023)
COMPONENTS: tuple[str, ...] = ("heat", "water", "together")


def moved_seasons(
    x: np.ndarray, years: np.ndarray, weights: np.ndarray, span: tuple[int, int] = SPAN
) -> tuple[np.ndarray, np.ndarray]:
    """(season, region) values with the linear trend held at each end of the span."""
    design = np.column_stack([np.ones(years.size), years - years.mean()])
    root = np.sqrt(weights)[:, None]
    line = np.linalg.lstsq(root * design, root * x, rcond=None)[0]
    rest = x - design @ line
    start, end = (rest + line[0] + line[1] * (y - years.mean()) for y in span)
    return start, end


def basis(values: dict[str, np.ndarray], predictors: tuple[str, ...]) -> np.ndarray:
    """(season, region, predictor), piecewise water terms formed from the index."""
    out = []
    for name in predictors:
        base, _, knot = name.partition("_over")
        v = values[base]
        out.append(np.clip(v - float(knot), 0, None) if knot else v)
    return np.stack(out, axis=-1)


def predictor_change(
    values: dict[str, np.ndarray],
    years: np.ndarray,
    predictors: tuple[str, ...],
    weights: np.ndarray | None = None,
    span: tuple[int, int] = SPAN,
) -> np.ndarray:
    """(region, predictor) mean change of each model term between the two climates."""
    w = np.ones(years.size) if weights is None else weights
    moved = {k: moved_seasons(v, years, w, span) for k, v in values.items()}
    start, end = (
        basis({k: v[i] for k, v in moved.items()}, predictors) for i in (0, 1)
    )
    return np.einsum("t,trp->rp", w / w.sum(), end - start)


def split_effect(
    change: np.ndarray, coefficients: np.ndarray, spec: ym.Spec
) -> np.ndarray:
    """(..., component) log effects: heat, water, together.

    change: (..., region, predictor); coefficients: (..., predictor).
    """
    part = change * coefficients[..., None, :]
    heat = np.array([p == spec.heat for p in spec.predictors])
    h, w = part[..., heat].sum(axis=-1), part[..., ~heat].sum(axis=-1)
    return np.stack([h, w, h + w], axis=-1)


def climate_values(
    features: pd.DataFrame, regions: list[str], first: int = 1962
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Series of the three climate variables, (season, region), and the seasons."""
    wide = {
        c: features[c].unstack("aagis_code")[regions].loc[first:]
        for c in (*ym.WATER, ym.HEAT)
    }
    years = wide[ym.HEAT].index.to_numpy()
    for name, w in wide.items():
        if w.isna().any().any() or not np.array_equal(w.index, years):
            raise ValueError(f"{name}: incomplete series")
    return {k: w.to_numpy(dtype=float) for k, w in wide.items()}, years


def translate(
    panel: pd.DataFrame,
    values: dict[str, np.ndarray],
    years: np.ndarray,
    spec: ym.Spec,
    n_draws: int = sb.N_DRAWS,
    seed: int = sb.SEED,
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Log effects (region, component) and their draws by kind of draw.

    The regions are those of `values`, in that order.
    """
    est = split_effect(
        predictor_change(values, years, spec.predictors),
        ym.fit(panel, spec).to_numpy(),
        spec,
    )
    draws = {}
    for name, block in sb.SCHEMES.items():
        coef = ym.bootstrap(panel, spec, sb.season_draws(n_draws, block, seed))
        climate = sb.season_draws(n_draws, block, seed + 1, years.size)
        change = np.array(
            [predictor_change(values, years, spec.predictors, c) for c in climate]
        )
        draws[name] = split_effect(change, coef, spec)
    return est, draws


__all__ = [
    "SPAN",
    "COMPONENTS",
    "moved_seasons",
    "basis",
    "predictor_change",
    "split_effect",
    "climate_values",
    "translate",
]
