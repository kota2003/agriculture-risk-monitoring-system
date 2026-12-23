"""
src/models/evt_checks.py — checks behind the reading of the stationary fits.

Two questions raised by the Step 03 diagnostics (PROJECT_LOG, Phase 05 Step 03):
how much one suspect cold night in the SILO minima matters, and which index
places the known drought seasons among the driest on record.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.models import evt
from src.models import evt_stationary as es
from src.models.block_maxima import BlockVariable


def level20(
    x: np.ndarray, index: es.RegionIndex, own_shape: np.ndarray, var: BlockVariable
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """20-season level per cell, per region (typical cell) and per region season."""
    f = es.fit_cells(x, index, own_shape)
    cell = es.levels([20], f.loc, f.scale, f.xi, var)[0]
    lm = evt.sample_lmoments(index.mean(x))
    xi = evt.xi_from_t3(lm.t3)
    season = es.levels([20], *evt.gev_from_lmoments(lm.l1, lm.l2, xi), xi, var)[0]
    return cell, index.mean(cell), season


def without_block(
    x: np.ndarray, row: int, distance: np.ndarray, radius: float
) -> np.ndarray:
    """Copy of the series with one block missing at the cells within `radius`."""
    out = np.array(x, dtype=float)
    out[row, distance < radius] = np.nan
    return out


def driest_counts(
    series: pd.DataFrame, seasons: list[int], n_driest: int, dry_is_high: bool
) -> pd.Series:
    """Regions in which each season is among the `n_driest` of its own record.

    `series` has one row per season and one column per region. Ties share their
    best rank.
    """
    rank = series.rank(ascending=not dry_is_high, method="min")
    return (rank.loc[seasons] <= n_driest).sum(axis=1)


__all__ = ["level20", "without_block", "driest_counts"]
