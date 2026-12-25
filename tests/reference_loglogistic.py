"""The log-logistic fit used for the SPEI until Phase 04 Step 08.

Kept for the tests only: where it has a solution, the generalised logistic in
src/indicators/drought.py must give the same distribution.
"""

from __future__ import annotations

import numpy as np


def loglogistic_fit(x: np.ndarray) -> tuple[float, float, float]:
    """Fit a 3-parameter log-logistic distribution via PWM (Hosking 1990).

    Follows Vicente-Serrano et al. (2010) Appendix.

    Parameters
    ----------
    x : 1-D array of water-balance values (may be negative or zero).

    Returns
    -------
    (alpha, beta, gamma)
        alpha : scale  (> 0)
        beta  : shape  (> 1 required for finite mean)
        gamma : location / origin shift
    Returns (NaN, NaN, NaN) for degenerate inputs.
    """
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 6:
        return np.nan, np.nan, np.nan

    x_s = np.sort(x)
    # Ascending (Landwehr 1979) plotting positions: F_i = (i − 0.35) / n.
    # The 3-parameter log-logistic PWM estimator of Vicente-Serrano (2010)
    # uses ascending α-type moments bⱼ = mean(x × F^j) (x in ascending order),
    # NOT descending β-type moments mean(x × (1−F)^j).
    F = (np.arange(1, n + 1) - 0.35) / n

    # Probability-Weighted Moments b0, b1, b2 (ascending α-type).
    w0 = np.mean(x_s)  # b0 = mean
    w1 = float(np.mean(x_s * F))  # b1 = mean(x × F)
    w2 = float(np.mean(x_s * F**2))  # b2 = mean(x × F²)

    # Shape parameter beta.
    # β = (b0 − 2b1) / (6b1 − b0 − 6b2)
    # Note: numerator is (b0 − 2b1), i.e. negated vs a descending-PWM
    # convention — this correctly recovers β > 0 for log-logistic data.
    denom = 6.0 * w1 - w0 - 6.0 * w2
    if abs(denom) < 1e-12:
        return np.nan, np.nan, np.nan
    beta = (w0 - 2.0 * w1) / denom

    # Require beta > 1 (ensures finite mean of the fitted distribution).
    if beta <= 1.0 or not np.isfinite(beta):
        return np.nan, np.nan, np.nan

    # Reflection formula: Γ(1+1/β)·Γ(1-1/β) = π/β / sin(π/β).
    try:
        factor = np.pi / beta / np.sin(np.pi / beta)
    except (ZeroDivisionError, ValueError):
        return np.nan, np.nan, np.nan

    # Scale and location parameters.
    # α = (2b1 − b0) × β / factor   [= L-scale × β / factor > 0]
    # γ = b0 − α × factor
    alpha = (2.0 * w1 - w0) * beta / factor
    gamma = w0 - alpha * factor

    if alpha <= 0 or not np.isfinite(alpha) or not np.isfinite(gamma):
        return np.nan, np.nan, np.nan

    return alpha, beta, gamma
