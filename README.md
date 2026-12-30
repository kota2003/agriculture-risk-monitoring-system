# Agriculture Risk Monitoring System

*A Multi-Method Research Framework for Australian Broadacre Cropping*

_Last updated: 2026-12-30 — Phase 06 (climate–yield statistical models) complete_

## Overview

This project quantifies how climate extremes translate into agricultural production risk across Australian broadacre regions, comparing six methodologically distinct approaches: climate indicator engineering, extreme value theory, statistical climate–yield models, machine learning, spatio-temporal modeling, and multi-method synthesis.

The framework is research-depth-first; an interactive monitoring layer (dashboard) is an optional final-phase output.

## Research Questions

1. Which literature-grounded climate extreme indicators (drought, heat, frost) most cleanly track yield variation in Australian broadacre regions?
2. What are the regional return periods of key climate extremes, and is there evidence of non-stationarity?
3. What is the statistical relationship between climate indicators and yield outcomes — both at the mean and in the lower tail (= "risk")?
4. Where do statistical, machine learning, and spatial–hierarchical methods agree in their risk characterizations, and where do they diverge?
5. How well does each method recover known historical drought / heatwave events as high-risk?
6. How does a commercial weather API (OpenWeather) compare to the gold-standard scientific dataset (SILO) when used as the climate input layer?

## Data Sources

| Source | Role | Coverage |
|---|---|---|
| **SILO** (Queensland DAF) | Primary climate (gridded daily, ~5km) | 1961–present |
| **BoM ACORN-SAT** | Homogenised long-term temperature reference | 1910–present |
| **ABARES** | Regional crop production statistics | 1990–present |
| **ABS Agricultural Census** | Region structure / weighting (SA2 level) | 5-yearly |
| **OpenWeather API** | Validation comparator (vs SILO) | 2022–2024 sample |

## Tech Stack

- **Python 3.12** (CPU-only stack)
- **Environment:** pip + venv
- **Core:** pandas, numpy, requests, pyyaml
- **Spatial / raster:** xarray, netCDF4, rasterio, geopandas, shapely, pyproj
- **Visualization:** matplotlib, seaborn
- **Extreme value analysis:** scipy, numpy (own estimators in `src/models/`)
- **Statistical models:** numpy (own estimators in `src/models/`), statsmodels
- **Machine learning (later phases):** scikit-learn, xgboost, lightgbm, shap
- **Code quality:** black, ruff, pre-commit

_Libraries are added Phase-by-Phase; see `requirements.txt` for the current runtime dependency set._

## Project Status

| Phase | Title | Status |
|---|---|---|
| Phase 00 | Scope & Setup | ✅ Complete |
| Phase 01 | Data Acquisition | ✅ Complete |
| Phase 02 | Data Quality & Cross-Validation | ✅ Complete |
| Phase 03 | Exploratory Analysis | ✅ Complete |
| Phase 04 | Climate Indicator Engineering | ✅ Complete |
| Phase 05 | Extreme Value Analysis | ✅ Complete |
| Phase 06 | Climate–Yield Statistical Models | ✅ Complete |
| Phase 07 | Machine Learning Models | Planned |
| Phase 08 | Spatio-Temporal Modeling | Planned |
| Phase 09 | Multi-Method Synthesis & Validation | Planned |
| Phase 10 | Communication Layer | Planned |

## Findings to date

**Climate extremes since 1961** ([notebook](notebooks/05_extreme_value_analysis.ipynb); medians over the 20 broadacre regions, 95% intervals)

- **Extreme heat at flowering has become much more frequent.** The hottest September–October day of a 1-in-20 season is 2.1 °C [0.5, 3.7] higher than in the climate of 1961; what was a 1-in-20 season now returns about every 5. The homogenised station record agrees.

  ![Change in the hottest September–October day of a 1-in-20 season between 1961 and 2024, by region](outputs/figures/readme_hottest_day_change.png)

  *Change in the 1-in-20 hottest September–October day, 1961 to 2024. Up in all 20 regions; the interval of a single region is typically as wide as its estimate, so regions are not ranked.*

- **Dry August–October periods are more frequent**: 16% of cell-seasons since 1991 against 7% expected without change, in the east and South Australia but not in Western Australia. An increase in severe twelve-month drought is not demonstrated, and the longest dry spell shows no change.
- **Seasons that are both hot at flowering and dry are more common**: 27% of region-seasons since 1991 against 11% expected without change.
- **Summer heatwaves are more intense**, by an amount that depends on the model (9 to 22 °C² in the Excess Heat Factor).
- **No claim is made about frost.** The gridded minimum temperature disagrees with the homogenised station record on the direction of change, so that trend is withheld.

**Climate and yield** ([notebook](notebooks/06_climate_yield_statistical.ipynb); wheat–sheep belt, 95% intervals)

- **The response of wheat to water is one-sided.** From a normal to a moderately dry season (SPI-12 from 0 to −1) yield is 39% [30, 47] lower; rainfall above normal adds almost nothing. Barley (36% [21, 45]) and canola (28% [14, 36]) show the same shape.

  ![Left: change in yield for one unit less twelve-month rainfall index, for three ranges of the index; right: change in yield for a season with more hot days at flowering, under several models. Wheat, barley and canola with 95% intervals](outputs/figures/phase06_s06_crops.png)

  *Left: yield falls steeply once the twelve months to October are drier than normal, and gains almost nothing above normal. Right: at the same rainfall, more hot days at flowering show no separate effect that holds across models.*

