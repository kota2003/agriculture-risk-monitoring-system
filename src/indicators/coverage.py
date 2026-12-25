"""
src/indicators/coverage.py — how much of an indicator grid has a value.

A regional mean is taken over the cells that have a value, so a gap in the grid
does not show in the regional series. These functions count the gaps instead:
the denominator is every mapped cropping cell and every season in which the
indicator can exist.

For the SPEI two kinds of gap are told apart:

  * no fit        — the cell has no fitted distribution for that calendar month,
                    so it is blank in every season;
  * outside fit   — the cell has a fit, but the total of that season lies beyond
                    the end of the fitted distribution.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def complete_months(year: int, k: int, first_year: int) -> np.ndarray:
    """Months (length 12) whose k-month total lies inside the record."""
    before = (year - first_year) * 12 + np.arange(12)  # months available before
    return before >= k - 1


def gap_table(
    blank: np.ndarray,
    fitted: np.ndarray,
    possible: np.ndarray,
    seasons: np.ndarray,
    codes: np.ndarray,
) -> pd.DataFrame:
    """Gaps per calendar month and region.

    Parameters
    ----------
    blank:    (season, month, cell) True where the grid has no value.
    fitted:   (month, cell) True where the cell has a fitted distribution.
    possible: (season, month) True where the total lies inside the record;
              other seasons are left out of every count.
    seasons:  (season,) labels.
    codes:    (cell,) region code.

    `worst_season` is the season with the largest share of blank cells, which is
    where the regional mean rests on the fewest cells.
    """
    rows = []
    for m in range(fitted.shape[0]):
        use = possible[:, m]
        for code in np.unique(codes):
            members = codes == code
            b = blank[use, m][:, members]
            f = fitted[m, members]
            by_season = b.mean(axis=1)
            worst = int(by_season.argmax())
            rows.append(
                {
                    "month": m + 1,
                    "aagis_code": str(code),
                    "n_cells": int(members.sum()),
                    "n_seasons": int(use.sum()),
                    "cells_no_fit": int((~f).sum()),
                    "blank_no_fit": int(b[:, ~f].sum()),
                    "blank_outside_fit": int(b[:, f].sum()),
                    "worst_season": int(seasons[use][worst]),
                    "worst_season_blank_share": float(by_season[worst]),
                }
            )
    out = pd.DataFrame(rows)
    return _add_shares(out)


def _add_shares(t: pd.DataFrame) -> pd.DataFrame:
    total = t.n_cells * t.n_seasons
    t["share_cells_no_fit"] = t.cells_no_fit / t.n_cells
    t["share_blank"] = (t.blank_no_fit + t.blank_outside_fit) / total
    return t


def pool_regions(table: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Counts summed over regions, with the shares computed from the sums."""
    counts = ["n_cells", "cells_no_fit", "blank_no_fit", "blank_outside_fit"]
    grouped = table.groupby(by, sort=False)
    out = grouped[counts].sum()
    out["n_seasons"] = grouped["n_seasons"].first()
    out["regions_with_gaps"] = grouped["share_blank"].agg(lambda s: int((s > 0).sum()))
    out["largest_region_share_blank"] = grouped["share_blank"].max()
    return _add_shares(out.reset_index())


__all__ = ["complete_months", "gap_table", "pool_regions"]
