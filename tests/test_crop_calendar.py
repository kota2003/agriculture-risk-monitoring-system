"""Tests for src/processing/crop_calendar.py (Phase 03, Step 07)."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.processing.crop_calendar import (  # noqa: E402
    SEASON_OFFSET_YEARS,
    add_season_year,
    financial_year_end,
    season_year,
)


def test_offset_is_one_year():
    # Financial year 2006-07 is labelled 2007; that crop grew in calendar 2006.
    assert SEASON_OFFSET_YEARS == 1
    assert season_year(2007) == 2006
    assert season_year(1990) == 1989


def test_round_trip_scalar_array_series():
    assert financial_year_end(season_year(2019)) == 2019
    arr = np.array([1990, 2007, 2024])
    np.testing.assert_array_equal(season_year(arr), [1989, 2006, 2023])
    np.testing.assert_array_equal(financial_year_end(season_year(arr)), arr)
    s = pd.Series([1995, 2003])
    pd.testing.assert_series_equal(season_year(s), pd.Series([1994, 2002]))


def test_add_season_year_keeps_source_year():
    df = pd.DataFrame({"region": ["A", "A"], "year": [2007, 2008], "v": [1.0, 2.0]})
    out = add_season_year(df)
    assert list(out.year) == [2007, 2008]  # ABARES label unchanged
    assert list(out.season_year) == [2006, 2007]
    assert "season_year" not in df.columns  # input not mutated
