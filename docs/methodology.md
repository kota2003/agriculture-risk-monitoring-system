# Methodology

*Agriculture Risk Monitoring System — Master research-grade portfolio project*

**Last updated:** 2026-12-30 (Phase 06 closure: Section 11 populated)
**Status:** Progressive document — Sections 1–11 (Phases 01–06) are populated; Sections 12–15 (Phases 07–10) are placeholders that will be filled as each phase executes.
**Companion documents:** `docs/project_scope.md` (v5.8); `PROJECT_LOG.md` (append-only decision log); `data/raw/manifest.yaml` (data provenance).

---

## 0. Purpose of this document

`methodology.md` records the **why** behind each methodological choice made across the project's lifecycle: which data sources were selected and why alternatives were rejected, which spatial and temporal units were chosen, which method families were prioritised, and which trade-offs were consciously accepted. It is the counterpart to `findings.md` (which will report the *what*) and to `PROJECT_LOG.md` (which records *decisions as they happen*, in append-only chronological order).

Where `PROJECT_LOG.md` is transactional (each entry documents one decision at the moment it was made), this document is the **synthesised, reader-facing narrative** of methodology across the whole project. Phase 10 will polish it into a stand-alone deliverable suitable for a working-paper appendix or a portfolio-facing "methods" section.

**Reading order.** New readers should start with `README.md`, then this document (skimming to the phases already executed), then `findings.md` for the results. Reviewers who wish to audit provenance should cross-reference `PROJECT_LOG.md` (for decision timing) and `data/raw/manifest.yaml` (for data-source metadata).

---

## 1. Overall research design

### 1.1 Framing

The project quantifies how climate extremes translate into agricultural production risk in Australian broadacre regions, using multiple methodological families side-by-side (statistical, extreme-value-theoretic, machine-learning, spatial-hierarchical). The framing is deliberately **breadth-across-methods** — complementing Project 4's depth-within-a-single-method (panel econometrics on education inequality).

The framing was refined across four scope revisions:
- **v1** (early draft): operational monitoring system with commercial weather API.
- **v2** (2026-05-09): research-depth-first, multi-method investigation.
- **v3** (2026-05-11): tech stack lockdown (pip + venv, Python 3.12).
- **v4** (2026-05-14): Master research-grade recalibration (mixed-resolution spatial design, observed-vs-derived discipline, MAUP robustness).
- **v5** (2026-07-09): Post-Phase 01 empirical reconciliation of seven findings from data acquisition.

See `docs/project_scope.md` Appendix C for the full revision history.

### 1.2 Multi-method commitment

Six methodological pillars are executed against a single integrated dataset:

1. Climate indicator engineering (grid-level).
2. Extreme value analysis (grid-level fit, region rollup).
3. Climate–yield statistical models (panel + quantile regression).
4. Machine learning models (RF / XGBoost / LightGBM + SHAP).
5. Spatio-temporal / hierarchical modeling.
6. Multi-method synthesis, including MAUP robustness and independent AGFD validation.

Cross-method comparison is the methodological contribution of the project. Places where methods agree strengthen substantive claims; disagreements are reported honestly as methodologically informative, not hidden.

### 1.3 Observed-vs-derived data discipline

A single explicit discipline threads through all data decisions: **derived (simulation-output) datasets are never used as training targets for other models.**

- **ABARES observed yields** (Farm Data Portal, per-typical-farm) are the training target for Pillars 3–5.
- **AGFD simulation outputs** (ABARES farmpredict model) are used only as an **independent Phase 09 validation benchmark**, never as training input or yield substitute.
- **OpenWeather API** is used as a **validation comparator against SILO** (Phase 02 study), never as a climate input for Pillars 3–5.

Using model outputs as ground truth for other models constitutes a circularity error and is explicitly forbidden. See `docs/project_scope.md` §2.5, §4.6.

---

## 2. Data-source selection (Phase 01)

Eight data sources are integrated. Each source's role, selection rationale, and known constraints are recorded in `data/raw/manifest.yaml`; this section summarises the *why* of each choice.

### 2.1 SILO gridded climate data (primary climate input)

- **Chosen because:** SILO is the Australian scientific gold standard for daily gridded climate: peer-reviewed methodology, continental coverage from 1889, native 0.05° (~5 km) resolution, publicly available under Creative Commons.
- **Alternatives considered and rejected:** ERA5-Land (global, but coarser at ~9 km and less locally calibrated); AWAP (older, being deprecated).
- **Grid-first commitment.** SILO is retrieved at native grid resolution and climate indicators are computed at grid resolution before any AAGIS-region aggregation. This preserves within-region heterogeneity that region-mean pre-aggregation would destroy.
- **Constraint discovered.** Pan evaporation (`evap_pan`) is effectively populated only from 1970 onward at continental extent, not 1961 like the other five variables. Downstream consequence: SPEI (which requires evap_pan) is constrained to 1970+.

### 2.2 BoM ACORN-SAT (homogenised station reference)

- **Chosen because:** ACORN-SAT is the BoM-maintained homogenised temperature record, used for cross-validating gridded products against direct station observations.
- **Constraint discovered.** 18 of the 112 nominally listed stations are permanently unavailable at the BoM hqsites endpoint (HTTP 404 across all zero-padding variants). Effective count = 94. Three of the 18 are in broadacre-relevant regions (008039 WA Wheatbelt, 008051 WA Wheatbelt margin, 073054 NSW Riverina); Phase 02 will assess the coverage impact on regional SILO validation.

### 2.3 ABARES Farm Data Portal (primary observed yield)

- **Chosen because:** ABARES FDP is the authoritative source of AAGIS-region-level annual broadacre commodity data (yield, area, production) with continuous coverage from 1990 to present.
- **Alternatives considered and rejected:** ABARES Australian Gridded Farm Data (AGFD) is a simulation output — see §2.6 below.
- **Critical semantic discovery.** FDP `Value` columns are **survey-weighted per-typical-farm averages**, not region or national totals. Verified empirically: national `Industry='All Broadacre'` wheat 2022 = 656 t/farm, which times ~55,000 broadacre farms ≈ 36 Mt ≈ published ABS national total.
  - `yield_t_ha = production_t / area_ha` remains dimensionally valid as per-farm-representative regional yield.
  - `area_ha` and `production_t` are per-typical-farm and require farm-count weighting for conversion to region totals; deferred to Phase 02 (`src/processing/abares_aggregation.py`).
- **Temporal constraint.** Scope v4 §3.3 originally specified 1980+ for yield modelling; FDP earliest year is 1990. Scope v5 §3.3 updated accordingly.
- **Region-key naming mismatch.** FDP identifies regions by text names (e.g., `'NSW Riverina'`) while the AAGIS shapefile uses 3-digit codes (e.g., `'123'`). Both encode 32 aligned regions; explicit mapping table required. Deferred to Phase 02 (`src/processing/region_aggregation.py`).

### 2.4 ABS Agricultural Census 2020-21 (SA2 cross-section)

- **Chosen because:** ABS Census provides the only SA2-granularity agricultural commodity data, needed for Pillar 4–5 region-importance weighting.
- **Structural constraint discovered.** The 2020-21 Agricultural Census was the **final** ABS Agricultural Census. Post-2020-21, ABS transitioned to a modernised pipeline (Levy Payer Register + satellite crop mapping), released annually from 2022-23, out of Project 5 v1.0 scope. Project 5 v1.0 freezes SA2 weighting at 2020-21 vintage.
- **Tier structure validated empirically.** SA2 commodity counts (wheat 394 > barley 367 > canola 255) confirm the intended `docs/project_scope.md` §3.2 crop tier structure.

### 2.5 ACLUMP land-use raster (cropping mask source)

