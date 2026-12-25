"""Every stored indicator has a value in every mapped cropping cell.

A regional mean is taken over the cells that have a value, so missing cells do
not show in it (PROJECT_LOG, Phase 04 Step 08). One early and one recent season
are checked per indicator.
"""

from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from src.indicators._base import (  # noqa: E402
    CELL_REGION_MAP,
    INDICATORS_DIR,
    RegionAggregator,
    get_cropping_cells,
    open_indicator_dataset,
)

FILES = {
    "gdd": "gdd/gdd_growing_season_{}.nc",
    "spi3": "drought/spi/spi3_{}.nc",
    "spi12": "drought/spi/spi12_{}.nc",
    "cdd": "drought/cdd/cdd_growing_season_{}.nc",
    "spei3": "spei/annual/{}.spei3.nc",
    "spei12": "spei/annual/{}.spei12.nc",
    "ehf": "ehf/monthly/{}.ehf_monthly.nc",
    "frost": "frost/annual/{}.frost_days.nc",
    "flowering_stress": "flowering_stress/annual/{}.flowering_stress.nc",
}
YEARS = (1971, 2006)

requires_data = pytest.mark.skipif(
    not CELL_REGION_MAP.exists()
    or not all((INDICATORS_DIR / f.format(2006)).exists() for f in FILES.values()),
    reason="indicator grids not present (run Phase 04 first)",
)


@requires_data
@pytest.mark.parametrize("year", YEARS)
@pytest.mark.parametrize("name", FILES)
def test_no_cropping_cell_is_blank(name, year):
    cells = get_cropping_cells()
    with open_indicator_dataset(INDICATORS_DIR / FILES[name].format(year)) as ds:
        agg = RegionAggregator(cells, ds["lat"].values, ds["lon"].values)
        for var in ds.data_vars.values():
            blank = np.isnan(agg.sample(var.values)).reshape(-1, len(cells)).any(axis=0)
            regions = sorted(set(agg.codes[blank]))
            assert not blank.any(), f"{var.name}: {blank.sum()} cells, {regions}"
