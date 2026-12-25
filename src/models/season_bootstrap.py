"""
src/models/season_bootstrap.py — intervals that rest on seasons (Phase 06).

Design: PROJECT_LOG, Phase 06 Step 01 (design), §5. Regions share their weather,
so the independent unit is the season. Whole seasons are drawn with all their
regions and the model is fitted again on every draw, its region and trend terms
included. A second set of draws takes blocks of two consecutive seasons; a
statement uses the wider of the two intervals.

A draw is a count per season (how often it was drawn). A season drawn twice is
two clusters with the same data, so a least-squares fit to the draw is a fit with
the counts as weights.

`influence` gives the rows a with which a coefficient is a'(w·y). They do not
depend on y, so many outcomes can be fitted to one set of draws at once; that is
what makes the coverage check of §5 affordable.
"""

from __future__ import annotations

import numpy as np

SEED: int = 42
N_DRAWS: int = 1000
SEASONS: np.ndarray = np.arange(1989, 2024)
SCHEMES: dict[str, int] = {"season": 1, "block2": 2}  # seasons per block


def season_draws(
    n_draws: int = N_DRAWS,
    block: int = 1,
    seed: int = SEED,
    n_seasons: int = SEASONS.size,
) -> np.ndarray:
    """(draw, season) counts. Blocks wrap around, so every season is as likely."""
    rng = np.random.default_rng(seed)
    n_blocks = -(-n_seasons // block)
    start = rng.integers(0, n_seasons, (n_draws, n_blocks))
    pick = (start[..., None] + np.arange(block)) % n_seasons
    pick = pick.reshape(n_draws, -1)[:, :n_seasons]
    counts = np.zeros((n_draws, n_seasons))
    np.add.at(counts, (np.arange(n_draws)[:, None], pick), 1)
    return counts


def partial_out(nuisance: np.ndarray, x: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """Residuals of the columns of x from a weighted regression on `nuisance`.

    Least squares of minimum norm, so columns of `nuisance` that are empty in a
    draw (a season not drawn) do no harm.
    """
    root = np.sqrt(weights)[:, None]
    return x - nuisance @ np.linalg.lstsq(root * nuisance, root * x, rcond=None)[0]


def influence(resid: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """(coefficient, observation) rows a, from predictors already partialled out."""
    return np.linalg.solve(resid.T @ (weights[:, None] * resid), resid.T)


def coefficients(
    nuisance: np.ndarray, x: np.ndarray, y: np.ndarray, weights: np.ndarray
) -> np.ndarray:
    """Weighted least-squares coefficients of x; y may hold several outcomes."""
    a = influence(partial_out(nuisance, x, weights), weights)
    return a @ (weights * y.T).T


def fit_draws(
    nuisance: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    season: np.ndarray,
    counts: np.ndarray,
    base_weights: np.ndarray | None = None,
) -> np.ndarray:
    """(draw, coefficient) estimates for one outcome."""
    base = np.ones(y.size) if base_weights is None else base_weights
    return np.array([coefficients(nuisance, x, y, base * c[season]) for c in counts])


def percentile_interval(draws: np.ndarray, level: float = 0.95) -> np.ndarray:
    """(low, high) along the first axis."""
    return np.quantile(draws, [(1 - level) / 2, (1 + level) / 2], axis=0)


def wider(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Of two sets of (low, high), the wider one, element by element."""
    return np.where(np.diff(a, axis=0) >= np.diff(b, axis=0), a, b)


# ---------------------------------------------------------------------------
# Studentised intervals, for many outcomes at once
# ---------------------------------------------------------------------------


def _studentise(
    nuisance, x, y, season, weights, counts, target
) -> tuple[np.ndarray, np.ndarray]:
    """Estimate and season-clustered standard error of one coefficient per outcome.

    `counts` are the copies of each season in the draw, each a cluster of its own.
    Both results are linear in y before squaring, so the operators are formed once
    and applied to all outcomes together.
    """
    rx = partial_out(nuisance, x, weights)
    a = influence(rx, weights)
    copies = np.where(counts[season] > 0, counts[season], 1)
    member = (season == np.arange(counts.size)[:, None]).astype(float)
    # score of a season = sum of (influence of one copy) x residual
    score = member * (a[target] * weights / copies)
    # residual = y less its fit on the predictors and on the nuisance terms
    score = score - (score @ rx) @ (a * weights)
    root = np.sqrt(weights)
    score = score - (score @ nuisance) @ (
        np.linalg.pinv(root[:, None] * nuisance) * root
    )
    g = counts.sum()
    se = np.sqrt(g / (g - 1) * (counts @ (score @ y) ** 2))
    return (a[target] * weights) @ y, se


def intervals(
    nuisance: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    season: np.ndarray,
    counts: np.ndarray,
    target: int,
    base_weights: np.ndarray | None = None,
) -> dict[str, np.ndarray]:
    """Estimate, percentile and studentised 95% intervals of one coefficient.

    y is (observation, outcome). Keys: estimate (outcome,), percentile and
    studentised (2, outcome), draws (draw, outcome).
    """
    base = np.ones(len(y)) if base_weights is None else base_weights
    whole = np.ones(counts.shape[1])
    est, se = _studentise(nuisance, x, y, season, base, whole, target)
    draws, t = [], []
    for c in counts:
        b, s = _studentise(nuisance, x, y, season, base * c[season], c, target)
        draws.append(b)
        t.append((b - est) / s)
    draws = np.array(draws)
    q = percentile_interval(np.array(t))
    return {
        "estimate": est,
        "percentile": percentile_interval(draws),
        "studentised": np.stack([est - q[1] * se, est - q[0] * se]),
        "draws": draws,
    }


# ---------------------------------------------------------------------------
# Synthetic errors for the coverage check
# ---------------------------------------------------------------------------

ERROR_SCENARIOS: dict[str, str] = {
    "independent": "independent normal errors",
    "shared": "half of the variance common to all regions of a season",
    "skewed": "shared, with a heavy lower tail in both parts",
    "dry_noisier": "shared, spread growing as SPI-12 falls (doubled at −1.4)",
    "serial": "shared, the season part correlated 0.4 from one season to the next",
}
# The scenarios that decide between percentile and studentised intervals. Serial
# correlation is what the blocks are for and is reported, not decided on.
DECIDING: tuple[str, ...] = ("independent", "shared", "skewed", "dry_noisier")
MIN_COVERAGE: float = 0.93


def synthetic_errors(
    scenario: str,
    season: np.ndarray,
    n_seasons: int,
    dryness: np.ndarray,
    n_sets: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """(observation, set) errors. The scale is free: coverage does not depend on it."""

    def noise(size):
        if scenario == "skewed":
            # a gamma variable turned round: mean 0, variance 1, skewness -1.6
            return (1.5 - rng.gamma(1.5, 1.0, size)) / np.sqrt(1.5)
        return rng.standard_normal(size)

    own = noise((season.size, n_sets))
    if scenario == "independent":
        return own
    common = noise((n_seasons, n_sets))
    if scenario == "serial":
        for t in range(1, n_seasons):
            common[t] = 0.4 * common[t - 1] + np.sqrt(1 - 0.4**2) * common[t]
    e = np.sqrt(0.5) * common[season] + np.sqrt(0.5) * own
    if scenario == "dry_noisier":
        e = e * np.exp(-0.5 * dryness)[:, None]
    return e


__all__ = [
    "SEED",
    "N_DRAWS",
    "SEASONS",
    "SCHEMES",
    "ERROR_SCENARIOS",
    "DECIDING",
    "MIN_COVERAGE",
    "season_draws",
    "partial_out",
    "influence",
    "coefficients",
    "fit_draws",
    "percentile_interval",
    "wider",
    "intervals",
    "synthetic_errors",
]
