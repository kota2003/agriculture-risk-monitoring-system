"""
src/models/yield_model.py — climate–yield models at region level (Phase 06).

Design of record: PROJECT_LOG, Phase 06 Step 01 (design). This module holds what
is fixed there: the sample, the main model, its alternatives, the placebo and the
prediction of seasons left out. Intervals are in `season_bootstrap.py`.

Main model, for region r and growing season t:

    log(yield) = a_r + b_r·t + β₁·SPI-12(Oct) + β₂·SPI-3(Oct) + β₃·hot days + error

Every function takes the panel as an argument and uses its columns only, so the
same code can be run on yields and predictors aggregated to another unit.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
import pandas as pd

from src.models import season_bootstrap as sb
from src.paths import DATA_PROCESSED
from src.processing.feature_panel import (
    REGION_MAPPING_CSV,
    join_features,
    load_region_season_features,
    load_yield_panel,
)

MIN_SEASONS: int = 20
MAIN_ZONE: str = "Wheat Sheep"
HEAT: str = "hot_days_gt30_sep_oct"
WATER: tuple[str, ...] = ("spi12_oct", "spi3_oct")
KNOTS: tuple[float, ...] = (-1.0, 0.0)
BAND_THRESHOLDS: tuple[int, ...] = (24, 26, 28, 30, 32, 34)
BANDS_PARQUET = (
    DATA_PROCESSED / "indicators" / "flowering_stress" / "warm_days_region.parquet"
)

# ---------------------------------------------------------------------------
# Panel
# ---------------------------------------------------------------------------


def piecewise(x: pd.Series, knots: tuple[float, ...] = KNOTS) -> pd.DataFrame:
    """x and its excess over each knot: a line whose slope changes at the knots."""
    out = {f"{x.name}": x}
    out |= {f"{x.name}_over{k:g}": (x - k).clip(lower=0) for k in knots}
    return pd.DataFrame(out)


def warm_day_bands(counts: pd.DataFrame) -> pd.DataFrame:
    """Days in 2 °C bands from the days above each threshold (columns warm_gt24 …)."""
    names = [f"warm_gt{t}" for t in BAND_THRESHOLDS]
    out = {}
    for t, a, b in zip(BAND_THRESHOLDS, names, names[1:] + [None]):
        label = f"band_{t}_{t + 2}" if b else f"band_{t}_up"
        out[label] = counts[a] - counts[b] if b else counts[a]
    return pd.DataFrame(out)


def add_predictors(features: pd.DataFrame) -> pd.DataFrame:
    """Lagged, lead and piecewise columns, from a (region, season) indexed table."""
    f = features.sort_index()
    wide = {c: f[c].unstack("aagis_code") for c in (*WATER, HEAT)}

    def shifted(name, by):
        # value of season t + by, set beside season t
        w = wide[name]
        w = w.reindex(range(w.index.min(), w.index.max() + 1))
        return w.shift(-by).unstack().reindex(f.index)

    parts = [f]
    parts += [shifted(c, 1).rename(f"lead_{c}") for c in wide]
    parts += [shifted("spi12_oct", -1).rename("lag_spi12_oct")]
    parts += [piecewise(f[c]).drop(columns=c) for c in WATER]
    return pd.concat(parts, axis=1)


def build_panel(
    yields: pd.DataFrame, features: pd.DataFrame, min_seasons: int = MIN_SEASONS
) -> pd.DataFrame:
    """Join, keep the regions with enough seasons and add the outcome columns.

    `yields` needs aagis_code, season_year, yield_t_ha and production_rse. Zero
    yields stay in the panel; their logarithm is missing, which leaves them out
    of the log models only.
    """
    p = join_features(yields, add_predictors(features))
    n = p.groupby("aagis_code")["yield_t_ha"].transform("count")
    p = p[n >= min_seasons].sort_values(["aagis_code", "season_year"])
    p = p.reset_index(drop=True)
    with np.errstate(divide="ignore"):
        logs = np.log(p["yield_t_ha"].to_numpy(dtype=float))
    p["log_yield"] = np.where(np.isfinite(logs), logs, np.nan)
    by = p.groupby("aagis_code")
    p["rse_weight"] = 1 / by["production_rse"].transform("median") ** 2
    p["heat_standardised"] = (p[HEAT] - by[HEAT].transform("mean")) / by[
        HEAT
    ].transform("std")
    return p


def load_panel(crop: str, sample: str = "main") -> pd.DataFrame:
    """The panel of one crop; `sample` is main (wheat–sheep zone) or all."""
    y = load_yield_panel(crop, adequate_only=False)
    zone = pd.read_csv(REGION_MAPPING_CSV, dtype={"aagis_code": str})
    y = y.merge(zone[["aagis_code", "zone"]], on="aagis_code", validate="m:1")
    if sample == "main":
        y = y[y["zone"] == MAIN_ZONE]
    elif sample != "all":
        raise ValueError(f"unknown sample {sample!r}")
    return build_panel(y, load_region_season_features())


# ---------------------------------------------------------------------------
# Specifications
# ---------------------------------------------------------------------------


class Spec(NamedTuple):
    """One model. `heat` names the coefficient read from it (empty if none)."""

    label: str
    predictors: tuple[str, ...]
    heat: str = HEAT
    outcome: str = "log_yield"
    effects: str = "trend"  # trend, quadratic, season, season_trend
    sample: str = "main"
    weights: str | None = None
    family: str = "linear"  # linear, poisson


MAIN = Spec("M1", (*WATER, HEAT))
NO_HEAT = Spec("M0", WATER, heat="")
PIECEWISE_WATER = tuple(f"{c}{s}" for c in WATER for s in ("", "_over-1", "_over0"))

CHECKS: dict[str, Spec] = {
    "C1": MAIN._replace(label="Region and season effects", effects="season"),
    "C2": MAIN._replace(
        label="Region and season effects, region trends", effects="season_trend"
    ),
    "C3": MAIN._replace(label="Quadratic region trends", effects="quadratic"),
    "C4": MAIN._replace(
        label="Water piecewise linear", predictors=(*PIECEWISE_WATER, HEAT)
    ),
    "C5": MAIN._replace(label="Yield in t/ha", outcome="yield_t_ha"),
    "C6": MAIN._replace(
        label="Poisson pseudo-likelihood", outcome="yield_t_ha", family="poisson"
    ),
    "C7": MAIN._replace(label="All broadacre regions", sample="all"),
    "C8": MAIN._replace(label="Weights by survey error", weights="rse_weight"),
    "C9": MAIN._replace(
        label="SPEI-3 September for SPI-3", predictors=("spi12_oct", "spei3_sep", HEAT)
    ),
    "C10": MAIN._replace(
        label="Annual rainfall for SPI-12", predictors=("ann_rain", "spi3_oct", HEAT)
    ),
    "C11": MAIN._replace(
        label="Days above 32 °C",
        predictors=(*WATER, "hot_days_gt32_sep_oct"),
        heat="hot_days_gt32_sep_oct",
    ),
    "C12": MAIN._replace(
        label="Days above 34 °C",
        predictors=(*WATER, "hot_days_gt34_sep_oct"),
        heat="hot_days_gt34_sep_oct",
    ),
    "C13": MAIN._replace(
        label="Season mean temperature added", predictors=(*WATER, "gdd_apr_oct", HEAT)
    ),
    "C14": MAIN._replace(
        label="SPI-12 of the season before added",
        predictors=(*WATER, "lag_spi12_oct", HEAT),
    ),
    "C15": MAIN._replace(
        label="Hot days standardised by region",
        predictors=(*WATER, "heat_standardised"),
        heat="heat_standardised",
    ),
}
# C16 (each region left out), C17 (each season left out) and C18 (halves of the
# record) refit MAIN on parts of the panel: `leave_out_estimates`, `half_estimates`.

PLACEBO = Spec(
    "Weather of the following season",
    tuple(f"lead_{c}" for c in (*WATER, HEAT)),
    heat=f"lead_{HEAT}",
)
PREDICTION: dict[str, Spec] = {
    "trend": Spec("Trend only", (), heat=""),
    "rain": Spec("Annual rainfall", ("ann_rain",), heat=""),
    "M0": NO_HEAT,
    "M1": MAIN,
}


# ---------------------------------------------------------------------------
# Design matrices and fits
# ---------------------------------------------------------------------------


class Design(NamedTuple):
    y: np.ndarray
    x: np.ndarray  # predictors, in the order of the specification
    nuisance: np.ndarray  # region, trend and season terms
    season: np.ndarray  # index into season_bootstrap.SEASONS
    weights: np.ndarray
    rows: np.ndarray  # positions in the panel


def nuisance_terms(region: np.ndarray, year: np.ndarray, effects: str) -> np.ndarray:
    """Indicator, trend and season columns. Redundant columns are allowed."""
    t = (year - sb.SEASONS.mean()) / 10
    r = (region[:, None] == np.unique(region)).astype(float)
    s = (year[:, None] == np.unique(year)).astype(float)
    parts = {
        "trend": (r, r * t[:, None]),
        "quadratic": (r, r * t[:, None], r * t[:, None] ** 2),
        "season": (r, s),
        "season_trend": (r, s, r * t[:, None]),
    }
    if effects not in parts:
        raise ValueError(f"unknown effects {effects!r}")
    return np.hstack(parts[effects])


def design(panel: pd.DataFrame, spec: Spec) -> Design:
    """Matrices of one specification; rows with a missing value are left out."""
    need = [spec.outcome, *spec.predictors]
    rows = np.flatnonzero(panel[need].notna().all(axis=1))
    d = panel.iloc[rows]
    year = d["season_year"].to_numpy(dtype=int)
    w = np.ones(len(d)) if spec.weights is None else d[spec.weights].to_numpy(float)
    return Design(
        y=d[spec.outcome].to_numpy(dtype=float),
        x=d[list(spec.predictors)].to_numpy(dtype=float),
        nuisance=nuisance_terms(d["aagis_code"].to_numpy(), year, spec.effects),
        season=year - int(sb.SEASONS[0]),
        weights=w / w.mean(),
        rows=rows,
    )


def poisson_coefficients(
    nuisance: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    weights: np.ndarray,
    max_iter: int = 100,
    tol: float = 1e-9,
) -> np.ndarray:
    """Poisson pseudo-likelihood for a log-linear mean, by reweighted least squares."""
    full = np.hstack([nuisance, x])
    used = weights > 0
    full_u, y_u, w_u = full[used], y[used], weights[used]
    mu = (y_u + np.average(y_u, weights=w_u)) / 2
    eta, last = np.log(mu), np.inf
    for _ in range(max_iter):
        z = eta + (y_u - mu) / mu
        root = np.sqrt(w_u * mu)
        b = np.linalg.lstsq(root[:, None] * full_u, root * z, rcond=None)[0]
        eta = np.clip(full_u @ b, -30, 30)
        mu = np.exp(eta)
        objective = np.sum(w_u * (mu - y_u * eta))
        if abs(last - objective) <= tol * (1 + abs(objective)):
            return b[nuisance.shape[1] :]
        last = objective
    raise RuntimeError("Poisson fit did not converge")


def fit(panel: pd.DataFrame, spec: Spec) -> pd.Series:
    """Coefficients of the predictors."""
    d = design(panel, spec)
    solve = poisson_coefficients if spec.family == "poisson" else sb.coefficients
    return pd.Series(solve(d.nuisance, d.x, d.y, d.weights), index=spec.predictors)


def bootstrap(panel: pd.DataFrame, spec: Spec, counts: np.ndarray) -> np.ndarray:
    """(draw, predictor) coefficients over draws of whole seasons."""
    d = design(panel, spec)
    if spec.family == "linear":
        return sb.fit_draws(d.nuisance, d.x, d.y, d.season, counts, d.weights)
    return np.array(
        [
            poisson_coefficients(d.nuisance, d.x, d.y, d.weights * c[d.season])
            for c in counts
        ]
    )


# ---------------------------------------------------------------------------
# Parts of the record
# ---------------------------------------------------------------------------


def leave_out_estimates(panel: pd.DataFrame, spec: Spec, unit: str) -> pd.Series:
    """Heat coefficient with each value of `unit` left out in turn (C16, C17)."""
    return pd.Series(
        {v: fit(panel[panel[unit] != v], spec)[spec.heat] for v in panel[unit].unique()}
    )


def half_estimates(panel: pd.DataFrame, spec: Spec) -> pd.Series:
    """Heat coefficient in the first and the second half of the seasons (C18)."""
    seasons = np.sort(panel["season_year"].unique())
    first = panel["season_year"].isin(seasons[: (seasons.size + 1) // 2])
    return pd.Series(
        {
            "first": fit(panel[first], spec)[spec.heat],
            "second": fit(panel[~first], spec)[spec.heat],
        }
    )


def predict_left_out(panel: pd.DataFrame, spec: Spec) -> pd.Series:
    """Prediction error of each observation from a fit without its season.

    Region intercepts and trends come from the other seasons. Season effects
    cannot be predicted, so only region terms are allowed.
    """
    if spec.effects not in ("trend", "quadratic") or spec.family != "linear":
        raise ValueError("needs a linear model with region terms only")
    d = design(panel, spec)
    full = np.hstack([d.nuisance, d.x])
    out = np.full(len(panel), np.nan)
    for s in np.unique(d.season):
        test = d.season == s
        root = np.sqrt(d.weights[~test])[:, None]
        b = np.linalg.lstsq(root * full[~test], root[:, 0] * d.y[~test], rcond=None)[0]
        out[d.rows[test]] = d.y[test] - full[test] @ b
    return pd.Series(out, index=panel.index, name=spec.label)


def sign_flip_p(differences: np.ndarray, n: int = 20_000, seed: int = sb.SEED) -> float:
    """Two-sided p-value of a mean of zero, by random signs of the differences."""
    d = np.asarray(differences, dtype=float)
    signs = np.random.default_rng(seed).choice([-1.0, 1.0], (n, d.size))
    reached = np.abs(signs @ d) >= abs(d.sum()) - 1e-12
    return float((1 + reached.sum()) / (1 + n))


__all__ = [
    "MIN_SEASONS",
    "MAIN_ZONE",
    "HEAT",
    "WATER",
    "KNOTS",
    "BAND_THRESHOLDS",
    "BANDS_PARQUET",
    "piecewise",
    "warm_day_bands",
    "add_predictors",
    "build_panel",
    "load_panel",
    "Spec",
    "MAIN",
    "NO_HEAT",
    "CHECKS",
    "PLACEBO",
    "PREDICTION",
    "Design",
    "nuisance_terms",
    "design",
    "poisson_coefficients",
    "fit",
    "bootstrap",
    "leave_out_estimates",
    "half_estimates",
    "predict_left_out",
    "sign_flip_p",
]
