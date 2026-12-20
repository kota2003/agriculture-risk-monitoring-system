"""Phase 04 Step 06b — Phase 04 indicators vs observed yield (descriptive).

Joins the region series of every Phase 04 indicator and annual rainfall to
ABARES wheat, barley and canola yields on `season_year`, and writes per-region
and summary tables of detrended correlations, with and without the rainfall
controls (src/processing/indicator_yield.py).

Run after phase04_s01 … s06 (all indicator region series must exist):
    python scripts/phase04_s06b_indicator_yield.py

Outputs (committed):
    outputs/tables/s06_indicator_yield_linkage.csv   one row per crop/region/indicator
    outputs/tables/s06_indicator_yield_summary.csv   medians by crop x indicator
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import pandas as pd  # noqa: E402

from src.log_utils import log, ok, section  # noqa: E402
from src.processing.indicator_yield import (  # noqa: E402
    indicator_yield_linkage,
    load_indicator_panel,
    summarise,
    write_tables,
)

COMMODITIES = ("wheat", "barley", "canola")


def main() -> int:
    section("Phase 04 - Step 06b: indicators vs yield (season_year join)")
    panel = load_indicator_panel()
    log(f"panel: {panel.shape[0]} region-seasons x {panel.shape[1]} series")
    linkage = pd.concat(
        [indicator_yield_linkage(c, panel) for c in COMMODITIES], ignore_index=True
    )
    summary = summarise(linkage)
    for c in COMMODITIES:
        s = summary[summary.commodity == c].sort_values("median_partial_r")
        log(f"--- {c}: indicator | median r | median partial r | share partial < 0")
        for r in s.itertuples():
            log(
                f"  {r.indicator:<24s} r={r.median_r:+.2f}  "
                f"partial={r.median_partial_r:+.2f}  neg={r.share_partial_negative:.0%}"
            )
    p1, p2 = write_tables(linkage, summary)
    ok(f"s06b complete: {p1.name} ({len(linkage)} rows); {p2.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