- **Chosen because:** ACLUMP's catchment-scale land use raster is the definitive land-use classification for Australia, needed to construct the broadacre cropping-area mask that constrains SILO grid ingestion.
- **Cropping coverage verified.** ALUM class 3.3 "Cropping" occupies 5.131% of non-NODATA pixels across the continental raster, consistent with published Australian broadacre cropping area estimates.
- **Threshold sensitivity study.** Three mask thresholds (0.05, 0.10, 0.20 fraction of the SILO 0.05° grid cell classified as broadacre cropping) tested at s03. Primary threshold selected: 0.05 (t005), most permissive. Alternate thresholds persisted for Phase 02 sensitivity analysis.

### 2.6 AGFD (ABARES Australian Gridded Farm Data) — deferred to Phase 09

- **Ingestion timing.** AGFD is deferred to Phase 09 because its role is exclusively as an independent validation benchmark for the project's own Pillar 3–5 predictions, not as an ingestion for Pillars 1–8.
- **CRITICAL non-use commitment.** AGFD is model output (ABARES farmpredict simulation), not observation. Using it as a training target or yield substitute would be a circularity error. See `docs/project_scope.md` §4.6 for the explicit non-use commitment.

### 2.7 OpenWeather One Call 3.0 (validation comparator)

- **Role.** OpenWeather is used as a **validation comparator** against SILO for a methodological side-study (Phase 02 §5.6.4). NEVER a training input for Pillars 3–5.
- **Sample design.** 10 AAGIS region centroids (representative points, guaranteed inside polygon) × 1,096 daily records (2022-01-01 to 2024-12-31) = 10,960 daily records target. 100.0% acquired.
- **Cost containment.** Daily hard limit set to 11,000 calls in the OpenWeather dashboard; script soft-quota at 10,500. Total cost across two sessions: ~£11.40 (≈ AUD $22).
- **Regions selected.** 6 states, 5 climate types, all Wheat-Sheep zone except region 631 TAS (High Rainfall). See `data/raw/manifest.yaml` `sources.openweather.sampled_regions` for the full centroid list.

### 2.8 AAGIS regions (primary spatial unit)

- **Chosen because:** AAGIS is the ABARES sampling framework for the Farm Data Portal, making it the natural unit for matching yield data. AAGIS regions are a stable, published spatial partition of Australia.
- **Geometry validity issues.** The raw shapefile ships with self-intersecting rings and invalid ring orientations. Repaired via `shapely.make_valid()` at ingest; validity re-checked before persistence.

---

## 3. Spatial-unit strategy

### 3.1 Mixed-resolution design (scope v5 §3.6)

The project uses a mixed-resolution strategy rather than a single spatial unit. The core commitment:

- **Climate indicators** (Pillar 1) and **EVT** (Pillar 2) are computed at SILO grid resolution (~5 km) before any region-level aggregation. This avoids the information loss inherent in pre-aggregating temperature and rainfall to regional means.
- **Yield-linkage models** (Pillars 3, 4) are fit at AAGIS region level (the natural unit of the yield data). Grid-level climate enters as engineered features (means, quantiles, extremes within region) — preserving within-region heterogeneity in the feature set.
- **Spatio-temporal models** (Pillar 5) use AAGIS region as the primary level, with grid-derived neighbourhood structure.
- **MAUP robustness study** (Pillar 6) re-computes Pillar 3 / 4 results at GRDC agro-ecological zone aggregation (~21 zones) as the alternative unit; stability of headline findings is reported honestly.
- **ABS SA2** is used only for cross-sectional Pillar 4–5 weighting (where SA2 granularity is the only available source).

### 3.2 Why not single-unit? (Explicit design justification)

Most climate-impact studies pick one spatial unit (region, county, grid) and proceed without discussing the alternative. This project makes the unit choice visible and defended because:

- Each pillar has a natural scale; forcing all pillars onto one unit either destroys climate information (grid → region pre-aggregation) or introduces structural artefacts (region-level yield disaggregation).
- MAUP-vulnerability is a Master research-grade concern; committing to a single unit without robustness check is a reviewer-visible gap.

### 3.3 Region-key reconciliation across sources (Phase 02 task)

Three sources use three region-keying conventions:

- **AAGIS shapefile**: 3-digit hierarchical codes (`'121'`, `'322'`).
- **ABARES FDP CSV**: text names (`'NSW Riverina'`, `'QLD Western Downs and Central Highlands'`).
- **ABS Census**: `Region code` integer with different granularities (national / state / SA4 / SA3 / SA2).

Both AAGIS and FDP encode 32 structurally aligned regions but by different keys. Explicit mapping tables required for cross-source joins. Deferred to Phase 02 (`src/processing/region_aggregation.py`).

---

## 4. Temporal strategy

### 4.1 Hybrid temporal design (scope v5 §3.3)

Different phases use different temporal windows, justified per phase:

| Use | Period | Justification |
|---|---|---|
| Climate climatology baseline | 1961–1990 and 1991–2020 | WMO standard reference periods; needed for SPI/SPEI. |
| EVT (Pillar 2) | 1961+ for tmax/tmin/rainfall; 1970+ for evappan-derived indices | Long record for the tails: about 64 seasons, and no more than that however many cells are used (§10.3). Pan evaporation starts in 1970; SPEI enters the frequency analysis only, as a sensitivity (§10.5). |
| Climate–yield modelling (Pillars 3-5) | 1990–2024 (35 years) | ABARES FDP earliest year = 1990. Scope v4 originally specified 1980+; v5 §3.3 adjusted. |
| OpenWeather–SILO comparison (Phase 02) | 2022–2024 (3 years) | Cost-containment sample; sufficient for 3-year seasonal-cycle statistical power. |

### 4.2 Temporal alignment across sources (Phase 02 task)

SILO daily (1961–2024) vs ABARES annual (1990–2024, financial year ending) vs ABS 2020-21 cross-section vs OpenWeather daily (2022–2024). Yield modelling window bounded by ABARES (1990+); SPEI bounded by SILO evap_pan (1970+); OpenWeather comparison bounded by the 3-year sample window. Phase 02 §6.2 will implement the alignment.

**Year-alignment rule (Phase 03 s07).** ABARES labels a financial year by the year in which it ends (1989-90 → 1990), so the crop reported in yield year *Y* was grown in calendar year *Y − 1*. Every join between yield and climate therefore uses the growing-season year, `season_year = year − 1`, provided by `src/processing/crop_calendar.py`; the ABARES `year` column is kept unchanged alongside it. The growing window is April–October of *Y − 1* in every region (§9.1). The first version of the Phase 03 climate–yield analysis joined on the ABARES year and so paired each crop with the following year's climate; see §8.4.

---

## 5. Reproducibility commitments

### 5.1 Environment

- Python 3.12 (matching Project 4 for portfolio-wide runtime consistency).
- pip + venv (not conda). CPU-only stack. See `docs/project_scope.md` §9 for rationale.
- Environment reproduction: `py -3.12 -m venv .venv && pip install -r requirements.txt`.

### 5.2 Reproducibility level

- **Level 2** (`>=` constraints) during Phases 01–09.
- **Level 3** (pinned metadata) at v1.0 closure per `portfolio_finalisation_playbook.md` §8.

### 5.3 Determinism

- Project-wide seed `SEED = 42` in every script involving stochasticity.
- Multi-threaded BLAS / OpenMP ordering, floating-point summation across pandas versions are the known determinism boundaries.

### 5.4 Data reproducibility

- Data files are gitignored; the manifest is committed. A fresh clone can regenerate every raw and processed dataset by running the ingestion scripts, with the caveat that OpenWeather requires a paid One Call 3.0 subscription and API key.
- API keys stored in `.env` (gitignored), loaded via `python-dotenv`. `.env.example` provides a template.

### 5.5 Determinism boundaries acknowledged

