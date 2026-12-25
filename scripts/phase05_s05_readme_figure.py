"""Phase 05 Step 05 — the README figure: change in extreme heat at flowering.

One panel of the Step 04a map. The coldest night is left out on purpose, because
its trend is withheld (docs/methodology.md, section 10.6).

Usage:
    python scripts/phase05_s05_readme_figure.py

Output:
    outputs/figures/readme_hottest_day_change.png
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from src.paths import TABLES_DIR  # noqa: E402
from src.viz.maps import region_choropleth  # noqa: E402
from src.viz.style import apply_style, savefig  # noqa: E402


def main() -> None:
    apply_style()
    table = pd.read_csv(
        TABLES_DIR / "phase05_s04a_region_trends.csv", dtype={"aagis_code": str}
    )
    change = table[
        table["broadacre"]
        & (table["variable"] == "txx_sep_oct")
        & (table["product"] == "typical cell")
        & (table["model"] == "location")
        & (table["quantity"] == "level20_change")
    ]
    fig, ax = plt.subplots(figsize=(7.5, 6), layout="constrained")
    region_choropleth(
        change,
        "estimate",
        ax=ax,
        cmap="YlOrRd",
        label="Change, 1961 to 2024 (°C)",
        title="Hottest September–October day of a 1-in-20 season",
    )
    savefig(fig, "readme_hottest_day_change")
    plt.close(fig)


if __name__ == "__main__":
    main()
