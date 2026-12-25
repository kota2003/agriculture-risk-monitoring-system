"""Tests for src/models/compound.py (Phase 05 Step 06), on synthetic series."""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from src.models import compound as cp  # noqa: E402

YEARS = np.arange(1962, 2025)
BASE = YEARS <= 1990
LATE = YEARS > 1990


def series(seed=0, regions=6, rho=-0.6, shift=0.0):
    """Hot days and SPI with a common season signal; `shift` warms the late part."""
    rng = np.random.default_rng(seed)
    shared = rng.standard_normal((YEARS.size, 1))
    spi = 0.7 * shared + 0.7 * rng.standard_normal((YEARS.size, regions))
    noise = rng.standard_normal((YEARS.size, regions))
    heat = rho * spi + np.sqrt(1 - rho**2) * noise + shift * LATE[:, None]
    return np.exp(1 + 0.5 * heat), spi


def test_levels_and_events_by_hand():
    hot = np.arange(1.0, 12.0)[:, None]  # baseline = first ten: p80 = 8.2
    spi = -np.arange(0.0, 11.0)[:, None]  # p20 = -7.2
    base = np.arange(11) < 10
    levels = cp.season_levels(hot, spi, base)
    assert levels[0][0] == pytest.approx(8.2)
    assert levels[1][0] == pytest.approx(-7.2)
    hot_e, dry_e, both = cp.season_events(hot, spi, base)[:, :, 0]
    np.testing.assert_array_equal(np.flatnonzero(hot_e), [8, 9, 10])
    np.testing.assert_array_equal(np.flatnonzero(dry_e), [8, 9, 10])
    np.testing.assert_array_equal(both, hot_e * dry_e)


def test_region_without_hot_days_has_no_level():
    hot, spi = series()
    hot[:, 2] = 0.0
    e = cp.season_events(hot, spi, BASE)
    assert np.isnan(e[0][:, 2]).all() and np.isnan(e[2][:, 2]).all()
    assert np.isfinite(e[1]).all()
    assert np.isfinite(np.delete(e, 2, axis=2)).all()


def test_reference_covers_an_unchanged_climate():
    """The late share lies in the 95% range in about 95% of unchanged records."""
    inside = []
    for seed in range(60):
        hot, spi = series(seed)
        late = cp.late_shares(cp.season_events(hot, spi, BASE), LATE).mean(axis=1)
        order = cp.reordered_late_shares(hot, spi, BASE, LATE, 200, seed)
        lo, hi = np.percentile(order.mean(axis=2), [2.5, 97.5], axis=0)
        inside.append((late >= lo) & (late <= hi))
    assert np.mean(inside) > 0.88


def test_reference_flags_a_warmer_late_period():
    hot, spi = series(1, shift=1.5)
    late = cp.late_shares(cp.season_events(hot, spi, BASE), LATE).mean(axis=1)
    order = cp.reordered_late_shares(hot, spi, BASE, LATE, 300).mean(axis=2)
    hi = np.percentile(order, 97.5, axis=0)
    assert late[0] > hi[0] and late[2] > hi[2]
    assert late[1] <= hi[1]


def test_bootstrap_is_centred_on_the_estimate():
    hot, spi = series(2)
    e = cp.season_events(hot, spi, BASE)
    boot = cp.bootstrap_late_shares(e, LATE, 2000)
    assert boot.shape == (2000, 3, 6)
    np.testing.assert_allclose(boot.mean(axis=0), cp.late_shares(e, LATE), atol=0.01)


def test_detrend_and_explained():
    rng = np.random.default_rng(3)
    t = YEARS - 1962.0
    a, b = rng.standard_normal((2, YEARS.size))
    y = cp.detrend((2 * a - b + 5 + 0.3 * t)[:, None], YEARS)[:, 0]
    x = cp.detrend(np.column_stack([a + 0.1 * t, b]), YEARS)
    assert abs(np.corrcoef(y, t)[0, 1]) < 1e-9
    assert cp.explained(y, x) == pytest.approx(1.0)
    one = cp.explained(y, x[:, :1])
    assert one == pytest.approx(np.corrcoef(y, x[:, 0])[0, 1] ** 2)


def test_trend_change_recovers_a_slope():
    x = np.column_stack([0.1 * YEARS, -0.02 * YEARS])
    np.testing.assert_allclose(cp.trend_change(x, YEARS), [6.2, -1.24])
    rng = np.random.default_rng(4)
    noisy = x + rng.standard_normal(x.shape)
    boot = cp.bootstrap_trend_change(noisy, YEARS, n_draws=400)
    np.testing.assert_allclose(
        boot.mean(axis=0), cp.trend_change(noisy, YEARS), atol=0.1
    )
