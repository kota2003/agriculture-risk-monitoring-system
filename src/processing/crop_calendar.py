"""
src/processing/crop_calendar.py — align ABARES yield years with climate years.

ABARES Farm Data Portal reports values by financial year, labelled by the year
in which the financial year ENDS (1989-90 -> 1990; see `src/ingestion/abares.py`
and `data/raw/manifest.yaml`). Broadacre crops reported in financial year Y were
grown in calendar year Y-1:

  * winter crops (wheat, barley, canola): sown ~Apr-Jun and harvested ~Oct-Jan
    of calendar year Y-1, i.e. within the Apr-Oct growing window of Y-1;
  * QLD summer window (Sep-Feb): starts in September of Y-1 (the indicator
    library labels a cross-year season by its start year).

So for both growing windows used in this project the climate "season year" is
the financial year minus one. Climate series (SILO, Phase 04 indicators) are
labelled by calendar year / season-start year and must be joined on
`season_year`, never on the ABARES `year`.

Joining on the raw ABARES `year` shifts climate one year late relative to the
crop. Phase 03 s04 did this; see PROJECT_LOG, Phase 03 Step 07.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# Financial year ending Y -> growing season year Y - 1.
SEASON_OFFSET_YEARS: int = 1


def season_year(financial_year_end):
    """Growing-season (calendar) year for an ABARES financial-year-ending label.

    Accepts an int, a numpy array, or a pandas Series; returns the same kind.
    """
    if isinstance(financial_year_end, pd.Series):
        return financial_year_end.astype(int) - SEASON_OFFSET_YEARS
    if np.isscalar(financial_year_end):
        return int(financial_year_end) - SEASON_OFFSET_YEARS
    return np.asarray(financial_year_end, dtype=int) - SEASON_OFFSET_YEARS


def financial_year_end(season):
    """Inverse of `season_year`: the ABARES label for a growing-season year."""
    if isinstance(season, pd.Series):
        return season.astype(int) + SEASON_OFFSET_YEARS
    if np.isscalar(season):
        return int(season) + SEASON_OFFSET_YEARS
    return np.asarray(season, dtype=int) + SEASON_OFFSET_YEARS


def add_season_year(
    df: pd.DataFrame, year_col: str = "year", out_col: str = "season_year"
) -> pd.DataFrame:
    """Return a copy of an ABARES table with a `season_year` column added.

    The original `year` column (financial year ending) is kept unchanged so the
    table still matches the ABARES source.
    """
    out = df.copy()
    out[out_col] = season_year(out[year_col])
    return out


__all__ = [
    "SEASON_OFFSET_YEARS",
    "season_year",
    "financial_year_end",
    "add_season_year",
]
