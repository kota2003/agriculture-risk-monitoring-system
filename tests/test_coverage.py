"""Tests for src/indicators/coverage.py (Phase 04, Step 08). Synthetic data."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from src.indicators.coverage import (  # noqa: E402
    complete_months,
    gap_table,
    pool_regions,
)


def test_complete_months_counts_from_the_start_of_the_record():
    assert complete_months(1970, 3, 1970).tolist() == [False] * 2 + [True] * 10
    assert complete_months(1970, 12, 1970).tolist() == [False] * 11 + [True]
    assert complete_months(1971, 12, 1970).all()


@pytest.fixture()
def table():
    """Three seasons, one month, regions 1 (three cells) and 2 (one cell).

    Cell 0 has no fit. Cell 1 is blank in 2002 only. The first season is outside
    the record and blank everywhere.
    """
    blank = np.zeros((3, 1, 4), bool)
    blank[0] = True
    blank[:, 0, 0] = True
    blank[2, 0, 1] = True
    fitted = np.array([[False, True, True, True]])
    possible = np.array([[False], [True], [True]])
    seasons = np.array([2000, 2001, 2002])
    return gap_table(blank, fitted, possible, seasons, np.array(["1", "1", "1", "2"]))


def test_gaps_are_split_by_cause_and_incomplete_seasons_left_out(table):
    one, two = table.iloc[0], table.iloc[1]
    assert (one.n_cells, one.n_seasons, one.cells_no_fit) == (3, 2, 1)
    assert (one.blank_no_fit, one.blank_outside_fit) == (2, 1)
    assert one.share_blank == pytest.approx(3 / 6)
    assert one.worst_season == 2002
    assert one.worst_season_blank_share == pytest.approx(2 / 3)
    assert two.share_blank == 0 and two.cells_no_fit == 0


def test_pooled_share_is_weighted_by_cells(table):
    pooled = pool_regions(table, ["month"]).iloc[0]
    assert pooled.n_cells == 4 and pooled.n_seasons == 2
    assert pooled.share_blank == pytest.approx(3 / 8)
    assert pooled.share_cells_no_fit == pytest.approx(1 / 4)
    assert pooled.regions_with_gaps == 1
    assert pooled.largest_region_share_blank == pytest.approx(0.5)
