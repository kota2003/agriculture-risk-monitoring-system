"""
src/models/evt.py — extreme value estimators for Phase 05 (Pillar 2).

The design (PROJECT_LOG, Phase 05 Step 01) needs two things that a
single-series interface does not provide: GEV fits vectorised over ~28,600
grid cells, and a likelihood pooled over the cells of a region. Both are
implemented here on numpy and scipy.

Conventions:
  * Data arrays are (n_blocks, ...) with blocks on axis 0. NaN marks a missing
    block; every estimator uses the finite blocks of each cell.
  * All variables are fitted as block MAXIMA. Minima are negated by the caller.
  * The shape is xi (positive = heavy upper tail, negative = bounded above).
    Hosking's k and the `c` of scipy.stats.genextreme are both equal to -xi.

Contents:
  sample_lmoments, gev_from_lmoments      L-moment estimation (Hosking 1990)
  gev_quantile, gev_cdf, return_level, return_period
  ppcc, ppcc_critical_values              goodness of fit
  thin_cells, shape_homogeneity           is one shape per region tenable?
  gev_nll, fit_gev_ml                     likelihood with covariates
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
from scipy import optimize, stats
from scipy.special import gammaln, ndtr

SEED: int = 42
_XI_ZERO: float = 1e-5  # |xi| below this uses the Gumbel limit
XI_MIN: float = -1.0  # the GEV likelihood is unbounded below this shape

# ---------------------------------------------------------------------------
# L-moments
# ---------------------------------------------------------------------------


class LMoments(NamedTuple):
    l1: np.ndarray  # mean
    l2: np.ndarray  # L-scale
    t3: np.ndarray  # L-skewness
    n: np.ndarray  # finite blocks used


def sample_lmoments(x: np.ndarray) -> LMoments:
    """Unbiased sample L-moments along axis 0, ignoring NaN.

    Cells with fewer than three finite blocks return NaN. L-skewness is NaN
    where the L-scale is zero (a constant series).
    """
    xs = np.sort(np.asarray(x, dtype=float), axis=0)  # NaN sorts last
    n = np.isfinite(xs).sum(axis=0)
    j = np.arange(1, xs.shape[0] + 1, dtype=float).reshape((-1,) + (1,) * (xs.ndim - 1))
    with np.errstate(divide="ignore", invalid="ignore"):
        b0 = np.nansum(xs, axis=0) / n
        b1 = np.nansum(xs * (j - 1) / (n - 1.0), axis=0) / n
        b2 = np.nansum(xs * (j - 1) * (j - 2) / ((n - 1.0) * (n - 2.0)), axis=0) / n
        l2 = 2 * b1 - b0
        l3 = 6 * b2 - 6 * b1 + b0
        l2 = np.where(l2 > 1e-10 * (1 + np.abs(b0)), l2, 0.0)
        t3 = np.where(l2 > 0, l3 / l2, np.nan)
    ok = n >= 3
    return LMoments(
        np.where(ok, b0, np.nan), np.where(ok, l2, np.nan), np.where(ok, t3, np.nan), n
    )


def _t3_of_xi(xi: np.ndarray) -> np.ndarray:
    """L-skewness of the GEV as a function of xi (xi < 1)."""
    k = -np.asarray(xi, dtype=float)
    k = np.where(np.abs(k) < 1e-9, 1e-9, k)
    return 2 * np.expm1(-k * np.log(3)) / np.expm1(-k * np.log(2)) - 3


_XI_TABLE = np.linspace(-3.0, 0.99, 20001)
_T3_TABLE = _t3_of_xi(_XI_TABLE)  # strictly increasing in xi


def xi_from_t3(t3: np.ndarray) -> np.ndarray:
    """GEV shape from L-skewness, by inverting the exact relation numerically.

    Values outside the tabulated range (xi in [-3, 0.99]) are clamped to it.
    """
    t3 = np.asarray(t3, dtype=float)
    return np.where(np.isfinite(t3), np.interp(t3, _T3_TABLE, _XI_TABLE), np.nan)


def gev_from_lmoments(
    l1: np.ndarray, l2: np.ndarray, xi: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """GEV (location, scale) from the first two L-moments and a given shape.

    Pass `xi_from_t3(t3)` for a cell-wise fit, or one regional shape for a
    pooled fit.
    """
    k = -np.asarray(xi, dtype=float)
    small = np.abs(k) < _XI_ZERO
    ks = np.where(small, 1.0, k)
    g = np.exp(gammaln(1 + ks))
    scale = np.where(small, l2 / np.log(2), l2 * ks / (-np.expm1(-ks * np.log(2)) * g))
    loc = np.where(small, l1 - np.euler_gamma * scale, l1 - scale * (1 - g) / ks)
    return loc, scale


# ---------------------------------------------------------------------------
# Distribution functions
# ---------------------------------------------------------------------------


def gev_quantile(p, loc, scale, xi) -> np.ndarray:
    """Value with non-exceedance probability p."""
    y = -np.log(np.asarray(p, dtype=float))  # reduced variate, > 0
    xi = np.asarray(xi, dtype=float)
    small = np.abs(xi) < _XI_ZERO
    xs = np.where(small, 1.0, xi)
    with np.errstate(over="ignore"):
        z = np.where(small, -np.log(y), np.expm1(-xs * np.log(y)) / xs)
    return loc + scale * z


def gev_cdf(x, loc, scale, xi) -> np.ndarray:
    """Non-exceedance probability of x."""
    z = (np.asarray(x, dtype=float) - loc) / scale
    xi = np.asarray(xi, dtype=float)
    small = np.abs(xi) < _XI_ZERO
    xs = np.where(small, 1.0, xi)
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        t = np.maximum(1 + xs * z, 0.0)
        s = np.where(small, np.exp(-z), t ** (-1 / xs))
    return np.exp(-s)


def return_level(period, loc, scale, xi) -> np.ndarray:
    """Level exceeded on average once every `period` blocks."""
    return gev_quantile(1 - 1 / np.asarray(period, dtype=float), loc, scale, xi)


def return_period(x, loc, scale, xi) -> np.ndarray:
    """Average number of blocks between exceedances of x (inf above the bound)."""
    with np.errstate(divide="ignore"):
        return 1 / (1 - gev_cdf(x, loc, scale, xi))


# ---------------------------------------------------------------------------
# Goodness of fit: probability-plot correlation coefficient
# ---------------------------------------------------------------------------


def ppcc(x: np.ndarray, xi: np.ndarray) -> np.ndarray:
    """Correlation of the ordered blocks with GEV(xi) quantiles, along axis 0.

    Gringorten plotting positions (i - 0.44) / (n + 0.12). The coefficient does
    not depend on location or scale. NaN for constant or empty series.
    """
    xs = np.sort(np.asarray(x, dtype=float), axis=0)
    ok = np.isfinite(xs)
    n = ok.sum(axis=0)
    i = np.arange(1, xs.shape[0] + 1, dtype=float).reshape((-1,) + (1,) * (xs.ndim - 1))
    p = np.where(ok, (i - 0.44) / (n + 0.12), 0.5)
    q = np.where(ok, gev_quantile(p, 0.0, 1.0, xi), 0.0)
    x0 = np.where(ok, xs, 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        dx = np.where(ok, x0 - x0.sum(axis=0) / n, 0.0)
        dq = np.where(ok, q - q.sum(axis=0) / n, 0.0)
        sxx, sqq = (dx**2).sum(axis=0), (dq**2).sum(axis=0)
        r = (dx * dq).sum(axis=0) / np.sqrt(sxx * sqq)
    return np.where(sxx > 1e-20, r, np.nan)


PPCC_XI_GRID: np.ndarray = np.round(np.arange(-0.5, 0.5001, 0.05), 2)


def ppcc_critical_values(
    n_blocks: int,
    alpha: float = 0.05,
    n_sim: int = 2000,
    xi_grid: np.ndarray = PPCC_XI_GRID,
    seed: int = SEED,
) -> np.ndarray:
    """Lower-alpha critical PPCC at each shape of `xi_grid` for one sample size.

    Samples are drawn from GEV(xi) and the shape is re-estimated from each
    sample by L-moments, exactly as for the data, so the critical value allows
    for the shape having been fitted.
    """
    rng = np.random.default_rng([seed, n_blocks])
    u = rng.uniform(size=(n_blocks, n_sim))
    out = np.empty(len(xi_grid))
    for i, xi in enumerate(xi_grid):
        x = gev_quantile(u, 0.0, 1.0, float(xi))
        out[i] = np.quantile(ppcc(x, xi_from_t3(sample_lmoments(x).t3)), alpha)
    return out


# ---------------------------------------------------------------------------
# Is one shape per region tenable?
# ---------------------------------------------------------------------------


def thin_cells(lat: np.ndarray, lon: np.ndarray, max_cells: int = 20) -> np.ndarray:
    """Indices of at most `max_cells` cells spread evenly over a region.

    The region is overlaid with the finest square lattice that has no more than
    `max_cells` occupied boxes; the cell nearest the centre of each occupied box
    is kept. Deterministic.
    """
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    if lat.size <= max_cells:
        return np.arange(lat.size)
    step = 0.1
    while True:
        bi = np.floor((lat - lat.min()) / step).astype(int)
        bj = np.floor((lon - lon.min()) / step).astype(int)
        box = bi * (bj.max() + 1) + bj
        if np.unique(box).size <= max_cells:
            break
        step *= 1.05
    d = (lat - lat.min() - (bi + 0.5) * step) ** 2
    d += (lon - lon.min() - (bj + 0.5) * step) ** 2
    return np.sort(
        [np.flatnonzero(box == b)[d[box == b].argmin()] for b in np.unique(box)]
    )


class Homogeneity(NamedTuple):
    n_cells: int
    xi: float  # shape shared by the cells under the null
    spread: float  # observed std of cell L-skewness
    ratio_indep: float  # observed / expected spread, independent cells
    h_indep: float  # (observed - expected) / sd of simulated spread
    ratio_dep: float  # the same with the cells' own cross-correlation
    h_dep: float


def shape_homogeneity(
    x: np.ndarray, n_sim: int = 5000, seed: int = SEED
) -> Homogeneity:
    """Hosking–Wallis-type heterogeneity measure for L-skewness.

    `x` is (n_blocks, n_cells) for a thinned set of cells. The spread of the
    cells' L-skewness is compared with its distribution when every cell shares
    one GEV shape. Two nulls are simulated: independent cells (the textbook
    form) and cells carrying the observed rank correlation (Gaussian copula).
    Neighbouring cells see the same seasons, which makes their L-skewness agree
    by itself; the independent null ignores this and is therefore too lenient.
    With 5,000 simulations H varies by a few hundredths between seeds; with 500
    it varied by up to 0.2, enough to change the verdict of borderline regions.
    """
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x).all(axis=1)]
    n, m = x.shape
    nan = Homogeneity(m, *([np.nan] * 6))
    if n < 3 or m < 3:
        return nan
    t3 = sample_lmoments(x).t3
    if not np.isfinite(t3).all():
        return nan
    xi = float(xi_from_t3(t3.mean()))
    observed = float(t3.std())

    z = stats.norm.ppf((stats.rankdata(x, axis=0) - 0.5) / n)
    w, v = np.linalg.eigh(np.corrcoef(z, rowvar=False))
    # symmetric square root: unlike the eigenvectors, it is the same on every platform
    root = (v * np.sqrt(np.clip(w, 0, None))) @ v.T

    rng = np.random.default_rng(seed)
    batches = [min(500, n_sim - i) for i in range(0, n_sim, 500)]
    spreads: tuple[list, list] = ([], [])
    for size in batches:
        e = rng.standard_normal((n, size, m))
        for noise, store in zip((e, e @ root), spreads):
            u = np.clip(ndtr(noise), 1e-12, 1 - 1e-12)
            t3_sim = sample_lmoments(gev_quantile(u, 0.0, 1.0, xi)).t3
            store.append(t3_sim.std(axis=1))
    result = []
    for sim in map(np.concatenate, spreads):
        result += [observed / sim.mean(), (observed - sim.mean()) / sim.std()]
    return Homogeneity(m, xi, observed, *(float(r) for r in result))


# ---------------------------------------------------------------------------
# Likelihood with covariates
# ---------------------------------------------------------------------------


def gev_nll(
    theta: np.ndarray, x: np.ndarray, z_loc: np.ndarray, z_scale: np.ndarray
) -> tuple[float, np.ndarray]:
    """Mean negative log-likelihood and its gradient.

    location = z_loc @ a, log(scale) = z_scale @ b, constant shape xi;
    theta = (a, b, xi). `x` is 1-D; the design matrices have one row per value.
    Returns (inf, zeros) outside the support.
    """
    p, q = z_loc.shape[1], z_scale.shape[1]
    log_s = z_scale @ theta[p : p + q]
    s, xi = np.exp(log_s), float(theta[-1])
    if not (s > 0).all():
        return np.inf, np.zeros_like(theta)
    z = (x - z_loc @ theta[:p]) / s
    if abs(xi) < _XI_ZERO:
        e = np.exp(-z)
        nll = log_s + z + e
        dz, dxi = 1 - e, z - z**2 / 2 + e * z**2 / 2
    else:
        y = 1 + xi * z
        if not (y > 0).all():
            return np.inf, np.zeros_like(theta)
        ly = np.log(y)
        e = np.exp(-ly / xi)
        nll = log_s + (1 + 1 / xi) * ly + e
        dz = ((1 + xi) - e) / y
        dxi = -ly / xi**2 + (1 + 1 / xi) * z / y + e * (ly / xi**2 - z / (xi * y))
    n = x.size
    grad = np.concatenate(
        [z_loc.T @ (-dz / s) / n, z_scale.T @ (1 - z * dz) / n, [dxi.mean()]]
    )
    return float(nll.mean()), grad


class GevFit(NamedTuple):
    loc_coef: np.ndarray
    log_scale_coef: np.ndarray
    xi: float
    nll: float  # total, not mean
    converged: bool


def fit_gev_ml(
    x: np.ndarray,
    z_loc: np.ndarray | None = None,
    z_scale: np.ndarray | None = None,
) -> GevFit:
    """Maximum-likelihood GEV with linear location and log-linear scale.

    The first column of each design matrix must be the intercept; omit them for
    a stationary fit. Stacking the cells of a region gives the independence
    likelihood: its point estimate is consistent under spatial dependence, but
    its curvature is not a valid uncertainty (use the year bootstrap). Scale the
    covariates to order one.

    For xi < -1 the likelihood is unbounded and has no maximum. A fit that ends
    there is returned with `converged` False and must not be used.
    """
    x = np.asarray(x, dtype=float).ravel()
    one = np.ones((x.size, 1))
    z_loc = one if z_loc is None else np.asarray(z_loc, dtype=float)
    z_scale = one if z_scale is None else np.asarray(z_scale, dtype=float)
    keep = np.isfinite(x)
    x, z_loc, z_scale = x[keep], z_loc[keep], z_scale[keep]
    p, q = z_loc.shape[1], z_scale.shape[1]

    # Work on a standardised scale so the optimiser sees order-one parameters.
    centre, spread = x.mean(), x.std()
    if not spread > 0:
        raise ValueError("cannot fit a GEV to a constant series")
    y = (x - centre) / spread
    lm = sample_lmoments(y)
    xi0 = float(np.clip(xi_from_t3(lm.t3), -0.4, 0.4))
    loc0, scale0 = gev_from_lmoments(lm.l1, lm.l2, xi0)

    # Start from the L-moment fit; widen the scale until the start is feasible.
    theta0 = np.zeros(p + q + 1)
    theta0[0], theta0[p], theta0[-1] = loc0, np.log(scale0), xi0
    while not np.isfinite(gev_nll(theta0, y, z_loc, z_scale)[0]):
        theta0[p] += 0.1

    def cost(theta):
        return gev_nll(theta, y, z_loc, z_scale)

    best = optimize.minimize(cost, theta0, jac=True, method="BFGS", tol=1e-8)
    if not np.abs(cost(best.x)[1]).max() < 1e-5:
        simplex = optimize.minimize(
            lambda t: cost(t)[0],
            best.x,
            method="Nelder-Mead",
            options={"maxiter": 4000 * theta0.size, "xatol": 1e-8, "fatol": 1e-12},
        )
        best = simplex if simplex.fun <= best.fun else best
    fun, grad = cost(best.x)
    a, b = best.x[:p] * spread, best.x[p : p + q].copy()
    a[0] += centre
    b[0] += np.log(spread)
    return GevFit(
        a,
        b,
        float(best.x[-1]),
        float((fun + np.log(spread)) * x.size),
        bool(np.isfinite(fun) and np.abs(grad).max() < 1e-4 and best.x[-1] > XI_MIN),
    )


__all__ = [
    "SEED",
    "XI_MIN",
    "LMoments",
    "sample_lmoments",
    "xi_from_t3",
    "gev_from_lmoments",
    "gev_quantile",
    "gev_cdf",
    "return_level",
    "return_period",
    "ppcc",
    "PPCC_XI_GRID",
    "ppcc_critical_values",
    "thin_cells",
    "Homogeneity",
    "shape_homogeneity",
    "gev_nll",
    "GevFit",
    "fit_gev_ml",
]
