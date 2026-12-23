"""
src/models/evt_screening.py — the pre-set screen for GEV candidates (Phase 05).

The rule was fixed in PROJECT_LOG, Phase 05 Step 01 (point 8), before any fit
was examined. It uses fit diagnostics only: trend, yield association and the
size of the return levels play no part.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.models import evt
from src.models.block_maxima import BlockVariable, on_bound

MIN_BLOCKS: int = 50  # complete blocks a cell needs
MAX_BOUND_SHARE: float = 0.10  # a cell must have a smaller share on a bound
PPCC_ALPHA: float = 0.05
MIN_ELIGIBLE: float = 0.90  # share of broadacre cells
MAX_INADEQUATE: float = 0.15  # share of eligible broadacre cells
MAX_H: float = 2.0  # heterogeneity above which one shape is rejected
SMALL_REGION: int = 50  # regions with fewer cells are flagged
THIN_TO: int = 20


def cell_diagnostics(values: np.ndarray, var: BlockVariable) -> pd.DataFrame:
    """One row per cell: blocks, bound share, ties, cell-wise shape, PPCC, flags."""
    finite = np.isfinite(values)
    n = finite.sum(axis=0)
    lm = evt.sample_lmoments(values)
    xi = evt.xi_from_t3(lm.t3)
    r = evt.ppcc(values, xi)
    crit = np.full(n.shape, np.nan)
    for size in np.unique(n[n >= MIN_BLOCKS]):
        table = evt.ppcc_critical_values(int(size), alpha=PPCC_ALPHA)
        sel = n == size
        # shapes beyond the simulated range take the value at its edge
        crit[sel] = np.interp(xi[sel], evt.PPCC_XI_GRID, table)
    ordered = np.sort(values, axis=0)
    distinct = 1 + (np.diff(ordered, axis=0) > 0).sum(axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        bound = (on_bound(values, var) & finite).sum(axis=0) / n
    eligible = (n >= MIN_BLOCKS) & (bound < MAX_BOUND_SHARE)
    return pd.DataFrame(
        {
            "n_blocks": n,
            "bound_share": bound,
            "distinct_share": distinct / np.maximum(n, 1),
            "xi": xi,
            "ppcc": r,
            "ppcc_crit": crit,
            "eligible": eligible,
            # a series whose PPCC cannot be computed is not adequately fitted
            "adequate": eligible & (r >= crit),
        }
    )


def region_diagnostics(
    values: np.ndarray, diag: pd.DataFrame, cells: pd.DataFrame
) -> pd.DataFrame:
    """One row per region: eligible and inadequate shares and the shape check.

    The shape check uses a thinned set of the region's eligible cells. A region
    fails when H exceeds 2 against either null (independent or cross-correlated
    cells); with fewer than three eligible cells it is left undetermined.
    """
    codes = cells["aagis_code"].astype(str).to_numpy()
    lat, lon = cells["lat"].to_numpy(), cells["lon"].to_numpy()
    rows = []
    for code in np.unique(codes):
        idx = np.flatnonzero(codes == code)
        d = diag.iloc[idx]
        ok = idx[d["eligible"].to_numpy()]
        pick = ok[evt.thin_cells(lat[ok], lon[ok], THIN_TO)] if ok.size else ok
        h = evt.shape_homogeneity(values[:, pick])
        known = np.isfinite(h.h_dep)
        rows.append(
            {
                "aagis_code": code,
                "n_cells": idx.size,
                "small_region": idx.size < SMALL_REGION,
                "eligible_share": d["eligible"].mean(),
                "inadequate_share": _inadequate_share(d),
                "xi_median": d.loc[d["eligible"], "xi"].median(),
                "cells_in_check": h.n_cells,
                "t3_spread": h.spread,
                "ratio_indep": h.ratio_indep,
                "h_indep": h.h_indep,
                "ratio_dep": h.ratio_dep,
                "h_dep": h.h_dep,
                "one_shape_tenable": (
                    bool(max(h.h_indep, h.h_dep) <= MAX_H) if known else None
                ),
            }
        )
    return pd.DataFrame(rows)


def _inadequate_share(diag: pd.DataFrame) -> float:
    e = diag[diag["eligible"]]
    return float((~e["adequate"]).mean()) if len(e) else np.nan


def screen_variable(
    diag: pd.DataFrame, broadacre: np.ndarray, var: BlockVariable
) -> dict:
    """Apply the rule to the broadacre cells of one variable."""
    d = diag[np.asarray(broadacre)]
    e = d[d["eligible"]]
    eligible, inadequate = float(d["eligible"].mean()), _inadequate_share(d)
    passes = bool(eligible >= MIN_ELIGIBLE and inadequate <= MAX_INADEQUATE)
    reasons = [f"excluded by design: {var.exclusion}"] if var.exclusion else []
    if eligible < MIN_ELIGIBLE:
        reasons.append(f"eligible cells {eligible:.1%} < {MIN_ELIGIBLE:.0%}")
    if not inadequate <= MAX_INADEQUATE:
        reasons.append(f"inadequate fits {inadequate:.1%} > {MAX_INADEQUATE:.0%}")
    return {
        "variable": var.name,
        "description": var.description,
        "role": var.role,
        "broadacre_cells": len(d),
        "eligible_share": eligible,
        "cells_short_record": float((d["n_blocks"] < MIN_BLOCKS).mean()),
        "cells_on_bound": float((d["bound_share"] >= MAX_BOUND_SHARE).mean()),
        "inadequate_share": inadequate,
        "ppcc_median": e["ppcc"].median(),
        "xi_p10": e["xi"].quantile(0.1),
        "xi_median": e["xi"].median(),
        "xi_p90": e["xi"].quantile(0.9),
        "xi_outside_table": float((e["xi"].abs() > evt.PPCC_XI_GRID.max()).mean()),
        "passes_screen": passes,
        "status": "fitted" if passes and not var.exclusion else "not fitted",
        "reason": "; ".join(reasons) or "meets the screening rule",
    }


__all__ = ["cell_diagnostics", "region_diagnostics", "screen_variable"]
