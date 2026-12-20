"""Tests for src/processing/indicator_yield.py (Phase 04, Step 06b)."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from src.paths import DATA_PROCESSED  # noqa: E402
from src.processing.indicator_yield import (  # noqa: E402
    _corr,
    _detrend,
    _residual,
    indicator_yield_linkage,
    load_indicator_panel,
    summarise,
)

_NEEDED = [
    DATA_PROCESSED / "abares" / "wheat.csv",
    DATA_PROCESSED / "silo_region_means" / "annual_1961_2024.csv",
    DATA_PROCESSED
    / "indicators"
    / "flowering_stress"
    / "flowering_stress_region_timeseries.parquet",
    DATA_PROCESSED / "indicators" / "ehf" / "ehf_region_timeseries.parquet",
]
requires_data = pytest.mark.skipif(
    not all(p.exists() for p in _NEEDED), reason="indicator/yield data not present"
)


def test_partial_correlation_removes_shared_driver():
    rng = np.random.default_rng(42)
    rain = rng.normal(size=200)
    heat = -0.8 * rain + 0.3 * rng.normal(size=200)  # heat mostly tracks rain
    yld = 1.0 * rain + 0.2 * rng.normal(size=200)  # yield depends on rain only
    assert _corr(heat, yld) < -0.6
    partial = _corr(_residual(heat, rain[:, None]), _residual(yld, rain[:, None]))
    assert abs(partial) < 0.2


def test_detrend_removes_line():
    t = np.arange(1990, 2024, dtype=float)
    assert np.allclose(_detrend(t, 2.0 + 0.1 * (t - 1990)), 0.0, atol=1e-9)


@requires_data
def test_panel_is_keyed_by_season_year():
    p = load_indicator_panel()
    assert p.index.names == ["aagis_code", "season_year"]
    assert {"ann_rain", "spi3_oct", "hot_days_gt30_sep_oct"}.issubset(p.columns)


@requires_data
def test_wheat_results_reproduce_step06_record():
    s = summarise(indicator_yield_linkage("wheat")).set_index("indicator")
    assert s.loc["ann_rain", "median_r"] > 0.5
    hot = s.loc["hot_days_gt30_sep_oct"]
    assert hot.median_r < -0.4
    assert hot.median_partial_r < 0 and hot.share_partial_negative > 0.6


@requires_data
def test_feature_join_uses_season_year():
    from src.processing.feature_panel import join_features, load_yield_panel

    y = load_yield_panel("wheat")
    j = join_features(y)
    assert len(j) == len(y)  # many-to-one, no duplication
    assert (j.year - j.season_year == 1).all()
    # The aligned join reproduces the Phase 03 s07 rainfall result.
    assert j["ann_rain"].notna().mean() > 0.95
