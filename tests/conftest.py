"""Shared pytest configuration.

Two markers are applied automatically from each test's skip condition, so
individual test files need no changes:

  realdata — the test needs processed project data (its skip reason says the
             data are not present/absent/not available);
  slow     — the test reads the SILO daily archive (its skip reason mentions
             SILO). These dominate the run time of the full suite.

Typical use:
    pytest -m "not slow"        # quick check, about a minute
    pytest -m "not realdata"    # synthetic tests only, a few seconds
    pytest                      # everything (before a merge)
"""

from __future__ import annotations

import pytest

_DATA_WORDS = ("not present", "absent", "not available", "not yet generated")


def pytest_configure(config):
    config.addinivalue_line("markers", "realdata: needs processed project data")
    config.addinivalue_line("markers", "slow: reads the SILO daily archive")


def pytest_collection_modifyitems(config, items):
    for item in items:
        for mark in item.iter_markers(name="skipif"):
            reason = str(mark.kwargs.get("reason", ""))
            if any(w in reason for w in _DATA_WORDS):
                item.add_marker(pytest.mark.realdata)
            if "SILO" in reason:
                item.add_marker(pytest.mark.slow)
