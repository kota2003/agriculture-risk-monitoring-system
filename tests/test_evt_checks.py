"""Tests for src/models/evt_checks.py (Phase 05, Step 03). Synthetic data."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.models import evt  # noqa: E402
from src.models import evt_checks as ec  # noqa: E402
from src.models import evt_stationary as es  # noqa: E402
from src.models.block_maxima import BLOCK_VARIABLES  # noqa: E402


def test_dropping_a_cold_outlier_raises_the_level_only_nearby():
    lat = np.linspace(-36, -30, 40)
    codes = np.where(lat < -33, "122", "121")
    cells = pd.DataFrame({"lat": lat, "lon": 147.0, "aagis_code": codes})
    u = np.random.default_rng(0).uniform(size=(64, 40))
    x = evt.gev_quantile(u, 1.0, 1.2, -0.2)  # -T_min
    x[38, :5] = 12.0  # one implausible night
    index = es.RegionIndex(cells, np.ones(40, bool))
    own, var = np.zeros(2, bool), BLOCK_VARIABLES["tnn_aug_oct"]
    y = ec.without_block(x, 38, np.abs(lat + 36), 0.7)
    assert np.isnan(y[38]).sum() == 5 and np.isfinite(x).all()
    before, after = (ec.level20(v, index, own, var) for v in (x, y))
    assert (after[0][:5] > before[0][:5]).all()  # less cold
    assert after[1][1] > before[1][1] and after[1][0] == before[1][0]


def test_driest_counts_handles_direction_and_ties():
    cdd = pd.DataFrame(
        {"a": [10, 30, 30, 5], "b": [9, 8, 7, 6]}, [2000, 2001, 2002, 2003]
    )
    assert ec.driest_counts(cdd, [2001, 2002, 2003], 1, True).tolist() == [1, 1, 0]
    assert ec.driest_counts(-cdd, [2001, 2002, 2003], 1, False).tolist() == [1, 1, 0]
