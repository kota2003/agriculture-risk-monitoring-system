"""
src/models/yield_results.py — reading the yield models by the rule set beforehand.

The rule is that of PROJECT_LOG, Phase 06 Step 01 (design), §10. It is written as
code so that it is applied as stated and not argued case by case.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
import pandas as pd

from src.models import season_bootstrap as sb
from src.models import yield_model as ym

MIN_NEGATIVE_CHECKS: int = 15
MIN_SHARE_UNDER_FLEXIBLE_WATER: float = 0.5
N_CHECKS: int = 18


def typical_departure(panel: pd.DataFrame, spec: ym.Spec) -> float:
    """Standard deviation of the heat variable around its regional trend.

    Used to put coefficients of different heat variables on one scale.
    """
    d = ym.design(panel, spec._replace(effects="trend", weights=None))
    j = spec.predictors.index(spec.heat)
    r = sb.partial_out(d.nuisance, d.x[:, [j]], np.ones(d.y.size))
    return float(r.std())


def percent_effect(
    coefficient, step: float, outcome: str, mean_yield: float
) -> np.ndarray:
    """Difference in yield, in per cent, for `step` units of the heat variable.

    For models of the logarithm (and the Poisson model, whose mean is log-linear)
    it is relative to the same season without the step; for a model in t/ha it is
    relative to the mean yield.
    """
    b = np.asarray(coefficient, dtype=float) * step
    return 100 * (b / mean_yield if outcome == "t_ha" else np.expm1(b))


class Verdict(NamedTuple):
    verdict: str
    conditions: dict[str, bool]
    negative_checks: int


def primary_rule(
    interval: tuple[float, float],
    estimate: float,
    checks: dict[str, float],
    placebo_interval: tuple[float, float],
) -> Verdict:
    """Is "heat lowers yield at given water" supported?

    `checks` maps C1–C18 to the largest heat coefficient obtained in the check
    (the only one for most; the largest over the refits for C16–C18), so a check
    counts as negative when all its estimates are.
    """
    if set(checks) != {f"C{i}" for i in range(1, N_CHECKS + 1)}:
        raise ValueError("all 18 checks are needed")
    negative = sum(v < 0 for v in checks.values())
    c = {
        "a_interval_below_zero": interval[1] < 0,
        "b_negative_with_season_effects": checks["C1"] < 0,
        "c_half_kept_under_flexible_water": estimate < 0
        and checks["C4"] <= MIN_SHARE_UNDER_FLEXIBLE_WATER * estimate,
        "d_negative_in_15_of_18": negative >= MIN_NEGATIVE_CHECKS,
        "e_placebo_includes_zero": placebo_interval[0] <= 0 <= placebo_interval[1],
    }
    if not c["e_placebo_includes_zero"]:
        verdict = "no statement: placebo failed"
    elif all(c.values()):
        verdict = "supported"
    elif (
        c["b_negative_with_season_effects"]
        and c["c_half_kept_under_flexible_water"]
        and not c["a_interval_below_zero"]
    ):
        verdict = "direction only"
    else:
        verdict = "not demonstrated"
    return Verdict(verdict, {k: bool(v) for k, v in c.items()}, int(negative))


def season_error(panel: pd.DataFrame, spec: ym.Spec) -> pd.Series:
    """Mean squared error of the regions of each season, predicted when left out."""
    e = ym.predict_left_out(panel, spec) ** 2
    return e.groupby(panel["season_year"]).mean()


__all__ = [
    "MIN_NEGATIVE_CHECKS",
    "MIN_SHARE_UNDER_FLEXIBLE_WATER",
    "typical_departure",
    "percent_effect",
    "Verdict",
    "primary_rule",
    "season_error",
]