- OpenWeather API responses are deterministic per (lat, lon, date), so re-runs produce identical results modulo API availability.
- SILO retrieval is a one-shot snapshot of the 2026-05-15 vintage.
- ABARES / ABS may refresh their public files; each refresh would invalidate exact reproducibility but leave the qualitative research design intact.

---

## 6. Engineering discipline

### 6.1 First-use dependency rule (scope v5 §11.7)

New runtime library additions to `requirements.txt` are staged in the same commit as the code that introduces them. Phase 01 additions:

- `openpyxl>=3.1` (s07, XLSX reading).
- `python-dotenv>=1.0` (s08, API key loading).
- `pyarrow>=15` (s08, Parquet persistence). Discovered mid-execution when the first Parquet write crashed with ImportError; corrective action documented in `PROJECT_LOG.md` s08 entry as an explicit scope §11.5 adaptive override.

### 6.2 Code-quality tooling

- `black` for auto-formatting (line length 88).
- `ruff` for linting (default rule set E, F).
- `pre-commit` orchestrates both via `.pre-commit-config.yaml`.
- `pyproject.toml` configures both and per-file-ignores E402 for `scripts/phase*.py` (deliberate `sys.path` injection pattern for `from src.*` imports).

### 6.3 Idempotency and atomic persistence

- All ingestion modules are idempotent: re-running skips already-completed items (per-file, per-record, or per-year depending on source).
- All persistence uses atomic write-and-rename (`.part` → final path) to prevent partial-file corruption on interruption.

### 6.4 Notebook discipline

Phase notebooks execute top-to-bottom on a fresh kernel without error. Every figure has an interpretation sentence beneath it. No leftover debug prints or commented-out code.

---

## 7. Phase 02 — Data Quality & Cross-Validation

Phase 02 reconciled Phase 01's raw data into analysis-ready inputs and cross-validated the sources before any Pillar analysis. Modules live in `src/processing/`; each is driven by a `scripts/phase02_s0X_*.py` orchestrator and covered by tests.

### 7.1 Region-key mapping (Task A)

The AAGIS GeoPackage carries both a 3-digit `class` code and a text `name`; the `name` values match the ABARES FDP `ABARES region` column exactly (32/32, zero orphans). The mapping (`region_aggregation.py`) is therefore read directly from the shapefile and validated (code well-formedness, `aagis == class` redundancy, state-prefix sanity, and name-set equality with the FDP). A latent Phase 01 diagnostic bug — `cross_check_aagis_region_names` selected the numeric code column instead of `name`, so it never validated name equality — was fixed (s03).

### 7.2 Per-typical-farm → region-total weighting (Task B)

