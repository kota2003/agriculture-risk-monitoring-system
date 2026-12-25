"""Phase 06 Step 02 — do the 95% intervals contain the truth 95% of the time?

Synthetic outcomes with a known heat coefficient are built on the real predictor
table of the wheat main sample; the yields themselves are not used. The model is
linear, so neither the size of the coefficient nor that of the errors matters, and
the true value is set to zero. Five kinds of error are tried
(`season_bootstrap.ERROR_SCENARIOS`).

Rule (PROJECT_LOG, Phase 06 Step 01, §5): percentile intervals from resampled
seasons are used unless their coverage is below 93%; then studentised intervals
replace them. Made precise here, before the first run: "below 93%" is judged in
each scenario without serial correlation, and one failure is enough. Studentised
intervals then replace percentile intervals for both kinds of draws, and the wider
of the two remains the one used.

Usage:
    python scripts/phase06_s02_coverage.py [--n-sets 2000] [--n-draws 1000]

Output (outputs/tables/):
    phase06_s02_coverage.csv   coverage and mean width by scenario and interval
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from src.models import season_bootstrap as sb  # noqa: E402
from src.models import yield_model as ym  # noqa: E402
from src.paths import TABLES_DIR  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


def main(n_sets: int, n_draws: int) -> None:
    panel = ym.load_panel("wheat")
    d = ym.design(panel, ym.MAIN)
    dryness = d.x[:, ym.MAIN.predictors.index("spi12_oct")]
    target = ym.MAIN.predictors.index(ym.HEAT)
    rng = np.random.default_rng(sb.SEED)
    errors = np.hstack(
        [
            sb.synthetic_errors(s, d.season, sb.SEASONS.size, dryness, n_sets, rng)
            for s in sb.ERROR_SCENARIOS
        ]
    )
    log.info(
        "%d region-seasons, %d scenarios × %d outcomes, %d draws",
        d.y.size,
        len(sb.ERROR_SCENARIOS),
        n_sets,
        n_draws,
    )
    found = {}
    for scheme, block in sb.SCHEMES.items():
        counts = sb.season_draws(n_draws, block)
        out = sb.intervals(d.nuisance, d.x, errors, d.season, counts, target)
        for kind in ("percentile", "studentised"):
            found[scheme, kind] = out[kind]
        log.info("%s draws done", scheme)
    for kind in ("percentile", "studentised"):
        found["wider", kind] = sb.wider(*(found[s, kind] for s in sb.SCHEMES))

    rows = []
    for (scheme, kind), (low, high) in found.items():
        for i, scenario in enumerate(sb.ERROR_SCENARIOS):
            part = slice(i * n_sets, (i + 1) * n_sets)
            inside = ((low <= 0) & (high >= 0))[part].mean()
            rows.append(
                {
                    "scenario": scenario,
                    "interval": kind,
                    "draws": scheme,
                    "coverage": inside,
                    "monte_carlo_se": np.sqrt(inside * (1 - inside) / n_sets),
                    "mean_width": (high - low)[part].mean(),
                    "outcomes": n_sets,
                }
            )
    table = pd.DataFrame(rows)
    path = TABLES_DIR / "phase06_s02_coverage.csv"
    tmp = path.with_suffix(".csv.part")
    table.to_csv(tmp, index=False, float_format="%.5f")
    tmp.replace(path)
    log.info("Saved -> %s (%d rows)", path, len(table))

    wide = table.pivot(
        index="scenario", columns=["interval", "draws"], values="coverage"
    )
    print("\nShare of 95% intervals that contain the true value:")
    print(wide.loc[list(sb.ERROR_SCENARIOS)].round(3).to_string())
    main_interval = wide["percentile", "season"][list(sb.DECIDING)]
    keep = main_interval.min() >= sb.MIN_COVERAGE
    print(
        f"\nLowest coverage of the percentile interval in the deciding scenarios: "
        f"{main_interval.min():.3f} (limit {sb.MIN_COVERAGE}). "
        f"Intervals to use: {'percentile' if keep else 'studentised'}."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 06 Step 02: interval coverage")
    parser.add_argument("--n-sets", type=int, default=2000)
    parser.add_argument("--n-draws", type=int, default=sb.N_DRAWS)
    a = parser.parse_args()
    main(a.n_sets, a.n_draws)
