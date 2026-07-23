"""
src/indicators — Phase 04 climate extreme indicator library.

Modules
-------
_base   : Shared helpers (growing-season windows, SILO loader, cell map).
heat    : GDD (Growing Degree Days), EHF (Excess Heat Factor, Phase 04 later).
drought : SPI (Standardised Precipitation Index), CDD (Consecutive Dry Days).
frost   : Frost days (Phase 04 later steps).

All indicators are computed at SILO grid resolution before any region
aggregation, per scope §3.6 and §5.1.
"""

from src.indicators._base import (
    GROWING_WINDOWS,
    cos_lat_weights,
    get_cropping_cells,
    get_growing_window,
    load_silo_year,
)
from src.indicators.drought import (
    cdd_growing_season,
    fit_spi_params,
    monthly_rain,
    spi_for_year,
)
from src.indicators.heat import (
    daily_gdd,
    gdd_growing_season,
    gdd_timeseries_cells,
)

__all__ = [
    # _base
    "GROWING_WINDOWS",
    "get_growing_window",
    "get_cropping_cells",
    "cos_lat_weights",
    "load_silo_year",
    # heat
    "daily_gdd",
    "gdd_growing_season",
    "gdd_timeseries_cells",
    # drought
    "monthly_rain",
    "fit_spi_params",
    "spi_for_year",
    "cdd_growing_season",
]
