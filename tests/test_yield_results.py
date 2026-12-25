"""Tests for src/models/yield_results.py (Phase 06, Step 03). Synthetic data only."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from test_yield_model import panel  # noqa: E402

from src.models import yield_model as ym  # noqa: E402
from src.models import yield_results as yr  # noqa: E402

GOOD = {f"C{i}": -0.03 for i in range(1, 19)}


def verdict(interval=(-0.05, -0.01), estimate=-0.03, placebo=(-0.01, 0.02), **checks):
    return yr.primary_rule(interval, estimate, GOOD | checks, placebo)


def test_supported_needs_every_condition():
    assert verdict().verdict == "supported"
    assert verdict(C5=0.01, C6=0.01, C7=0.01).verdict == "supported"  # 15 of 18
    assert verdict(C5=0.01, C6=0.01, C7=0.01, C8=0.01).verdict == "not demonstrated"
    assert verdict(C1=0.001).verdict == "not demonstrated"


def test_flexible_water_must_keep_half():
    assert verdict(C4=-0.015).verdict == "supported"
    assert verdict(C4=-0.014).verdict == "not demonstrated"


def test_direction_only_and_placebo():
    assert verdict(interval=(-0.05, 0.01)).verdict == "direction only"
    wrong = verdict(interval=(-0.01, 0.05), estimate=0.02)
    assert wrong.verdict == "not demonstrated"
    assert verdict(placebo=(0.001, 0.02)).verdict == "no statement: placebo failed"


def test_rule_refuses_a_missing_check():
    with pytest.raises(ValueError):
        yr.primary_rule((-1, 0), -0.5, {"C1": -1.0}, (-1, 1))


def test_percent_effect():
    assert yr.percent_effect(-0.02, 5, "log", 2.0) == pytest.approx(-9.516, abs=1e-3)
    assert yr.percent_effect(-0.04, 5, "t_ha", 2.0) == pytest.approx(-10)


def test_typical_departure_ignores_region_levels_and_trends():
    p = panel(noise=0.1)
    q = p.copy()
    shift = q["aagis_code"].str[1:].astype(int)
    q[ym.HEAT] += 10 * shift + 0.3 * shift * (q["season_year"] - 1989)
    a, b = (yr.typical_departure(x, ym.MAIN) for x in (p, q))
    assert a == pytest.approx(b) and a > 0


def test_heat_improves_prediction_when_it_matters():
    p = panel(noise=0.05)
    e = {k: yr.season_error(p, s).mean() for k, s in ym.PREDICTION.items()}
    assert e["M1"] < e["M0"] < e["trend"] and np.isfinite(e["rain"])