- **Wheat yield follows water; a separate effect of heat at flowering is not shown.** In the wheat–sheep belt, SPI-12 and SPI-3 remove 49% of the error in predicting seasons left out, and days above 30 °C in September–October add nothing to that. For a season one standard deviation hotter the estimate at the same rainfall is +4% [−5, +10], so losses of a few per cent remain possible. No larger effect was found in poor or in dry seasons. Barley gives the same answer; for canola most checks have a negative sign, without support. The rule for calling an effect supported was fixed before the model was fitted. An earlier version of this README reported a small negative association; it holds only for yield in tonnes, not for proportional differences. Frost counts show no separable association at regional scale.
- **Regions differ in their response to water.** It is strongest inland in the east and in South Australia and close to zero in the south of Western Australia, where rain in August–October matters more than the twelve-month total.
- **The climate change since 1961 corresponds to yields an estimated 12–15% lower, mainly through rainfall, but this is not demonstrated**: the interval for wheat runs from −34% to +9%. It assumes no adaptation and is not an attribution.
- **Whole-belt warming and drying.** Maximum temperature has risen in all 20 broadacre regions (~+0.2 °C/decade; +0.61 °C median between the 1961–1990 and 1991–2020 baselines) and annual rainfall has fallen in all 20 (~−7% median).
- **Yields are rising but the downside risk is large.** Wheat/barley/canola yields trend up ~+0.2–0.26 t/ha/decade despite the climate, yet a 1-in-10 year is only ~half the regional median — and yield variability concentrates in the drier, more climate-variable regions.
- **Rainfall drives year-to-year yield in the inland wheat belt.** With yields aligned to the season in which the crop grew, detrended annual rainfall and yield correlate at a median of +0.65 for wheat (+0.56 barley, +0.55 canola) across regions, strongest in the inland wheat–sheep belt and weak in high-rainfall and coastal regions. The lowest-yield seasons are the known droughts (2006, 2002, 1994, 2018). Maximum temperature relates negatively to yield but moves with rainfall, so the two have to be separated in one model, as above.
- **Climate indicators at ~5 km resolution, 1961–2024.** GDD, SPI, consecutive dry days, SPEI (from 1970), summer heatwaves (Excess Heat Factor), frost days, and hot and frost days in the flowering window are computed per grid cell and aggregated to regions. The SPEI was corrected in December 2026: its first version had no value in part of the cells and was too variable (`docs/methodology.md` §9.8).
- **Correction.** An earlier version of this README reported that annual climate was a weak predictor of yield. That came from joining each crop to the following year's climate (ABARES years are financial years ending) and has been withdrawn; see `docs/methodology.md` §8.4.
- **Optional crops (sorghum, cotton) excluded** on the evidence; coverage is locked to wheat/barley/canola for v1.0.

_All relations between climate and yield are associations. Modelling and validation continue in Phases 07–09._

## Installation

Reproducing the analysis from scratch:

```bash
git clone https://github.com/kota2003/agriculture-risk-monitoring-system.git
cd agriculture-risk-monitoring-system

# Windows
py -3.12 -m venv .venv
.venv\Scripts\activate

# macOS / Linux
# python3.12 -m venv .venv
# source .venv/bin/activate

pip install -r requirements.txt
```

For contributors (additionally):

```bash
pip install -r requirements-dev.txt
pre-commit install
```

## Project Structure

```
agriculture-risk-monitoring-system/
├── data/              # raw (gitignored) and processed datasets
├── docs/              # project_scope.md, methodology.md, findings.md (Phase 10)
├── notebooks/         # phase-aligned narrative notebooks
├── outputs/           # figures, tables, models
├── scripts/           # per-step analytical scripts
├── src/               # reusable Python modules
├── PROJECT_LOG.md     # append-only decision log
└── requirements.txt   # pinned runtime dependencies
```

## Documentation

| Document | Description |
|---|---|
| [`docs/project_scope.md`](docs/project_scope.md) | Full project scope (research questions, data, methods, phase plan) — v5.8 |
| [`docs/methodology.md`](docs/methodology.md) | Methods & conventions reference (populated through Phase 06) |
| [`PROJECT_LOG.md`](PROJECT_LOG.md) | Append-only decision log (audit trail) |

## Limitations and Future Work

The binding data constraint is the fixed set of ~20 broadacre AAGIS regions × ~35 reliable years; the mixed-resolution design (grid-level climate aggregated to region-level yield) is the deliberate response. Known caveats include ABARES survey error (reported per region), sparse ACORN-SAT coverage in a few broadacre regions, gridded minimum temperature that is not homogenised, and a pan-evaporation record whose changes differ in sign between neighbouring regions (SPEI is therefore used for sensitivity checks only). See `docs/project_scope.md` §12 and `docs/methodology.md` §9.4, §10.8 and §11.8 for detail.

## Author

[Kota](https://github.com/kota2003)