ABARES FDP `Value` columns are per-typical-farm averages (Phase 01 finding #2). Extensive quantities (sown area, production) are converted to region totals by multiplying by the FDP **`Population`** variable (the survey's estimate of broadacre farms per region-year); `yield_t_ha` needs no weighting. `Population` was chosen over ABS Census SA2 counts because it is region-native, per-year, and internally exact: Σ_region(per-farm × Population) reconstructs the FDP national total to ratio 0.999–1.001.

**Survey-reliability RSE gate.** The ±5% reconstruction check is applied only to full-coverage years whose FDP national production RSE ≤ 20%. This operationalises the "survey-error tolerance" qualifier: early canola (1990–1993, RSE 22–88%, integer-rounded to 1–3 t/farm) is excluded. Consequently **canola's reliable yield window begins 1994** (wheat/barley 1990+; scope v5.1 §3.3).

### 7.3 SILO grid → region aggregation and the masking-flip fix (Task C)

Region climatologies are cos(latitude)-area-weighted means over each region's cropping cells (`silo_region_aggregation.py`); cell→region assignment is a cached point-in-polygon join, and grid indices are resolved by coordinate value (robust to axis ordering).

**Phase 01 s04 latitude-flip bug (found and fixed here).** `silo.py` had applied the cropping mask via a positional `assign_coords`; because the mask is latitude-descending and SILO data ascending, the mask was flipped north-south (only 7.9% of cropping cells retained data — WA wheat-belt sampled the Pilbara, Tasmania the tropical ocean). The fix aligns the mask by coordinate value (`reindex(method="nearest")`) and adds an `_assert_masking_sane` guard (latitude-centroid check, fail-fast). The full SILO archive (375 files, 13.38 GB) was regenerated from source.

### 7.4 Grid-vs-region consistency check (Task C, s04b)

Primary check is INTERNAL and fully reproducible: coverage/no-NaN, strong temperature–latitude correlation (corr(lat, tmax) = +0.887, tmin = +0.938), and the correct rainfall seasonality regime (Mediterranean-south winter-dominant → subtropical/monsoon-north summer-dominant). A SECONDARY external plausibility check compares region means to representative BoM station normals (Mildura, Merredin, Wagga; cited) — a region mean is expected to fall within the spread of in-region stations, not equal any one.

### 7.5 ACORN-SAT coverage impact (Task E)

The 112 ACORN-SAT stations (94 available / 18 unavailable) are assigned to AAGIS regions; broadacre regions with zero or a single available station are flagged as under-represented for direct SILO validation. QLD Eastern Darling Downs has no available station; four regions are sparse. The three broadacre-relevant unavailable stations degrade WA Wheatbelt (521/522) and NSW Central West (122).

### 7.6 OpenWeather–SILO comparison (Task D; scope §5.6.4)

Daily OpenWeather day-summary records are paired with SILO at the nearest cropping cell to each of the 10 centroids (2022–2024); tmax/tmin/rain compared directly, humidity via SILO-derived RH (Tetens, approximate). Bias = OpenWeather − SILO. OpenWeather tracks SILO temperature well (tmax corr 0.97, RMSE 1.9 °C; tmin corr 0.92, RMSE 2.6 °C; ~1–2 °C diurnal-range compression) but daily rainfall agreement is weak (corr 0.33) though unbiased — supporting SILO as the primary climate input and OpenWeather as a validation comparator only.

---

## 8. Phase 03 — Exploratory Analysis

Phase 03 established the baseline empirical understanding of climate and yield variation across the 20 AAGIS broadacre regions and resolved the optional-crop decision. Products live in `src/processing/` (`input_inventory`, `silo_climatology`, `yield_stats`, `climate_yield`, `optional_crops`) and `src/viz/` (`style`, `maps`), driven by `scripts/phase03_s0X_*.py` and rendered in `notebooks/03_exploratory_analysis.ipynb`. All statistics are descriptive; inference is Phases 05–06 and formal event validation is Phase 09.

### 8.1 Data inventory & EDA scaffolding (s01)

Verified the Phase 02 analysis-ready inputs — shapes, region-key alignment across the yield (region name) and climate (`aagis_code`) products, and joint presence of the 20 broadacre regions. Established the project's first notebook and a single visual system (Okabe-Ito colourblind-safe categorical, assigned in fixed order; single-hue sequential for magnitude; `RdBu_r` diverging with a neutral midpoint for signed change).

### 8.2 Regional climate climatology (s02)

**Decision (gate ①):** re-aggregate SILO region means over the FULL record (1961–2024; evap_pan 1970–2024) rather than align to the yield window — the full daily archive is already on disk, the superset serves both the EDA and later Pillar 2 EVT reuse, and it enables both WMO baselines. The monthly climatology is kept at 1991–2020 (seasonality is baseline-insensitive). Findings: max temperature rises in all 20 broadacre regions (~+0.2 °C/decade; +0.61 °C median between the 1961–1990 and 1991–2020 baselines); annual rainfall falls in all 20 (median −6.6%); interannual rainfall variability is highest in the dry interior/Mallee (CV up to 0.31) and lowest in the Mediterranean south-west (0.14); rainfall is winter-dominant in the south/west and summer-dominant in QLD. The evap_pan 1961–1990 baseline necessarily uses 1970–1990.

### 8.3 Yield trends & dispersion (s03)

**Decision (gate ②):** diagnostic-only — the survey RSE is reported as a data-quality caveat, not used to weight the descriptive statistics; inverse-RSE weighting is deferred to the Phase 06 regression models. Dispersion uses the *detrended* CV so the rising yield trend does not inflate the variability measure; regions with fewer than 10 reliable years (marginal High-Rainfall croppers) are flagged rather than mixed in. Findings: yields rise in ~17/19 adequate regions per crop (~+0.2–0.26 t/ha/decade) despite the warming-and-drying climate; lower-tail risk is large (a 1-in-10 year is ~45–60% of the regional median); detrended yield variability is lowest in the WA/SA wheat-belt (~0.20) and highest on the eastern/coastal margin (~0.84) — the same geography as rainfall variability.

### 8.4 Climate–yield linkage & historical-event sanity (s04)

Both yield and climate are detrended per region before correlating, so the strong yield trend and the climate trend cannot manufacture a spurious linkage. Climate is joined on the growing-season year (§4.2).

**Correction (2026-12-18, s07).** The first version of this analysis joined yield year *Y* to climate year *Y* and reported that annual climate was a weak year-to-year predictor of yield (median detrended rainfall–yield correlation ≈ −0.04) and that yields were above trend in the 2013/2017 heat years. Both statements were artefacts of the one-year offset and are withdrawn. The results below replace them.

**Results (aligned).** Year to year, annual rainfall tracks yield closely in most regions: median detrended correlation +0.65 for wheat (positive in 18 of 19 regions, above +0.5 in 13), +0.56 for barley, +0.55 for canola. The relation is strongest in the inland wheat–sheep belt (NSW Central West +0.80, VIC Wimmera +0.77, VIC Mallee +0.75) and weak in the high-rainfall and coastal regions (TAS +0.20; NSW Coastal −0.52 on 17 years). Annual maximum temperature relates negatively to yield (median −0.52 wheat, −0.44 barley, −0.61 canola), but rainfall and maximum temperature are strongly collinear year to year (median detrended r = −0.70 in wheat regions), so pairwise correlations cannot separate heat from water; that is left to the Phase 06 models. Across regions, rainfall CV and yield detrended CV are moderately related (+0.58 wheat, +0.56 barley, +0.47 canola; 14–19 regions per crop).

**Event sanity (gate ③ = A+).** The lowest broadacre-mean wheat seasons are 2006, 2002, 1994 and 2018, all recognised droughts. Mean detrended yield is below trend in the Millennium Drought seasons 2001–2009 (−0.16 to −0.32 t/ha across crops) and in 2018–2019 (−0.41 to −0.53). In the 2013/2017 heat years yields are near trend (−0.01 to −0.11), against +0.13 to +0.19 in non-event years; two seasons do not support a conclusion about heat. Formal cross-pillar event validation remains Phase 09.

**Consequence for Pillar 1.** Annual rainfall already carries much of the year-to-year signal. The growing-season, water-balance, heat and frost indicators are therefore justified by what they add beyond it (timing within the season, separating heat and frost from water supply, the lower tail), and that added value is to be tested in Phase 06 rather than assumed.

### 8.5 Optional-crop decision (s05)

**Decision (gate ④):** exclude both. **Cotton** on data grounds — the FDP regional file carries only `Cotton receipts ($)` (no area/production/yield), so a region-level yield-risk analysis is impossible; cotton is also irrigated, outside the rainfed-broadacre framing. **Sorghum** deferred to future work — yield is derivable (production ÷ area) but only 6 broadacre regions clear the 10-year bar (all QLD/N-NSW summer belt), median production RSE ~45 vs 19–32 for the core crops, and as a summer crop it would require its own Pillar 1 growing-season indicators. The binding data constraint is the fixed ~20 broadacre AAGIS regions × ~35 years (crop-independent); sorghum adds neither regions nor years, so crop coverage is locked to wheat/barley/canola for v1.0, with sorghum recorded as a summer-crop companion study for after the Phase 04 indicators exist.

### 8.6 Data quality (as characterised by the EDA)

Climate (SILO) is high and validated — full record, zero NaN after the Phase 02 masking fix, physically coherent signals; the only caveats are localized ACORN-SAT validation gaps (QLD Eastern Darling Downs no station + 4 sparse broadacre regions) and evap_pan starting 1970. Yield (ABARES) is moderate and survey-limited — substantial production RSE (median 19 wheat to 32 canola, p90 ~60) and sparse coverage in marginal High-Rainfall coastal regions; the core Wheat-Sheep regions with full 35-year series are reliable. The mixed-resolution design (grid climate → region yield) is the deliberate response to the region-limited yield data, and is sufficient for the multi-method pillars — Pillar 4 (ML, ~650 wheat samples) being the tightest, mitigated by spatial-blocked cross-validation.

---

## 9. Phase 04 — Climate Indicator Engineering

All indicators are computed per SILO grid cell on the cropping mask (t005 threshold, 28,577 mapped cells) and only then aggregated to AAGIS regions by cos(latitude)-weighted mean (scope §3.6, §5.1). Region series cover the 30 SILO-covered regions (20 broadacre and 10 Pastoral); broadacre analyses filter to the 20. Shared definitions (growing windows, SILO loader, cell map, weights) live in `src/indicators/_base.py`.

### 9.1 Growing windows

April–October in every region, Queensland included. The three crops of this project are winter crops in Queensland too. Two windows around flowering are used for daily temperature: September–October for heat and August–October for frost.

*Correction (Phase 05 s02).* Earlier versions of this section, and comments in the Phase 04 scripts, gave September–February for Queensland (region codes 3xx). That window is defined in `_base.py` but was never applied: GDD, CDD and season frost days were computed for April–October everywhere. No output changed.

### 9.2 Indicator definitions as implemented

| Indicator | Definition | Baseline | Years |
|---|---|---|---|
| GDD | Sum over the growing window of max(T_mean − 0 °C, 0) | none | 1961–2024 |
| SPI-3, SPI-12 | k-month rainfall totals from a continuous monthly series; zero-adjusted Gamma fitted per cell and calendar month (Thom's estimator); H(x) = q + (1 − q)·G(x); SPI = Φ⁻¹(H) | 1961–1990 | 1961–2024 (SPI-12 from 1962) |
| CDD | Longest run of days with rainfall < 1 mm in the growing window | none | 1961–2024 |
| SPEI-3, SPEI-12 | k-month totals of D = rainfall − pan evaporation; generalised logistic fitted per cell and calendar month by unbiased probability-weighted moments (Beguería et al. 2014). For positively skewed totals this is the three-parameter log-logistic of Vicente-Serrano et al. (2010). Totals beyond the end of the fitted distribution get ±4.753, the bound also used for SPI | 1970–1999 | 1970–2024 |
| EHF heatwave days | Nairn & Fawcett (2015): T95 = 95th percentile of daily T_mean, all days pooled, per cell; for each three-day period (TDP), EHI_sig = T3day − T95, EHI_accl = T3day − mean of the 30 days before the TDP, EHF = EHI_sig × max(1, EHI_accl); every day of a TDP with EHF > 0 is a heatwave day. Stored as monthly heatwave-day counts and monthly maximum EHF | 1971–2000 | 1961–2024 |
| Hot days at flowering | Days with T_max > 30 °C in September–October (32 °C and 34 °C kept for sensitivity) | none | 1961–2024 |
| Frost days at flowering | Days with T_min < 2 °C (and < 0 °C) in August–October | none | 1961–2024 |
| Frost days (season) | Days with T_min < 2 °C in the growing window | none | 1961–2024 |

Pan evaporation stands in for potential evapotranspiration in SPEI; this is a simplification imposed by the variables retrieved and it bounds SPEI to 1970 onward. The SPEI baseline (1970–1999) differs from the SPI baseline (1961–1990) for the same reason, so SPI and SPEI values are not on an identical reference.

### 9.3 Validation performed

Internal checks only. SPI-3 over all years: mean −0.10, std 1.07; SPI-12: mean −0.08, std 0.97. SPEI over the baseline: SPEI-3 mean 0.00, std 0.98; SPEI-12 mean 0.00, std 0.98. Every indicator is tested for a value in every mapped cropping cell (`tests/test_indicator_coverage.py`). The EHF threshold (T95) ranges 17.5–33.1 °C; broadacre-mean heatwave days fall almost entirely in November–March (January 9.2, February 6.9, December 4.8 days; zero from May to September), as the source definition implies, and summer totals rise from about 19 days per summer in the 1960s to 33 in the 2010s. Hot days at flowering average 5.5 per season across broadacre regions (4.5 in the 1960s, 7.4 in the 2010s), from none in Tasmania to 20 in the Queensland Western Downs. The driest October SPEI-3 years are 2019, 2006, 2023 and 2002 and the wettest 2022, 1975 and 2010, matching the known record. Frost days are highest in the NSW Tablelands (75 per season), Tasmania (50) and the Riverina and Central West (41), and zero in the tropics. No comparison against published SPI/SPEI or BoM heatwave products has been made; that gap is open.

### 9.4 Known limitations

- **EHF is a summer heatwave measure, not a crop-stage heat index.** Its threshold is a year-round percentile, so heatwaves are confined to the summer half-year (the source paper states this). Until Step 06 the implementation used the 90th percentile over 1961–1990, counted only the last day of each positive three-day period, and was summed over April–October, where it is essentially zero in the wheat belt. It now follows the source definition and is kept for the extreme-value work on summer heat (Phase 05). One simplification remains: SILO's daily maximum and minimum for the same date are averaged, whereas the source pairs a day's maximum with the following morning's minimum.
- **Flowering window is fixed.** September–October (heat) and August–October (frost) are applied everywhere. Flowering is earlier in the north and later in the south and in high-rainfall zones; no regional or sowing-date phenology is modelled. Screen temperature stands in for canopy temperature.
- **The 30 °C heat threshold was fixed in advance** from the heat-stress literature on wheat reproductive development, with 32 °C and 34 °C stored for sensitivity; it was not selected by its correlation with yield (§9.7).
- **Frost is not separable from drought at this scale.** Dry seasons have clear, cold nights. Flowering-window frost counts show no association with regional yield once rainfall is allowed for (§9.7). Frost damage is also local (topography, canopy conditions), which a regional mean of screen temperature cannot resolve. No claim about frost damage is made from these series.
- **Within-region distributional summaries** exist for GDD, CDD and SPI (p10, p25, p75, p90, std) and for the flowering-window counts (p10, p50, p90, std); SPEI, EHF and season frost carry the regional mean only.
- **SPEI depends on pan evaporation, and is used for sensitivity checks only.** Pan evaporation has changed with opposite signs in neighbouring regions (§10.5). The clearest case is the Eyre Peninsula (421): its October SPEI-12 is lowest in 2008 (−3.7) and 2007 (−3.4), two seasons that are not among its five driest by SPI-12, and in mid-2008 the regional mean lies near the bound of the index. This cannot be told apart from a change in how evaporation was observed or interpolated. The correction described in §9.8 does not touch it.
- **Minimum temperature in SILO is not homogenised (Phase 05 s04a).** Against the homogenised station record, the coldest August–October night in SILO is about 1.5 °C too warm in the 1960s and 0.3 °C in the 2020s (§10.6). Frost-day counts carry this drift: a trend in them is not evidence of a change in climate.
- **Daily EHF grids are not stored** (about 1.5 GB per year); monthly heatwave-day counts and monthly maximum EHF are kept, so any seasonal or annual block can be formed later.

### 9.5 Computation note

Masked SILO files still carry the full continental grid (681 × 841 cells). Indicator code that materialises that grid for many years does not fit in memory, so indicators that need many years of daily data work on the finite cells only, in float32, reading time in 73-day blocks that match the files' chunking (`_base.read_cells`).

Every region series is produced by one function, `_base.RegionAggregator`: cells are matched once to the nearest grid point; for each region the mean is cos(latitude)-weighted over cells with a finite value, and percentiles and the standard deviation are unweighted over the same cells. Persisted indicator files are read with timedelta decoding switched off (`_base.open_indicator_dataset`), because count indicators carry `units = "days"` and some xarray versions would otherwise convert them to nanosecond durations. The region × growing-season table that joins indicators to yields is built in one place, `src/processing/feature_panel.py`.

### 9.6 Deferred

Mask-threshold sensitivity (t005 against t010 and t020) is deferred to the Phase 09 robustness study.

### 9.7 Do the indicators add information beyond rainfall? (descriptive)

Each indicator's region series is joined to ABARES yield on the growing-season year (§4.2). Per region, yield and indicator are linearly detrended and correlated (r); the partial correlation removes the linear effect of annual rainfall and October SPI-3 from both first. Medians across regions (wheat 18, barley 19, canola 14 regions with at least 20 seasons; `scripts/phase04_s06b_indicator_yield.py`, `outputs/tables/s06_indicator_yield_summary.csv`):

| Indicator | Wheat r | Wheat partial | Barley partial | Canola partial | Regions with negative partial (wheat) |
|---|---|---|---|---|---|
| Annual rainfall (control) | +0.66 | — | — | — | — |
| SPI-12, October | +0.69 | +0.25 | +0.27 | +0.09 | 22% |
| SPEI-3, September | +0.68 | +0.19 | +0.19 | −0.05 | 33% |
| CDD, April–October | −0.42 | −0.09 | −0.13 | −0.11 | 89% |
| Hot days > 30 °C, September–October | −0.52 | −0.18 | −0.17 | −0.24 | 78% |
| Hot days > 34 °C, September–October | −0.41 | −0.13 | −0.12 | −0.11 | 76% |
| Frost days, April–October | −0.37 | −0.18 | −0.18 | −0.19 | 83% |
| Frost days < 2 °C, August–October | −0.30 | −0.08 | −0.01 | +0.04 | 67% |
| EHF heatwave days, April–October | −0.12 | −0.08 | −0.02 | −0.04 | 67% |
| GDD, April–October | −0.21 | −0.06 | −0.08 | −0.07 | 72% |

Reading, with its limits:

- **Rainfall dominates.** The drought indices correlate with yield about as strongly as annual rainfall does. SPI-12 at October keeps a positive partial correlation for wheat and barley, which suggests the November–October accumulation fits the crop year better than the calendar-year total; this is a hint about timing, not a tested result.
- **Heat at flowering carries a small, consistent signal beyond rainfall**: the partial correlation is negative in about four regions out of five for all three crops (−0.17 to −0.24). It is the heat indicator taken forward. *Tested since (Phase 06 s03, PROJECT_LOG): not supported for wheat. The correlation is found with yield in t/ha only; with log yield it is −0.04, and the pooled model gives no separate effect of heat at given water.*
- **Frost gives no usable signal.** Flowering-window frost vanishes once rainfall is allowed for. The season-long frost count keeps a partial correlation near −0.18, but most April–July frosts fall before the sensitive stage, so this more plausibly reflects cold, dry, clear-sky winters, or dryness the two rainfall controls miss, than frost damage.
- **EHF is unrelated to winter-crop yield**, as its definition implies.
- These are pairwise statistics on about 35 seasons per region, with thirteen series examined and no adjustment for multiple comparisons; rainfall and heat are strongly collinear and the partial correlation assumes linear effects. They rank candidates for Phases 05 and 06. They do not establish effects.
- The SPEI-3 row was computed again after the correction of §9.8 (barley partial +0.24 before, canola −0.01). All other rows are unchanged.

### 9.8 Correction of the SPEI (Phase 04 s08)

The first version of the SPEI had two faults. Both are corrected; SPI and the other indicators are not affected.

**Missing values.** The log-logistic has a solution only for positively skewed totals. Cells without one had no value in any season, and in the fitted cells a total below the lower end of the distribution was blank although it was the driest of all. A regional mean is taken over the cells that have a value, so the gaps did not show. Share of broadacre cell-seasons without a value (`outputs/tables/phase04_s08_spei_coverage_*`):

| Series | Before | Worst region | Regions with more than half blank | After |
|---|---|---|---|---|
| SPEI-3, September | 44.8% | 99.8% (223) | 9 of 20 | 0 |
| SPEI-3, October | 33.7% | 96.8% (122) | 4 of 20 | 0 |
| SPEI-12, October | 16.9% | 93.1% (321) | 3 of 20 | 0 |

The generalised logistic, of which the log-logistic is the positively skewed part, is defined for either sign.

**Biased spread.** The moments were estimated with plotting positions, (*i* − 0.35)/*n*, as in the original formulation of the index. With these the L-scale changes when a constant is added to the data, by 0.3/*n* times that constant. Twelve-month totals lie far from zero, near −1,000 mm in the median broadacre region, so the L-scale came out about 10 mm too small there and the index too variable. The authors of the index recommend unbiased moments instead (Beguería et al. 2014), which do not have this fault. Broadacre cells, range over the calendar months (`outputs/tables/phase04_s08_spei_estimator.csv`; both estimators applied to all cells):

| | Baseline std | Baseline share at or below the 1-in-20 level |
|---|---|---|
| SPEI-3, plotting positions | 1.02–1.25 | 5.7–9.4% |
| SPEI-3, unbiased | 0.98–0.99 | 3.6–5.1% |
| SPEI-12, plotting positions | 1.13–1.20 | 7.9–9.8% |
| SPEI-12, unbiased | 0.98 | 4.3–5.1% |

**Checks.** With the former estimator the new code reproduces the 30.1 million values of the former grids (largest difference 2.2e-06 where the index is within ±3, 1.9e-05 beyond). Between the former and the corrected regional series the correlation is 0.925 or more in every broadacre region and month. As a sensitivity to the bound, holding every cell within ±3 changes the regional mean by at most 0.42 for September SPEI-3 and 0.72 for October SPEI-12; the largest effect in any month is 1.7, on the Eyre Peninsula (§9.4).

---

## 10. Phase 05 — Extreme Value Analysis

Results are shown in `notebooks/05_extreme_value_analysis.ipynb`. The design was committed before any fit (PROJECT_LOG, Phase 05 Steps 01 and 04), and so was the code of the frequency and threshold analyses; choices made after seeing a result are marked as such in the log.

### 10.1 Variables

| Variable | Block | Treatment |
|---|---|---|
| Hottest day (TXx) | September–October | GEV; GPD at sampled cells |
| Coldest night (TNn), fitted as the maximum of −T_min | August–October | GEV; GPD at sampled cells |
| Longest dry spell (CDD) | April–October | GEV; GPD at sampled cells |
| Maximum EHF | July–June | GEV (daily EHF is not stored, so no GPD) |
| SPI-12, SPI-3, SPEI-12 at October | — | frequency below the baseline 1-in-20 level |
| Hot-day and frost-day counts | — | not fitted |

**Why SPI and SPEI are not fitted.** An index value is already a probability statement: its 1-in-20 level is −1.645 by construction, so a return level would restate the definition. **Why day counts are not fitted.** A count is not the maximum of a block, and many cells have seasons with none.

**Screening.** Every candidate went through one rule, fixed beforehand: at least 90% of broadacre cells eligible (50 or more blocks, fewer than 10% on a hard bound) and at most 15% of those with a probability-plot correlation below the 5% point simulated for their shape. The four fitted variables pass; the counts fail (47% and 74% eligible); the seasonal minimum of SPI-3 passes and is excluded for the reason above.

### 10.2 Stationary fits

Each cell has its own location and scale, estimated by L-moments. The shape is estimated once per region from the mean L-skewness of its cells, because 64 seasons determine a shape poorly. Whether a region's cells can share a shape was tested against both independent and correlated cells; 7 of 80 region–variable pairs failed and keep cell-wise shapes. The choice moves the 20-season level by at most 3.4% of its interval width.

Two products are kept apart: the **typical cell** (mean of the cells' levels) and the **region season** (level of the regional mean series, the one to set beside regional yield).

Levels are given for 10, 20 and 50 seasons and describe the average climate of 1961–2024.

### 10.3 Uncertainty

Whole seasons are resampled, keeping all cells of a season together (1,000 samples, 95% percentile intervals). Neighbouring cells share their weather, so adding cells steadies an estimate but does not add seasons. Broadacre summaries use the same resampled seasons in every region.

### 10.4 Change over time

Location linear in calendar year (main model); location and log-scale linear in year (second model). Both are reported and neither is selected by its fit. Up to 100 cells per region enter an independence likelihood after standardisation by their own mean and L-scale. The result is the difference between the climates fitted at the first and last season, summarised as the median over the 20 broadacre regions.

| Variable | Change in the 20-season level | Second model | The old 1-in-20 level returns every |
|---|---|---|---|
| TXx | +2.1 °C [0.5, 3.7] | +2.1 °C [0.5, 4.3] | 5.1 seasons [2.3, 13.0] |
| Maximum EHF | +8.9 °C² [1.7, 16.0] | +22.4 °C² [6.3, 41.4] | 10.8 seasons [5.7, 16.8] |
| CDD | +0.1 days [−2.1, 3.0] | +2.2 days [−4.8, 9.0] | 19.0 seasons [14.0, 26.8] |

For EHF the direction is common to both models and the size is not.

### 10.5 Drought frequency

The share of cell-seasons at or below −1.645 is compared between the seasons up to 1990 and from 1991. SPI-12 was named the main index beforehand.

"No change" is not 5%. The baseline level is itself estimated from about 30 seasons, so later seasons fall below it more often even in an unchanged climate. The reference is the mean over 1,000 random orders of the seasons, with the level estimated again each time; it does not assume that the fitted distribution is right in the dry tail, which a simulation from that distribution would.

| Index | From 1991 | Expected | 95% range, random order |
|---|---|---|---|
| SPI-12 (main) | 9.5% | 6.4% | 2.4–11.4% |
| SPI-3, August–October (second) | 16.2% | 7.1% | 2.1–13.7% |

An increase in twelve-month drought at this level is not demonstrated (for a more moderate level see §10.10). Dry August–October periods have become more frequent, in the east and South Australia and not in Western Australia. SPEI-12 rises too (10.5% against 5.1% expected, 95% range 1.5–9.4%) but is not used as support: it follows changes in pan evaporation that have opposite signs in neighbouring regions. The SPEI-12 figures were computed again after the correction of §9.8 (16.1% against 8.1% before); the reading is the same.

### 10.6 Results withheld: the coldest night

SILO shows slightly colder extremes, against the direction recorded in advance. The same model was fitted to the homogenised station record (ACORN-SAT) and to SILO at the same places: +0.83 °C against −0.66 °C at 27 stations, with a gap that closes from 1.5 °C (1960s) to 0.3 °C (2020s). For the hottest day the two records agree (+2.50 and +2.13 °C at 29 stations). SILO interpolates observations that are not homogenised. No statement about a change in frost risk is made, and the stationary TNn levels are uncertain by about 1 °C beyond their intervals. EHF uses minimum temperature as well, so its rise may be understated; this was not checked.

### 10.7 Check against peaks over threshold

GPD fits at 192 cells (9 or 10 per region) to events above the 95th percentile of the window's days or dry spells, compared at the 20-season level. A difference below a quarter of the interval width was called agreement beforehand. TXx (−0.13 °C, 7% of the width) and CDD (−0.07 days, under 1%) agree. TNn differs by +0.23 °C (24%), just inside the limit, but in 62.5% of the cells the observed record lies beyond the fitted GPD end, against 1.6% for the GEV; the comparison is a weak check there and is not counted as support.

### 10.8 Limits

- About 64 seasons carry all the information. In a single region a trend is typically as uncertain as it is large; regions are not ranked.
- Seasons are treated as exchangeable around the trend. Droughts lasting several years are not represented.
- A straight line in time describes the record and is not a projection.
- No homogenised rainfall or evaporation record was available to check CDD, SPI or SPEI.
- CDD measures dry-spell length and is not a measure of drought: the known drought seasons are not consistently among its longest.
- No statement about yield is made. Whether these extremes add information beyond seasonal rainfall is for Phase 06, whose heat predictor remains the count of days above 30 °C, fixed in advance.

### 10.9 Software

`scipy` and `numpy` only. `pyextremes` was planned and not used: the design needs fits vectorised over cells and a likelihood pooled over cells. Modules: `src/models/evt.py`, `block_maxima.py`, `evt_screening.py`, `evt_stationary.py`, `evt_trend.py`, `evt_checks.py`, `drought_frequency.py`, `pot.py`, `compound.py`.

### 10.10 Hot and dry seasons together

Region series, 1962–2024 (`outputs/tables/phase05_s06_*`). A season is *hot* when the region's days above 30 °C in September–October reach their 80th percentile of the baseline (1961–1990; 29 seasons, as SPI-12 starts in 1962), *dry* when October SPI-12 is at or below its 20th percentile, and compound when both. Tasmania is left out: the 80th percentile of its hot days is zero. The reference for "no change" is that of §10.5, with all regions following the same random order.

| Share of region-seasons from 1991, 19 broadacre regions | Observed | Expected | 95% range, random order |
|---|---|---|---|
| Hot | 46% [34, 57] | 22% | 12–35% |
| Dry | 38% [29, 48] | 22% | 11–35% |
| Hot and dry | 27% [19, 35] | 11% | 4–20% |

- **Hot and dry seasons are about two and a half times as frequent as expected without change.** In the wheat–sheep zone alone the figures are 27% against 11%, range 4–22%. Eight of 19 regions lie above their own range. By number of regions, the most widespread were 2019 (17 regions) and 2006 (15), followed by 1965, 2007 and 2014 (13 each).
- **Dry seasons, and how this fits with §10.5.** At this moderate level dry seasons are more frequent than the range allows over the broadacre regions, but not in the wheat–sheep zone alone (37%, range 11–37%). The fall in SPI-12 along its linear trend has an interval that includes zero (−0.42 [−0.95, 0.16] from 1961 to 2023). An increase in severe twelve-month drought, at the 1-in-20 level and the main question of §10.5, remains not demonstrated. The levels, the unit (region instead of cell) and the summary (all region-seasons instead of the median region) differ between the two analyses.
- **Heat and dryness go together.** In 1989–2023, 72% of dry region-seasons were also hot, against 29% of the others.

**What this means for the yield models.** After removal of the trends, SPI-12 and SPI-3 explain 43% of the variation in hot days in the wheat–sheep zone in 1989–2023 (variance inflation 1.75, so a standard error about 1.3 times what it would be with independent predictors). Of its 420 region-seasons, 87 are hot and not dry, spread over 24 seasons. A heat coefficient at given water supply can therefore be estimated. Hot seasons that are also wet are nearly absent, so nothing can be said about heat under ample water.

**Change in the predictors** along the linear trend from 1961 to 2023, wheat–sheep zone: hot days +5.4 [2.7, 8.1] (up in all 12 regions), SPI-12 −0.41 [−1.03, 0.26], SPI-3 −0.70 [−1.41, 0.07].

---

## 11. Phase 06 — Climate–Yield Statistical Models

Design, checks and decision rule were fixed in `PROJECT_LOG.md` (Phase 06, Step 01) before any model was fitted to yield. Results as a narrative: `notebooks/06_climate_yield_statistical.ipynb`. All relations are associations.

### 11.1 Sample

| Crop | Regions | Region-seasons | Growing seasons |
|---|---|---|---|
| Wheat | 12 | 420 | 1989–2023 |
| Barley | 12 | 420 | 1989–2023 |
| Canola | 10 | 301 | 1993–2023 |

The main sample is the wheat–sheep zone regions with at least 20 seasons. High-rainfall regions enter a check (C7) and the regional estimates. Yields join on the growing season (§4.2). The outcome is the logarithm of yield; two canola seasons with zero yield are left out of the logarithmic models and kept in the check on yield itself (C5) and in the Poisson check (C6). The main model is not weighted by survey error, because the error is largest in poor seasons, which are the ones of interest.

### 11.2 Main model

log(yield) = region intercept + region linear trend + β₁·SPI-12(October) + β₂·SPI-3(October) + β₃·hot days + error, with hot days the regional mean number of days above 30 °C in September–October.

- **Region trends instead of season effects.** Season effects remove everything common to a season, which includes the shared droughts. They serve as a stricter check (C1, C2).
- **SPI-3** is included so that the heat coefficient is not read from the dryness of the same weeks.
- **SPEI** serves one check only (§9.8).

### 11.3 Uncertainty

Regions share their weather, so whole seasons are resampled with all their regions (1,000 samples), once as single seasons and once in blocks of two; the wider percentile interval is reported. On synthetic outcomes with a known coefficient these intervals covered it in 94.2–94.6% of the cases in the four deciding scenarios. Standard errors clustered by region, planned at first, are not used: twelve clusters are too few.

### 11.4 Rule and result for heat

Heat is called *supported* if its interval is below zero, the sign holds with season effects, at least half of the effect is kept when the response to water is flexible, 15 of 18 named checks are negative, and the weather of the following season shows nothing (placebo).

| | Wheat | Barley | Canola |
|---|---|---|---|
| Verdict | not demonstrated | not demonstrated | direction only |
| Yield, one standard deviation more hot days | +3.8% [−5.5, +10.5] | +3.4% [−6.8, +11.5] | −0.1% [−10.2, +6.6] |
| The same with region and season effects | −1.3% [−9.0, +6.0] | −3.5% [−12.1, +5.0] | −7.5% [−14.8, −0.4] |
| Negative checks of 18 | 5 | 6 | 11 |

- **Not demonstrated does not mean harmless.** For wheat the intervals of the main model and of C1–C15 reach losses of 4–9%.
- **Canola** meets "direction only" weakly: its main estimate is close to zero, so half of it is easily kept.
- **The association of §9.7** (partial correlation −0.18 for wheat) is reproduced, and holds for yield in tonnes only (−0.04 for log yield).
- **Three secondary tests for wheat** (better prediction, a larger effect in poor seasons, a larger effect in dry seasons; Holm correction): none supported. Neither is any for barley or canola.

### 11.5 Response to water

| Change in yield | Wheat | Barley | Canola |
|---|---|---|---|
| SPI-12 from +1 to 0 | −1% [−11, +6] | +1% [−10, +8] | +3% [−12, +17] |
| SPI-12 from 0 to −1 | −39% [−47, −30] | −36% [−45, −21] | −28% [−36, −14] |
| SPI-12 from −1 to −2 | −32% [−49, −15] | −36% [−55, −18] | −17% [−42, +18] |

Yield falls once the twelve months are drier than normal and gains almost nothing when they are wetter. In seasons left out of the fit, SPI-12 and SPI-3 remove 49% of the squared error for wheat and 39% for barley and canola, against the trend alone. Hot days add nothing.

### 11.6 Regions

The model is fitted per region and the coefficients are drawn towards their mean by a random-effects estimate, repeated on every draw of seasons. Differences between regions are judged by Cochran's Q against its distribution under common coefficients. The interval of the between-region standard deviation, as designed, was replaced before the run, because on synthetic data without differences it excluded zero in 25% of the cases.

For wheat the responses to SPI-12 and SPI-3 differ between regions (p = 0.002 each), the response to heat does not (p = 0.19), and no region has a heat interval that excludes zero. Regions are not ranked. For barley the heat response differs (p = 0.003), mainly between the two zones; barley is a minor crop in the high-rainfall zone and its survey errors there are large.

### 11.7 The change in climate since 1961 in yield terms (exploratory)

The seasons of each region are moved along the linear trend of the three predictors to the level of 1961 and of 2023, and the expected yields are compared.

| Mean over regions | Wheat | Barley | Canola |
|---|---|---|---|
| Hot days | +5% [−8, +15] | +4% [−9, +17] | 0% [−12, +8] |
| Rainfall | −16% [−36, +6] | −16% [−36, +6] | −14% [−32, +4] |
| Together | −12% [−34, +9] | −12% [−35, +8] | −15% [−35, +3] |

No loss is demonstrated. The response to water is firm; the trend in rainfall is not (§10.10). The figures assume that the response to a season holds for a lasting change, without adaptation. They are neither an attribution nor a forecast.

### 11.8 Limits

- About 35 seasons carry the information, and a few droughts carry the poor seasons.
- Hot seasons are mostly dry; hot and wet seasons are nearly absent, so nothing is known about heat under ample water.
- The flowering window is fixed for the country, and regional mean air temperature stands in for the temperature of the crop.
- SPI is standardised within regions: one unit stands for different amounts of rain. The one-sided response may account for part of the differences between regions, whose models are linear.
- No other heat threshold, window or index was searched for after the result.

### 11.9 Software

`statsmodels` is the reference in the tests. The estimates come from the project's own code (`src/models/yield_model.py`, `season_bootstrap.py`, `yield_tail.py`, `regional_effects.py`, `hazard_yield.py`), which applies one set of draws to all models. `linearmodels` is not used.

---

## 12. Phase 07 — Machine Learning Models

*Placeholder — this section will be populated at Phase 07 completion. Planned content:*

- Model choice: Random Forest, XGBoost, LightGBM; consideration of quantile gradient boosting.
- Feature engineering from grid-level climate: means, quantiles, extremes preserved.
- Spatial blocked cross-validation vs time-blocked CV.
- SHAP interpretability analysis and comparison to Pillar 3 statistical findings.

---

## 13. Phase 08 — Spatio-Temporal Modeling

*Placeholder — this section will be populated at Phase 08 completion. Planned content:*

- Multilevel model specification (region random effects, year random effects).
- Moran's I diagnostics for spatial autocorrelation.
- Spatial weight matrix construction from grid-level adjacency vs region centroids.
- Comparison to non-spatial baselines.

---

## 14. Phase 09 — Multi-Method Synthesis & Validation

*Placeholder — this section will be populated at Phase 09 completion. Planned content:*

- Method-agreement analysis: side-by-side risk maps, agreement metrics.
- MAUP robustness study: Pillar 3 / 4 re-computed at GRDC zone aggregation.
- Historical-event recovery: Millennium Drought (2001–2009), 2018 drought, notable heatwaves.
- AGFD independent validation: side-by-side maps vs project modelled outputs, agreement metrics, methodological discussion.

---

## 15. Phase 10 — Communication Layer

*Placeholder — this section will be populated at Phase 10 completion. Planned content:*

- README polish targeting recruiter 5-minute scan + engineer 30-minute audit.
- `findings.md` narrative structure and substantive-conclusion framing.
- This `methodology.md` document polished into a stand-alone appendix.
- Optional React dashboard decision (per `docs/project_scope.md` §7.3).

---

## Appendix A — Notation and abbreviations

- **AAGIS**: Australian Agricultural and Grazing Industries Survey (ABARES).
- **AGFD**: Australian Gridded Farm Data (ABARES farmpredict model outputs).
- **AWAP**: Australian Water Availability Project (older gridded product; deprecated).
- **ABARES**: Australian Bureau of Agricultural and Resource Economics and Sciences.
- **ABS**: Australian Bureau of Statistics.
- **ACLUMP**: Australian Collaborative Land Use and Management Program (ABARES).
- **ACORN-SAT**: Australian Climate Observations Reference Network — Surface Air Temperature (BoM).
- **ALUM**: Australian Land Use and Management (classification).
- **ASGS**: Australian Statistical Geography Standard (ABS).
- **BoM**: Bureau of Meteorology.
- **CAR / SAR**: Conditional / Simultaneous Autoregressive (spatial models).
- **CRS**: Coordinate Reference System.
- **CV**: Cross-Validation.
- **EHF**: Excess Heat Factor (heatwave indicator, Nairn & Fawcett).
- **EVT**: Extreme Value Theory.
- **FDP**: Farm Data Portal (ABARES).
- **GDD**: Growing Degree Days.
- **GEV**: Generalised Extreme Value distribution.
- **GPD**: Generalised Pareto Distribution.
- **GRDC**: Grains Research and Development Corporation (agro-ecological zones as MAUP alternative).
- **MAUP**: Modifiable Areal Unit Problem.
- **POT**: Peaks Over Threshold (EVT).
- **RSE**: Relative Standard Error.
- **SA2 / SA3 / SA4**: Statistical Area levels 2 / 3 / 4 (ABS ASGS).
- **SHAP**: SHapley Additive exPlanations (interpretability method).
- **SILO**: Long Paddock daily gridded climate data (Queensland Government).
- **SPI**: Standardised Precipitation Index (McKee et al.).
- **SPEI**: Standardised Precipitation–Evapotranspiration Index (Vicente-Serrano et al.).
- **WMO**: World Meteorological Organization.

---

## Appendix B — Document history

| Date | Change |
|---|---|
| 2026-07-10 | Skeleton created at Phase 01 s09 closure. Sections 1–6 populated with Phase 01 decisions; sections 7–15 are placeholders for Phase 02–10 expansion. |
| 2026-07-17 | Section 7 (Phase 02) populated at the Phase 02 closure ceremony (region mapping, Population weighting + RSE gate, SILO masking fix, grid-vs-region consistency, ACORN-SAT coverage, OpenWeather–SILO). |
| 2026-07-19 | Section 8 (Phase 03) populated at the s06 closure ceremony; header status and companion scope version (v5.2) updated. |
| 2026-12-18 | §4.2 year-alignment rule added; §8.4 rewritten after the Phase 03 s07 correction (earlier weak-linkage result withdrawn); Section 9 (Phase 04) populated from the repaired and fully run indicator set; companion scope version v5.4. |
| 2026-12-20 | Section 9 revised at Phase 04 s06: EHF brought to the Nairn & Fawcett definition (T95, 1971–2000, three-day-period heatwave days, monthly outputs); flowering-window heat and frost counts added; §9.7 indicator–yield check added; companion scope version v5.5. |
| 2026-12-20 | §9.5 updated at Phase 04 s07: shared region aggregation, cell I/O, feature table, and the day-count reading fix. |
| 2026-12-25 | Section 10 (Phase 05) populated. §9.1 growing window corrected (April–October everywhere); §9.3–9.4 corrected on SPEI coverage and extended by the minimum-temperature limitation; companion scope version v5.6. |
| 2026-12-25 | SPEI corrected (Phase 04 s08): §9.2, §9.3, §9.4, §9.7 and §10.5 updated, §9.8 added; §4.1 (extreme value row) and §4.2 (growing window) brought into line with Phase 05; companion scope version v5.7. |
| 2026-12-25 | §10.10 added (Phase 05 s06: hot and dry seasons together). |
| 2026-12-30 | Section 11 (Phase 06) populated; companion scope version v5.8. |

*End of methodology.md.*
