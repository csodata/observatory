# Temporal, geographical, and monitoring-integrity performance of combined sewer overflows across the United Kingdom (2021–2025)

**Rich Boakes**$^{a}$, **Alex T. Ford**$^{b}$, **and [Co-author names]**$^{c}$

$^{a}$ School of Computing, University of Portsmouth, Portsmouth, UK  
$^{b}$ Institute of Marine Sciences, University of Portsmouth, Ferry Road, Portsmouth, PO4 9LY, UK  
$^{c}$ [Co-author affiliations]

*Target venue: Environmental Science: Water Research & Technology (Royal Society of Chemistry)*  
*Status: First working draft — generated from `csodata v2` lakehouse (`data/csodata.duckdb`)*

---

> ### Water Impact Statement
>
> Combined sewer overflows (CSOs) discharge millions of hours of untreated wastewater into United Kingdom rivers, estuaries, and coastal waters each year, yet existing academic assessments focus almost exclusively on England and treat monitor downtime as benign missing data. By harmonising five years of official annual returns (`77,772` asset-years across 12 UK water entities, 2021–2025) with national river-network hydrography and live telemetry audits, we show that UK spill burden is overwhelmingly concentrated in a persistent minority of chronic emitters and wastewater treatment works bottlenecks, and that non-functioning Event Duration Monitors (EDMs) introduce systematic downward bias into company-level performance rankings.

---

## Abstract

Event Duration Monitors (EDMs) now record millions of hours of combined sewer overflow (CSO) discharges annually across the United Kingdom, yet cross-jurisdictional analyses spanning England, Wales, and Scotland remain rare, and the effects of monitor downtime and identifier instability on longitudinal comparisons are poorly quantified. Here, we integrate five years of statutory and public EDM annual returns (`77,772` asset-years across 12 UK water and sewerage entities, 2021–2025), a balanced five-year English panel (`n = 10,447` assets matched by permit and site identity after accounting for annual identifier churn), and a live cross-company telemetry and hydro-receptor audit (`18,664` assets; `9,960` snapped to the national river network). Across the UK in 2025 (`17,695` reported assets; `483,810` spills; `2,900,642.8` h), spill duration exhibited extreme inequality (Gini = `0.795`), with the top `5%` of assets accounting for `46.8%` of all hours and `1,032` English assets (`9.9%` of the balanced panel) spilling `≥40` times in every single year from 2021 to 2025—generating `40.7%` of five-year balanced-panel hours. Wastewater treatment works (WwTW) storm tanks and inlet overflows represented `20.9%` of English assets (`2,959 / 14,181`) but `57.5%` (`1,071,209.4` h) of English spill duration. Geographically, mean spill duration in 2025 was highest in Wales (`344.9` h per asset) and Scotland (`215.0` h; `77.7` spills per asset) compared with England (`132.0` h), with pronounced western catchment hotspots. Crucially, monitor operability varied markedly across companies: Scottish Water recorded the lowest 2025 annual operability (`91.84%`, with `19.0%` of assets `<90%` operational), yielding a conservative Missing-At-Random pro-rata uplift of `+13.73%` (`+38,002.2` h) in Scotland and `+3.08%` (`+89,308.8` h) UK-wide. Preliminary live telemetry spot-checks further suggest that offline monitors may disproportionately belong to historically high-spilling assets, underscoring that monitoring integrity must be evaluated alongside discharge totals in regulatory benchmarking.

---

## 1. Introduction

Combined sewer systems across the United Kingdom routinely discharge mixtures of domestic wastewater, industrial effluent, and urban stormwater runoff into freshwater, estuarine, and coastal environments via combined sewer overflows (CSOs) when hydraulic capacity is exceeded. Although designed as emergency relief valves during extreme rainfall, chronic under-investment, urban creep, and groundwater infiltration have transformed many overflows into frequent pathways for faecal pathogens, antimicrobial resistance genes, microplastics, pharmaceuticals, and per- and polyfluoroalkyl substances (PFAS) into receiving waters.$^{1–5}$ Following sustained public and parliamentary scrutiny, the deployment of Event Duration Monitors (EDMs)—which log the onset and cessation of spill events in 15-minute intervals and aggregate annual spill counts under the Environment Agency (EA) 12/24-hour counting convention—has reached near-universal coverage across England and Wales, and is rapidly expanding in Scotland.$^{6,7}$

This expansion has catalysed a growing body of empirical literature evaluating CSO performance. Giakoumis and Voulvoulis$^{8}$ linked 2020–2021 EA EDM returns across England’s nine Water and Sewerage Companies (WaSCs) to asset classifications, demonstrating that chronic under-capacity at wastewater treatment works (WwTW) inlets and storm tanks drives prolonged spill durations, and subsequently extended this framework to WwTW discharge consents and waterbody risk.$^{9}$ Spatial autocorrelation analysis across English and Welsh Local Authority Districts by de Vito *et al.*$^{10}$ confirmed that spill durations cluster non-randomly along climatic and topographic gradients. Analysing roughly four million English event records (2020–2024), Lipp and Dobson$^{11}$ showed that CSO spill durations follow a heavy-tailed distribution driven primarily by groundwater and surface-water infiltration rather than acute storm runoff alone. Complementing statutory spreadsheets, machine-learning audits of WwTW flow records$^{12}$ and open-source river-network trackers such as `SewageMap`/`POOPy`$^{13}$ have improved real-time visibility, while Ford, Boakes *et al.*$^{7}$ and Ford, Singer, Hammond, and Woodward$^{14}$ examined how UK water companies communicate discharge classifications (such as “non-impacting” or “not genuine” events) and deploy corporate doubt-manufacturing strategies in public-facing reporting.

Despite these advances, three substantive gaps limit our understanding of UK-wide CSO temporal and geographical performance:

1. **Jurisdictional fragmentation:** Existing peer-reviewed studies almost exclusively examine England (EA) or England and Wales (Natural Resources Wales, NRW), omitting Scotland (Scottish Environment Protection Agency, SEPA). As a result, direct quantitative comparisons across the UK’s three distinct regulatory and ownership regimes—privatised regional monopolies in England (and Hafren Dyfrdwy in Wales), a not-for-profit company limited by guarantee in Wales (Dŵr Cymru Welsh Water), and a publicly owned corporation in Scotland (Scottish Water)$^{15}$—remain largely absent from the academic literature.
2. **Monitoring integrity and non-random missingness:** Official summaries typically treat EDM operability (`edm_operation_pct`) as a secondary data-quality footnote. Yet when monitors fail, are offline for `>10%` of the year, or exhibit systematic reporting gaps between live telemetry feeds and annual returns, raw spill totals are biased downwards. Worse, if monitor failure correlates with high-spill or wet-weather operating stress (Missing-Not-At-Random, MNAR), inter-company rankings and temporal trends can be materially distorted.
3. **Administrative versus hydro-receptor geography:** Aggregating CSO performance by water company or local authority obscures the physical pathways through which effluent travels. Distinguishing discharges into rivers, tidal estuaries, open coastal waters, canals, lakes, and groundwater soakaways—and snapping inland assets to topological river networks—is essential for translating spill counts into receiving-water exposure.

To address these gaps, this paper uses the `csodata v2` forensic observatory and lakehouse to answer four research questions:
1. **RQ1 (Temporal trajectories):** How have UK CSO spill counts, durations, and EDM operability evolved between 2021 and 2025, once monitor rollout artefacts are separated from true hydrological and operational change via a balanced multi-year panel?
2. **RQ2 (Distributional concentration and persistence):** To what extent are UK spill hours concentrated in a small fraction of extreme or chronically repeating assets?
3. **RQ3 (Geographical and receptor patterns):** How does performance vary across the UK’s three nations, 12 water entities, Local Authorities, Water Framework Directive (WFD) waterbodies, OS Open Rivers basins, asset types, and hydro-receptor classes (including designated bathing and shellfish waters)?
4. **RQ4 (Monitoring integrity):** How widespread are non-functioning or under-reporting EDMs across companies, what lower-bound downward bias do they introduce into reported spill durations, and do live telemetry snapshots corroborate structural company-level disparities?

---

## 2. Methods

### 2.1 Multi-jurisdictional annual return compilation and schema harmonisation

Statutory and public EDM annual returns for 2021–2025 were ingested via `csodata v2` (`src/csodata/ingest/ea_registry.py`) into a unified DuckDB lakehouse (`data/csodata.duckdb`). The resulting `ea_annual_returns` table comprises `77,772` asset-year records across 12 UK water entities:
* **England (EA public FeatureServer):** All nine English WaSCs (Anglian Water, Northumbrian Water, Severn Trent Water, South West Water, Southern Water, Thames Water, United Utilities, Wessex Water, and Yorkshire Water) across all five years (`2021–2025`), representing `12,988` to `14,403` assets per year.
* **Wales (NRW / The Rivers Trust FeatureServers):** Dŵr Cymru Welsh Water and Hafren Dyfrdwy. Coverage is sparse in the harmonised archive for 2021 (`124` Dŵr Cymru rows) and 2022 (`124` rows), but reaches full national reporting from 2023 onwards (`2,225` rows in 2023; `2,287` in 2024; `2,227` in 2025).
* **Scotland (Scottish Water / The Rivers Trust FeatureServers):** Scottish Water reporting expands rapidly across the five-year window: `56` assets in 2021, `128` in 2022, `274` in 2023, `273` in 2024, and `1,287` in 2025.

All returns were normalised to a common schema capturing `annual_return_year`, `water_company_name`, `unique_id`, `permit_ref`, `site_name_ea`, `asset_type`, `bathing_water`, `shellfish_water`, `wfd_waterbody_id`, `wfd_waterbody_name`, `local_authority`, `constituency`, `counted_spills_12_24hr` (EA 12/24-hour block methodology), `total_duration_hrs`, `edm_operation_pct`, and British National Grid coordinates (`ngr_easting`, `ngr_northing`). Sentinel null strings (e.g. `"No"`, `"Not Applicable"`, `"#N/A"`, `"Not in consents database"`) were coerced to SQL `NULL` prior to aggregation.

### 2.2 Longitudinal asset matching and identifier churn

A critical methodological finding during ingestion was that statutory `unique_id` values are not stable across reporting years. For example, Southern Water records transition from legacy permit-style identifiers in 2021–2022 (e.g. `W00367`) to `SRN`-prefixed codes in 2023 (`SRN0082`) and `SWS`-prefixed codes in 2024–2025 (`SWS00010`). Consequently, a naive join on `unique_id` across 2021–2025 yields zero five-year matches. To isolate genuine temporal change from network expansion and identifier churn, we constructed a **balanced five-year English panel** (`n = 10,447` assets present in every year from 2021 to 2025) by matching on the composite natural key `(water_company_name, permit_ref, site_name_ea)`, restricted to unique 1:1 annual records.

### 2.3 Geographical, hydro-receptor, and river-basin attribution

Spatial and environmental attribution combined four complementary layers:
1. **Administrative and regulatory geographies:** Nation/regulator (England/EA, Wales/NRW, Scotland/SEPA), water company operating area, Local Authority District, and WFD waterbody.
2. **Automated hydro-receptor taxonomy:** Using `src/csodata/analytics/receptors.py`, all `18,664` live UK assets observed across the 11 WaSC telemetry feeds were classified by receiving-water text and coastal proximity into eight mutually exclusive classes: `river`, `estuary_tidal`, `coastal_sea`, `drainage_channel`, `lake_reservoir`, `canal`, `groundwater_land`, and `unknown`.
3. **Topological river-network snapping:** Routing-eligible inland and estuarine assets (`9,960` assets) were snapped to the Ordnance Survey Open Rivers network (`193,722` links and `198,460` nodes in `data/csodata.duckdb`) to assign `basin_id`, `basin_name`, distance to sea (`dist_to_sea_km`), and estimated hydraulic travel time to sea (`travel_to_sea_h`).
4. **Live-to-annual crosswalk:** Live telemetry assets (`18,664`) were crosswalked to annual return records, achieving a `94.6%` (`17,655 / 18,664`) match rate (`forensic_audit.json`).

### 2.4 Distributional metrics, EDM operability auditing, and sensitivity bounds

Distributional inequality in 2025 spill duration and spill counts was quantified using the Gini coefficient ($G \in [0, 1]$) and Pareto concentration shares (top `1%`, `5%`, `10%`, and `20%` of assets). Chronic repeat emitters were defined within the `n = 10,447` English balanced panel as assets recording `≥40` counted spills in *every single year* from 2021 to 2025 (including the dry year of 2022).

To quantify the downward reporting bias caused by monitor downtime (`edm_operation_pct < 100%`), we grouped 2025 assets into five operability strata (`0%`, `0.1–49.9%`, `50.0–89.9%`, `90.0–99.9%`, and `100%`) and computed a conservative **Missing-At-Random (MAR) lower-bound pro-rata uplift** for every asset with `edm_operation_pct >= 10%`:

$$\hat{H}_{\text{MAR}, i} = \frac{H_{\text{reported}, i}}{\text{EDM\%}_i / 100}$$

Assets with `0%` or `<10%` operability were left unscaled (`H_reported`) to avoid division instability, making the resulting company-level uplifts strictly conservative lower bounds under a MAR assumption.

Finally, to corroborate annual operability patterns against real-time public feeds, we audited two full-UK telemetry poll runs archived on 19 December 2026 (`08:23` and `13:10` UTC; `37,328` observations across `18,664` live assets) and cross-joined live offline status (`status_code = -1`, e.g. Scottish Water `DA - No Data Available`) against each asset’s 2025 annual return. Because this live archive currently spans a single 4.8-hour window, it is treated strictly as an **exploratory cross-sectional operability check** rather than a longitudinal spill rate.

### 2.5 Reproducibility and pre-submission additions

All queries, schemas, and deterministic reconstructions are reproducible from the open-source `csodata v2` repository (`reports/paper1_temporal_geographical_cso_draft.md` accompanies `data/csodata.duckdb`). Two pre-submission additions remain earmarked in Section 4.4: (i) regional gridded rainfall normalisation (HadUK-Grid or ERA5) by WaSC and river basin; and (ii) multi-month continuation of the 15-minute live telemetry poller to test the MNAR hypothesis directly.

### 2.6 Spatial autocorrelation (Moran’s *I* / LISA) and WwTW DWF capacity covariates

To formally test cross-border spatial clustering across England, Wales, and Scotland (extending de Vito *et al.*$^{10}$), we computed **Global Moran’s *I*** and **Local Indicators of Spatial Association (LISA)** across all `n = 17,629` geocoded UK assets with reported 2025 spill hours (`src/csodata/analytics/spatial_and_capacity.py`), using row-standardised $k = 8$ nearest-neighbour weights in British National Grid (OSGB36) metre coordinates and Monte Carlo permutation tests (`499` permutations for Global Moran’s *I*; `199` conditional permutations at $\alpha = 0.05$ for LISA on $\log(1 + \text{hours})$). To evaluate WwTW hydraulic capacity covariates, we ingested the Environment Agency *Consented Discharges to Controlled Waters with Conditions* archive (`58,171` active permits; `13,248` matched assets) and tested Spearman rank correlations ($\rho$) and Mann–Whitney $U$ differences across `n = 2,691` English WwTWs (`n = 3,526` English assets total) with permitted Dry Weather Flow (`dwf_consent_m3d`).

---

## 3. Results

### 3.1 Multi-year temporal performance (2021–2025) and rollout confounding

Across the complete harmonised UK dataset (`77,772` asset-years), headline annual spill volume rose sharply between 2022 and 2023—from `286,259` spills (`1,661,021.4` h) to `599,937` spills (`4,795,470.7` h; `+188.7%` in hours)—remained elevated in 2024 (`577,915` spills; `4,648,916.1` h), and fell in 2025 (`483,810` spills; `2,900,642.8` h; **Table 1**). However, comparing the full UK panel against the **England-only** series and the **balanced five-year English panel (`n = 10,447` assets)** reveals that a substantial fraction of the headline UK jump in 2023–2025 reflects monitoring expansion in Wales and Scotland rather than hydrological change alone.

Specifically, Welsh reporting expanded from `124` assets in 2022 to `2,225` in 2023, while Scottish reporting expanded from `273` assets in 2024 to `1,287` in 2025. Within the balanced English panel (`n = 10,447` identical assets across all five years), total duration rose by `+109.2%` from the dry year of 2022 (`1,183,854.6` h; median `14.3` h) to 2023 (`2,476,590.3` h; median `32.8` h), plateaued in 2024 (`2,476,666.7` h; median `37.0` h), and declined by `-47.9%` in 2025 (`1,290,437.1` h; median `20.3` h), returning close to 2022 levels. Over the same five-year period, mean EDM operability in the balanced English panel improved steadily from `93.14%` (2021) and `92.53%` (2022) to `97.04%` (2025), while the share of assets below the `90%` operability threshold halved from `16.15%` (2022) to `7.57%` (2025).

**Table 1.** Multi-year summary of UK CSO annual returns (2021–2025), comparing the full UK archive, England-only returns, and the balanced five-year English panel (`n = 10,447` assets matched across all years).

| Panel & Year | Assets (`n`) | Total Spills (12/24h) | Total Duration (h) | Mean Spills | Median Spills | Mean Duration (h) | Median Duration (h) | Mean EDM (%) | Assets `<90%` EDM (%) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Full UK Panel (11–12 entities)** | | | | | | | | | |
| 2021 | 13,168 | 344,813 | 2,426,033.0 | 30.39 | 17.0 | 213.84 | 30.6 | 92.89 | 14.45 |
| 2022 | 13,290 | 286,259 | 1,661,021.4 | 23.63 | 12.0 | 137.10 | 16.9 | 92.35 | 16.23 |
| 2023 | 16,902 | 599,937 | 4,795,470.7 | 36.73 | 20.0 | 293.59 | 41.5 | 93.30 | 13.89 |
| 2024 | 16,717 | 577,915 | 4,648,916.1 | 34.83 | 20.0 | 280.17 | 47.9 | 95.33 | 10.28 |
| 2025 | 17,695 | 483,810 | 2,900,642.8 | 27.47 | 12.0 | 164.73 | 25.3 | 96.84 | 7.95 |
| **England Only (9 WaSCs)** | | | | | | | | | |
| 2021 | 12,988 | 336,957 | 2,366,391.3 | 30.17 | 17.0 | 211.89 | 30.2 | 92.90 | 14.47 |
| 2022 | 13,038 | 273,499 | 1,582,923.5 | 23.04 | 11.0 | 133.35 | 16.5 | 92.41 | 16.13 |
| 2023 | 14,403 | 459,852 | 3,582,815.6 | 33.06 | 18.0 | 257.55 | 35.8 | 93.94 | 13.49 |
| 2024 | 14,157 | 445,297 | 3,582,658.3 | 31.68 | 19.0 | 254.85 | 41.2 | 95.77 | 9.41 |
| 2025 | 14,181 | 289,276 | 1,863,715.5 | 20.49 | 11.0 | 132.02 | 22.2 | 97.13 | 7.31 |
| **England Balanced Panel (`n = 10,447`)** | | | | | | | | | |
| 2021 | 10,447 | 265,358 | 1,801,872.4 | 29.00 | 16.0 | 196.95 | 26.8 | 93.14 | 14.34 |
| 2022 | 10,447 | 215,013 | 1,183,854.6 | 22.11 | 11.0 | 121.73 | 14.3 | 92.53 | 16.15 |
| 2023 | 10,447 | 329,820 | 2,476,590.3 | 32.02 | 17.0 | 240.40 | 32.8 | 94.16 | 13.06 |
| 2024 | 10,447 | 316,584 | 2,476,666.7 | 30.44 | 18.0 | 238.16 | 37.0 | 95.75 | 9.54 |
| 2025 | 10,447 | 207,161 | 1,290,437.1 | 19.88 | 10.0 | 123.87 | 20.3 | 97.04 | 7.57 |

> **[Figure 1 — Placeholder]** *Multi-panel temporal trajectory (2021–2025): (a) Annual total spill hours and mean/median duration per asset comparing the full UK panel against the `n = 10,447` balanced English panel; (b) Company-level mean spill hours trajectories (2021–2025) highlighting dry 2022, wet 2023–2024, and 2025 divergence; (c) Annual EDM operability (`%` assets `<90%`) by company.*

### 3.2 Extreme distributional inequality and chronic repeat spillers

Across all `17,695` UK assets reported in 2025, CSO discharge activity was heavily right-skewed: mean duration (`164.7` h) was `6.5×` the median (`25.3` h; IQR `1.3–137.0` h), and mean spill count (`27.5`) was `2.3×` the median (`12.0`; IQR `2.0–35.0`). The Gini coefficient reached `0.7946` for spill duration and `0.6576` for spill count. In Pareto terms, the **top `1%` of assets accounted for `16.2%` of all UK spill hours in 2025**, the **top `5%` for `46.8%`**, the **top `10%` for `65.5%`**, and the **top `20%` for `83.4%`**. At the lower tail, `2,727` assets (`15.4%`) recorded `0` spill hours (`2,640` recorded `0` spills), while at the upper tail `682` assets (`3.9%`) spilled for `≥1,000` hours in a single year.

Longitudinal tracking in the balanced English panel (`n = 10,447`) demonstrates that this upper tail is structurally persistent rather than transient. Exactly **`1,032` assets (`9.9%`) recorded `≥40` spills in every single year from 2021 to 2025**—including the drought year of 2022—and together accounted for `3,760,199.7` h (**`40.7%`**) of all `9,229,421.1` spill hours logged across the entire five-year balanced panel. More severely, `73` assets spilled `≥100` times every year, `331` spilled `≥500` hours every year, and `92` spilled `≥1,000` hours every year across all five years.

> **[Figure 2 — Placeholder]** *Inequality and persistence: (a) Lorenz curve of 2025 UK spill duration (`Gini = 0.795`) and spill count (`Gini = 0.658`); (b) Cumulative 2021–2025 hours in the balanced English panel stratified by the number of years exceeding `≥40` spills (`0/5` to `5/5` years).*

### 3.3 Geographical variation across nations, companies, local authorities, and river basins

Substantial geographical heterogeneity emerged across the UK’s three nations and 12 reporting entities in 2025 (**Table 2**). On a per-asset basis, **Wales (NRW)** recorded the highest mean spill duration (`344.9` h; median `86.4` h; `42.8` spills per asset), followed by **Scotland (SEPA)** (`215.0` h; median `20.2` h; `77.7` mean spills per asset), and **England (EA)** (`132.0` h; median `22.2` h; `20.5` mean spills per asset). Noticeably, Scottish Water’s mean-to-median spill ratio (`77.7` vs `17.0`, `4.6×`) was the most extreme of any major utility, reflecting a large cohort of high-frequency emitters alongside `237` assets recording `≥100` spills.

At the company level in 2025, a pronounced **west-to-east gradient** was evident: **Dŵr Cymru Welsh Water** (`347.7` h/asset; `752,077` total h; `237` assets with `≥100` spills) and **South West Water** (`299.9` h/asset; `407,006` total h; `100` assets `≥100` spills) experienced roughly four times the mean spill duration per asset of **Anglian Water** (`73.6` h/asset), **Northumbrian Water** (`79.4` h/asset), and **Severn Trent Water** (`82.4` h/asset). **Thames Water** occupied an intermediate mean duration (`186.2` h/asset) despite a low median (`20.9` h; `6.0` spills), indicating severe concentration in a subset of prolonged-spill assets.

**Table 2.** Cross-UK CSO performance and EDM operability by nation and water entity in 2025 (`n = 17,695` assets).

| Nation / Water Entity | Assets (`n`) | Total Spills | Total Duration (h) | Mean Spills | Median Spills | Mean Duration (h) | Median Duration (h) | Assets `≥100` Spills | Mean EDM (%) | `<90%` EDM (%) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **By Nation (2025)** | | | | | | | | | | |
| Wales (NRW) | 2,227 | 94,493 | 760,172.3 | 42.8 | 29.0 | 344.9 | 86.4 | 237 | 97.84 | 5.57 |
| Scotland (SEPA) | 1,287 | 100,041 | 276,755.0 | 77.7 | 17.0 | 215.0 | 20.2 | 237 | 91.84 | 19.04 |
| England (EA) | 14,181 | 289,276 | 1,863,715.5 | 20.5 | 11.0 | 132.0 | 22.2 | 276 | 97.13 | 7.31 |
| **By Company (2025, ordered by Mean Hours)** | | | | | | | | | | |
| Dŵr Cymru Welsh Water | 2,183 | 93,444 | 752,076.5 | 43.2 | 30.0 | 347.7 | 87.0 | 237 | 97.81 | 5.6 |
| South West Water | 1,365 | 46,164 | 407,005.8 | 34.0 | 21.0 | 299.9 | 39.4 | 100 | 98.54 | 3.3 |
| Scottish Water | 1,287 | 100,041 | 276,755.0 | 77.7 | 17.0 | 215.0 | 20.2 | 237 | 91.84 | 19.0 |
| Hafren Dyfrdwy | 44 | 1,049 | 8,095.8 | 23.8 | 18.5 | 197.5 | 46.9 | 0 | 99.05 | 2.3 |
| Thames Water | 581 | 9,189 | 107,822.0 | 15.9 | 6.0 | 186.2 | 20.9 | 7 | 98.00 | 5.5 |
| United Utilities | 2,270 | 60,843 | 327,452.5 | 26.8 | 15.0 | 144.3 | 29.1 | 77 | 97.20 | 8.5 |
| Wessex Water | 1,346 | 24,442 | 190,666.4 | 18.3 | 11.0 | 143.1 | 18.9 | 8 | 98.79 | 2.5 |
| Yorkshire Water | 2,187 | 51,431 | 285,930.5 | 23.6 | 16.0 | 131.4 | 37.8 | 32 | 96.28 | 9.3 |
| Southern Water | 977 | 15,554 | 114,868.0 | 16.0 | 7.0 | 117.8 | 17.0 | 6 | 94.81 | 11.8 |
| Severn Trent Water | 2,452 | 36,471 | 200,361.4 | 15.0 | 8.0 | 82.4 | 16.2 | 11 | 98.43 | 3.7 |
| Northumbrian Water | 1,561 | 27,860 | 123,803.1 | 17.9 | 11.0 | 79.4 | 15.6 | 12 | 95.46 | 12.9 |
| Anglian Water | 1,442 | 17,322 | 105,805.6 | 12.0 | 6.0 | 73.6 | 13.5 | 8 | 96.30 | 8.3 |

Finer-scale geographical aggregation (**Table 3**) highlights western coastal and upland hotspots. Among Local Authorities in 2025, **Carmarthenshire** (`146,211.0` h across `233` assets; `630.2` h/asset), **Cornwall** (`116,801.8` h; `344.5` h/asset), **Pembrokeshire** (`102,860.5` h; `676.7` h/asset), **North Yorkshire** (`96,783.0` h), and **Gwynedd** (`94,366.0` h; `586.1` h/asset) topped national totals. At the WFD waterbody level, the single largest category (`554` assets; `104,074.6` h) was labelled `"Not part of a WFD catchment"`—predominantly coastal and unclassified outfalls—followed by **Clyde Estuary** (`25,206.1` h from `22` assets), **River Clyde** (`15,297.5` h), **Ouse from River Nidd to Stillingfleet Beck** (`13,169.6` h), **Tyne** (`11,832.5` h), and **Mersey - Transitional** (`10,760.8` h).

Snapping `9,960` routing-eligible assets to the OS Open Rivers network (**Table 3**) exposes the contrast between large inland basins with long travel times to sea—such as the **River Trent** (`2,880` snapped assets; `335,885.6` h; mean `165.4` km / `86.9` h to sea), **River Mersey** (`100,130.7` h), **River Thames** (`82,805.2` h), and **Afon Hafren / Severn** (`77,919.9` h)—and compact, steep western catchments where heavy loads reach tidal waters within ~1–2 days, such as **Afon Tywi** (`70,236.8` h; mean `38.0` km / `25.8` h to sea), **River Tamar** (`67,052.8` h; `33.9` km / `23.2` h), **River Clyde** (`66,789.3` h), **Afon Wysg / Usk** (`53,884.8` h), **Afon Teifi** (`53,217.5` h), and **River Taff** (`52,851.3` h; `11.8` h to sea).

**Table 3.** Top 10 Local Authorities, WFD waterbodies, and snapped OS Open Rivers basins by total 2025 spill duration.

| Rank | Local Authority (Assets, Hours, Mean h) | WFD Waterbody (Assets, Hours) | Snapped River Basin (Assets, Hours, Mean Dist / Travel to Sea) |
| ---: | :--- | :--- | :--- |
| 1 | Carmarthenshire (233; 146,211.0; 630.2) | Not part of a WFD catchment (554; 104,074.6) | River Trent (2,880; 335,885.6; 165.4 km / 86.9 h) |
| 2 | Cornwall (343; 116,801.8; 344.5) | Clyde Estuary (22; 25,206.1) | River Mersey (995; 100,130.7; 89.8 km / 58.6 h) |
| 3 | Pembrokeshire (153; 102,860.5; 676.7) | River Clyde (41; 15,297.5) | River Thames (454; 82,805.2; 154.6 km / 84.6 h) |
| 4 | North Yorkshire (574; 96,783.0; 169.5) | Ouse from River Nidd to Stillingfleet Beck (41; 13,169.6) | Afon Hafren / Severn (566; 77,919.9; 153.2 km / 70.0 h) |
| 5 | Gwynedd (161; 94,366.0; 586.1) | TYNE (143; 11,832.5) | Afon Tywi (101; 70,236.8; 38.0 km / 25.8 h) |
| 6 | Somerset (359; 72,318.3; 203.1) | MERSEY - Transitional (69; 10,760.8) | River Tamar (127; 67,052.8; 33.9 km / 23.2 h) |
| 7 | Cumberland (218; 67,081.4; 307.7) | Marlas - headwaters to conf. Loughor (6; 9,783.8) | River Clyde (343; 66,789.3; 47.6 km / 31.4 h) |
| 8 | Westmorland and Furness (202; 61,924.3; 306.6) | River Tweed (37; 9,750.5) | Afon Wysg / Usk (248; 53,884.8; 36.2 km / 20.6 h) |
| 9 | West Devon (93; 49,041.7; 533.1) | Erch - lower (4; 9,654.3) | Afon Teifi (64; 53,217.5; 38.1 km / 16.0 h) |
| 10 | Powys (147; 48,419.5; 336.2) | Ebbw R - conf. Ebbw Fach R to Maes-glas (30; 9,497.8) | River Taff (249; 52,851.3; 35.8 km / 11.8 h) |

> **[Figure 3 — Placeholder]** *National UK CSO geography (2025): (a) Choropleth of mean spill hours per asset by Local Authority District across England, Wales, and Scotland; (b) OS Open Rivers basin-level cumulative spill hours vs mean hydraulic travel time to sea (`travel_to_sea_h`).*

### 3.4 Asset-type bottlenecks, hydro-receptor classes, and protected waters

Disaggregating 2025 performance by asset type (**Table 4**) confirms that wastewater treatment works remain the primary hydraulic bottleneck in the UK sewer network. In England, **`Storm tank at WwTW`** (`1,893` assets; median `223.5` h, mean `411.1` h) and **`Inlet SO at WwTW`** (`1,095` assets; median `109.9` h, mean `277.8` h) together constituted only **`20.9%` (`2,959 / 14,181`) of English assets** (excluding `- with treatment` variants), yet generated **`57.5%` (`1,071,209.4 / 1,863,715.5` h)** of all English spill duration. By contrast, `SO on sewer network` (`7,894` assets) had a median of `7.7` h (mean `49.5` h), and `Storm discharge at pumping station` (`3,318` assets) had a median of `27.9` h (mean `112.6` h). In Scotland, **Settled Storm Sewage Overflows (`SSSO`, `121` assets)** averaged `257.6` spills and `925.2` h per asset (median `100.0` spills / `578.5` h) while exhibiting the lowest mean EDM operability of any major asset class (`87.12%`). Notably, `2,105` Welsh assets lacked an `asset_type` classification (`Unspecified`) in the public return.

Across the `18,664` live UK assets classified by hydro-receptor (**Table 4**), `81.09%` (`15,135` assets; `2,383,396.7` h in 2025) discharge to **rivers**, `8.41%` (`1,569`; `186,433.0` h) to **estuaries/tidal waters**, `6.22%` (`1,160`; `175,383.0` h) to **coastal seas**, and `1.05%` (`196`; `20,818.8` h) to **drainage channels**. Importantly, `105` assets discharge to **non-river inland receptors**—`47` to lakes and reservoirs (`10,517.2` h in 2025, e.g. Poole Park Boating Lake, Chew Valley Lake tributary), `38` to canals (`5,087.0` h, e.g. Manchester Ship Canal, Bridgewater Canal), and `20` to groundwater or land (`1,345.0` h)—representing low-dilution or closed-basin environments rarely separated in national reporting.

Within England and Wales in 2025, `1,741` reported assets were tagged as discharging to designated **protected waters**, generating `226,831.4` spill hours (`35,519` spills): `825` Bathing Water only (`109,526.2` h; mean `133.2` h), `574` Shellfish Water only (`81,223.9` h; mean `141.8` h), and `342` designated as both (`36,081.3` h; mean `105.5` h). Scottish Water’s 2025 return recorded `0` bathing-water or shellfish-water flags despite `384` live Scottish assets discharging to coastal seas and `83` to estuaries.

**Table 4.** 2025 performance by major asset type (`ea_annual_returns`) and live hydro-receptor class (`hydro_receptors.json`).

| Category | Assets (`n`) | Total Spills | Total Duration (h) | Mean Spills | Median Spills | Mean Duration (h) | Median Duration (h) | Mean EDM (%) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Major Asset Types (2025, UK)** | | | | | | | | |
| SO on sewer network | 7,894 | 123,423 | 388,577.5 | 15.7 | 8.0 | 49.5 | 7.7 | 96.12 |
| Storm discharge at pumping station | 3,318 | 54,285 | 372,210.8 | 16.4 | 8.0 | 112.6 | 27.9 | 98.58 |
| Unspecified (predominantly Wales) | 2,105 | 91,650 | 745,647.3 | 44.0 | 31.0 | 358.1 | 90.9 | 97.81 |
| Storm tank at WwTW | 1,893 | 66,987 | 777,067.2 | 35.4 | 28.0 | 411.1 | 223.5 | 98.44 |
| Inlet SO at WwTW | 1,095 | 43,774 | 302,473.5 | 40.2 | 31.0 | 277.8 | 109.9 | 97.93 |
| CSO (Scotland) | 1,065 | 66,436 | 159,089.8 | 62.4 | 15.0 | 149.4 | 16.8 | 92.19 |
| SSSO (Scotland) | 121 | 31,164 | 111,953.9 | 257.6 | 100.0 | 925.2 | 578.5 | 87.12 |
| EO (Scotland) | 67 | 1,728 | 2,916.7 | 25.8 | 1.0 | 43.5 | 1.3 | 96.58 |
| **Hydro-Receptor Class (`18,664` live assets)** | | | *(2025 crosswalk)* | | | | | |
| River | 15,135 | 379,933 | 2,383,396.7 | — | — | — | — | — |
| Estuary / tidal | 1,569 | 37,528 | 186,433.0 | — | — | — | — | — |
| Coastal sea | 1,160 | 35,700 | 175,383.0 | — | — | — | — | — |
| Unknown | 499 | 24,586 | 93,089.3 | — | — | — | — | — |
| Drainage channel | 196 | 2,659 | 20,818.8 | — | — | — | — | — |
| Lake / reservoir | 47 | 1,400 | 10,517.2 | — | — | — | — | — |
| Canal | 38 | 849 | 5,087.0 | — | — | — | — | — |
| Groundwater / land | 20 | 304 | 1,345.0 | — | — | — | — | — |

> **[Figure 4 — Placeholder]** *Asset-type and hydro-receptor breakdown: (a) Box/violin plot of 2025 spill hours by asset type (log scale), illustrating the WwTW storm-tank/inlet and Scottish SSSO bottlenecks; (b) Stacked company composition by hydro-receptor class.*

### 3.5 Monitor operability (“not functioning” EDMs), coverage gaps, and downward bias

Although UK-wide mean EDM operability reached `96.84%` in 2025, performance varied sharply across companies and operability strata (**Table 5**). Only `25.55%` (`4,521`) of UK assets achieved `100%` uptime in 2025; `66.22%` (`11,717`) operated between `90.0%` and `99.9%`; `6.69%` (`1,183`) operated between `50.0%` and `89.9%`; `1.12%` (`198`) operated between `0.1%` and `49.9%`; `0.12%` (`21`) recorded `0%` uptime (all reporting `0` spills and `0` hours); and `0.31%` (`55`) had `NULL` operability. Critically, assets in the `0.1–49.9%` bin reported a raw mean of only `57.2` h (median `2.7` h), which rose to `214.0` h after pro-rata MAR scaling—higher than the `100%`-uptime cohort (`168.0` h).

Applying the conservative MAR pro-rata adjustment (`edm_operation_pct >= 10%`) increases 2025 UK spill duration by **`+89,308.8` h (`+3.08%`)**, from `2,900,642.8` h to `2,989,951.5` h (**Table 5**). The adjustment is heavily concentrated in companies with weaker monitor reliability: **Scottish Water** rises by **`+13.73%`** (`+38,002.2` h, from `276,755.0` to `314,757.2` h, with `7` assets `<10%` left unscaled), followed by **Anglian Water** (`+5.09%`), **Northumbrian Water** (`+4.41%`), **Southern Water** (`+2.86%`), **Hafren Dyfrdwy** (`+2.70%`), and **United Utilities** (`+2.49%`).

Beyond annual downtime, cross-walking live telemetry feeds (`18,664` assets) against the 2025 annual returns exposes substantial **asset-coverage gaps**—most acutely in **Scottish Water** (`2,091` live assets vs `1,287` in the 2025 annual return; `1,544` ever matched), **Southern Water** (`1,372` live vs `977` in 2025), **Welsh Water** (`2,360` vs `2,183`), and **Wessex Water** (`1,427` vs `1,346`). In our preliminary live telemetry spot-check (`2` polls on 19 December 2026), **`12.6%` (`264 / 2,091`) of Scottish Water’s live fleet reported `DA - No Data Available`**, corroborating its low annual operability (`91.84%`; `19.0%` `<90%`), ahead of Northumbrian (`4.63%` offline) and Thames (`4.45%` offline). Moreover, linking those live offline flags to 2025 annual returns provides preliminary evidence against the benign Missing-At-Random assumption: **United Utilities’ `51` live offline assets averaged `50.1` spills and `329.6` h in 2025—more than double its `2,204` online assets (`26.3` spills; `140.5` h)**. Higher 2025 mean hours for live-offline assets were also observed in **Anglian Water** (`93.3` vs `73.0` h) and **Wessex Water** (`243.4` vs `145.8` h), whereas Thames Water (`30.4` vs `196.7` h) and South West Water (`104.9` vs `304.9` h) showed the reverse pattern.

**Table 5.** 2025 EDM operability strata and conservative Missing-At-Random (MAR) pro-rata duration uplift by company.

| Stratum / Company (2025) | Assets (`n`) | Raw Duration (h) | MAR-Scaled Duration (h, `≥10%` EDM) | Uplift (h) | Uplift (`%`) | Unscaled `<10%` EDM (`n`) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **By EDM Operability Bin (UK 2025)** | | *(Mean / Median raw)* | *(Mean scaled)* | | | |
| `0%` (completely offline) | 21 | 0.0 / 0.0 | — | — | — | 21 |
| `0.1–49.9%` | 198 | 57.2 / 2.7 | 214.0 | — | — | — |
| `50.0–89.9%` | 1,183 | 118.8 / 11.0 | 161.8 | — | — | — |
| `90.0–99.9%` | 11,717 | 170.0 / 29.5 | 171.7 | — | — | — |
| `100%` (full uptime) | 4,521 | 168.0 / 21.4 | 168.0 | — | — | — |
| **By Company (2025, ordered by `%` Uplift)** | | | | | | |
| Scottish Water | 1,287 | 276,755.0 | 314,757.2 | +38,002.2 | +13.73 | 7 |
| Anglian Water | 1,442 | 105,805.6 | 111,187.2 | +5,381.6 | +5.09 | 7 |
| Northumbrian Water | 1,561 | 123,803.1 | 129,263.0 | +5,459.9 | +4.41 | 3 |
| Southern Water | 977 | 114,868.0 | 118,152.0 | +3,284.0 | +2.86 | 4 |
| Hafren Dyfrdwy | 44 | 8,095.8 | 8,314.0 | +218.2 | +2.70 | 0 |
| United Utilities | 2,270 | 327,452.5 | 335,594.2 | +8,141.7 | +2.49 | 0 |
| Severn Trent Water | 2,452 | 200,361.4 | 204,147.8 | +3,786.4 | +1.89 | 3 |
| Yorkshire Water | 2,187 | 285,930.5 | 290,866.5 | +4,936.0 | +1.73 | 15 |
| Dŵr Cymru Welsh Water | 2,183 | 752,076.5 | 763,420.3 | +11,343.8 | +1.51 | 2 |
| South West Water | 1,365 | 407,005.8 | 412,858.6 | +5,852.8 | +1.44 | 3 |
| Thames Water | 581 | 107,822.0 | 109,147.7 | +1,325.7 | +1.23 | 1 |
| Wessex Water | 1,346 | 190,666.4 | 192,242.9 | +1,576.5 | +0.83 | 0 |
| **UK Total (2025)** | **17,695** | **2,900,642.8** | **2,989,951.5** | **+89,308.8** | **+3.08** | **45** |

> **[Figure 5 — Placeholder]** *Monitoring integrity and downward bias: (a) Company-level 2025 EDM operability (`%` `<90%`) vs MAR pro-rata duration uplift (`%`); (b) Preliminary cross-sectional comparison of 2025 annual spill hours for live-online vs live-offline (`status_code = -1`) assets across companies.*

### 3.6 UK-wide spatial autocorrelation (Moran’s *I* / LISA) and WwTW DWF capacity

Formal spatial autocorrelation analysis confirms strong, statistically significant geographic clustering of 2025 spill durations across all three nations (`n = 17,629` geocoded assets, $k = 8$ OSGB36 neighbours): Global Moran’s *I* is **`0.1822` ($z = 44.50, p = 0.002$)** on raw spill hours and **`0.2036` ($z = 54.84, p = 0.002$)** on $\log(1 + \text{hours})$. LISA cluster classification ($\alpha = 0.05$) identifies `1,243` High–High (`HH`, `7.05%`) hotspots and `1,526` Low–Low (`LL`, `8.66%`) coldspots UK-wide, with stark national asymmetry: **`23.83%` (`513 / 2,153`) of Welsh assets lie in significant `HH` hotspots**, compared with `6.61%` (`102 / 1,544`) in Scotland and `4.51%` (`628 / 13,932`) in England (`LL` coldspots: `9.74%` England, `9.59%` Scotland, `0.98%` Wales).

Linking `2,691` English WwTW storm-tank/inlet overflows (and `835` network overflows) to EA-permitted `dwf_consent_m3d` confirms that **WwTW bottlenecks spill substantially longer than network overflows** (`n = 3,004` WwTWs, mean `366.3` h vs `n = 10,928` network overflows, mean `69.1` h; Mann–Whitney $U = 25,944,643$, $p < 10^{-300}$). Across DWF-matched WwTWs, permitted plant size exhibits only a weak positive correlation with spill hours (Spearman $\rho = 0.0467, p = 0.0154$; non-significant for spill count, $\rho = -0.025, p = 0.194$). Mean spill duration remains elevated across every works scale—`342.5` h for `<100` m³/d (`n = 473`), `392.7` h for `100–999` m³/d (`n = 1,067`), `334.7` h for `1,000–9,999` m³/d (`n = 835`), and `314.6` h (median `215.4` h) for major regional works `≥10,000` m³/d (`n = 316`)—demonstrating that chronic WwTW overflow duration is systemic across works of all sizes rather than confined to small rural plants.

### 3.7 Gridded ERA5 rainfall normalisation by WaSC and river basin (2025)

Matching `17,607` geocoded 2025 UK annual return assets (across all 12 entities, including `41` Hafren Dyfrdwy assets with non-null durations) to an asset-weighted `0.5° × 0.5°` Open-Meteo ERA5 daily precipitation grid (`169` cells) demonstrates that regional rainfall explains **`65.3%` of between-company variance** in mean spill hours per asset (`OLS`: slope `+25.3` h per `100` mm, $R^2 = 0.6534$, Pearson $r = 0.8083$, $p = 0.00146$; Spearman $\rho = 0.7832$, $p = 0.00259$). Normalising for precipitation substantially re-orders company rankings (**Table 6**): **Thames Water rises from `#5` raw (`186.2` h/asset on just `646.7` mm) to `#1` both per `1,000` mm (`288.0` h/`1,000` mm) and by OLS residual (`+97.8` h above rainfall-expected)**, while **United Utilities drops from `#6` raw (`144.3` h/asset on `1,243.5` mm) to `#10` per `1,000` mm (`116.0` h/`1,000` mm) and `#12` by OLS residual (`−95.1` h)**. **Southern Water** shifts from `#9` raw to `#4` on OLS residual (`+6.5` h on `737.3` mm), whereas **Dŵr Cymru Welsh Water (`+68.1` h)** and **South West Water (`+36.9` h)** remain substantially above rainfall-expected even after accounting for their western precipitation.

**Table 6.** 2025 UK company spill duration rankings before and after asset-weighted ERA5 (`0.5°`) rainfall normalisation (`n = 12` entities).

| Rank (`h/1,000 mm`) | Raw Rank | Residual Rank | Company | Assets (`n`) | ERA5 Rain (`mm`) | Mean Duration (`h`/asset) | `h / 1,000 mm` | OLS Residual (`h`/asset) |
| ---: | ---: | ---: | :--- | ---: | ---: | ---: | ---: | ---: |
| 1 | 5 | 1 | Thames Water | 579 | 646.7 | 186.2 | 288.0 | +97.8 |
| 2 | 1 | 2 | Dŵr Cymru Welsh Water | 2,162 | 1,402.9 | 347.9 | 248.0 | +68.1 |
| 3 | 2 | 3 | South West Water | 1,357 | 1,336.6 | 299.9 | 224.4 | +36.9 |
| 4 | 4 | 5 | Hafren Dyfrdwy | 41 | 1,055.2 | 197.5 | 187.1 | +5.7 |
| 5 | 3 | 8 | Scottish Water | 1,287 | 1,198.4 | 215.0 | 179.4 | −13.0 |
| 6 | 7 | 7 | Wessex Water | 1,332 | 883.3 | 143.1 | 162.1 | −5.2 |
| 7 | 9 | 4 | Southern Water | 975 | 737.3 | 117.8 | 159.8 | +6.5 |
| 8 | 8 | 9 | Yorkshire Water | 2,176 | 888.2 | 131.4 | 147.9 | −18.1 |
| 9 | 12 | 6 | Anglian Water | 1,438 | 603.8 | 73.6 | 121.9 | −4.0 |
| 10 | 6 | 12 | United Utilities | 2,270 | 1,243.5 | 144.3 | 116.0 | −95.1 |
| 11 | 10 | 10 | Severn Trent Water | 2,431 | 750.0 | 82.4 | 109.9 | −32.1 |
| 12 | 11 | 11 | Northumbrian Water | 1,559 | 798.9 | 79.4 | 99.4 | −47.5 |

At the catchment scale across **`64` OS Open Rivers / ORN basins (`≥20` matched assets)**, ERA5 precipitation explains **`51.6%` of cross-basin variance** with a nearly identical slope (`+26.29` h per `100` mm, $R^2 = 0.5157$, Pearson $r = 0.7181$, $p = 2.40 \times 10^{-11}$; Spearman $\rho = 0.7049$, $p = 7.99 \times 10^{-11}$). The five largest positive residual basins (spilling substantially more than rainfall alone predicts) are **River Axe (`+321.2` h, `n = 33`)**, **River Dart (`+257.0` h, `n = 41`)**, **Ulverston Channel (`+216.1` h, `n = 24`)**, **River Tamar (`+165.5` h, `n = 127`)**, and **River Arun (`+153.2` h, `n = 42`)**; the five lowest negative residual basins are **River Irvine (`−186.0` h, `n = 55`)**, **River Plym (`−143.1` h, `n = 42`)**, **River Ribble (`−141.1` h, `n = 347`)**, **River Fal (`−130.2` h, `n = 40`)**, and **Seaton Burn (`−112.3` h, `n = 20`)**. *(Note: raw `unique_id` matching across all five years `2021–2025` yields only `n = 49` assets due to identifier churn, so monthly/fuzzy-matched longitudinal ERA5 normalisation remains optional refinement.)*

---

## 4. Discussion

### 4.1 Hydrological variability versus chronic under-capacity and Pareto targeting

Separating monitoring rollout from underlying system behaviour via the `n = 10,447` balanced English panel clarifies why headline UK totals must be interpreted cautiously. Between 2022 and 2023–2024, balanced-panel spill duration more than doubled (`+109.2%`) before receding by `-47.9%` in 2025, demonstrating strong sensitivity to inter-annual precipitation. Yet hydrological variability alone cannot explain the persistence of the upper tail: `1,032` English assets (`9.9%`) spilled `≥40` times in every year including the 2022 drought, generating `40.7%` of all five-year balanced-panel hours. Combined with our finding that `20.9%` of English assets located at WwTW storm tanks and inlets accounted for `57.5%` of English spill duration in 2025, these results corroborate and extend Giakoumis and Voulvoulis$^{8}$ and Lipp and Dobson$^{11}$: while wet winters amplify total discharge hours, a structurally under-capacitated minority of treatment-works bottlenecks and infiltration-prone overflows drives a disproportionate share of national pollution regardless of weather. From a policy perspective, remedial capital targeted strictly at the top `5%` of assets (`46.8%` of 2025 UK hours) or the `1,032` chronic multi-year emitters would address roughly half of national discharge duration far more cost-effectively than uniform, untargeted interventions.

### 4.2 Geography, climate, and governance across England, Wales, and Scotland

Extending the analysis across all three Great Britain nations exposes a stark geographical and institutional divide. Western regions—Wales (`344.9` h/asset), South West England (`299.9` h/asset), and North West England (`144.3` h/asset)—experience substantially higher per-asset spill durations than eastern and midland England (`73.6–82.4` h/asset), reflecting orographic rainfall, older combined networks, and steeper, shorter catchments (such as the Tywi, Tamar, Teifi, and Taff, where discharges reach tidal waters within `12–26` hours). At the same time, high mean spill rates occur across **all three ownership models**—privatised (South West Water), not-for-profit mutual (Dŵr Cymru Welsh Water), and publicly owned (Scottish Water)—indicating that ownership structure alone does not insulate ageing combined sewerage infrastructure from chronic capacity deficits when capital investment and regulatory enforcement lag behind hydrological demand.$^{15}$

Equally important is the **hydro-receptor blind spot**: `554` assets (`104,074.6` h in 2025) are recorded as `"Not part of a WFD catchment"`, Scottish Water’s 2025 annual return omits bathing- and shellfish-water designations entirely despite `467` live coastal and estuarine assets, and `105` UK assets discharge into closed or slow-flushing inland lakes, reservoirs, canals, and groundwater soakaways where standard river-dilution assumptions do not apply.

### 4.3 Monitoring integrity, identifier instability, and public data communications

Our results demonstrate that **EDM operability is not a neutral technical detail—it is a first-order determinant of reported performance**. In 2025, `1,402` UK assets operated below the `90%` reliability threshold, and Scottish Water’s `91.84%` mean operability (`19.0%` `<90%`; `12.6%` offline in live December 2026 snapshots) translates into a conservative `+13.73%` (`+38,002.2` h) downward bias even under a benign Missing-At-Random assumption. Yet our preliminary cross-join of live offline assets against 2025 historical returns—where United Utilities’ offline monitors had more than double the 2025 spill hours of its online fleet (`329.6` vs `140.5` h)—suggests that monitor failure may be **Missing-Not-At-Random (MNAR)**, occurring disproportionately at high-stress or wet-weather sites. If so, true unrecorded spill durations are higher than MAR pro-rata scaling implies.

These findings resonate directly with Ford, Boakes *et al.*$^{7}$ and Ford, Singer, Hammond, and Woodward:$^{14}$ just as inconsistent classification of “non-impacting” or “not genuine” discharges and `+46.84%` receptor-list double-counting obscured coastal spill reality in Southern Water’s 2020–2023 Beachbuoy archive, **year-on-year `unique_id` churn, missing WFD/protected-water tags, live-to-annual asset-count discrepancies (`2,091` live vs `1,287` annual in Scotland), and unadjusted monitor downtime** erode public and scientific trust. Mandatory persistent asset identifiers, standardised four-nation reporting schemas, and automated downtime-adjusted confidence intervals should be minimum requirements for statutory CSO transparency.

### 4.4 Limitations and pre-submission work (`[DATA NEEDED]`)

Several limitations of this first draft define the immediate pre-submission work programme:
1. **Gridded rainfall normalisation *(Resolved in §3.7)*:** Asset-weighted `0.5°` Open-Meteo ERA5 annual precipitation (`169` cells, `2021–2025`) is now integrated across all `12` UK entities ($R^2 = 0.6534, p = 0.00146$) and `64` OS Open Rivers / ORN basins (`≥20` assets, $R^2 = 0.5157, p = 2.40 \times 10^{-11}$). Cross-checking against Met Office HadUK-Grid `1 km` monthly grids and fuzzy-matched five-year longitudinal IDs remains optional refinement.
2. **Formal spatial autocorrelation *(Resolved in §§2.6, 3.6)*:** UK-wide Global Moran’s *I* (`0.2036`, $p = 0.002$) and LISA hotspots (`23.83%` `HH` in Wales vs `4.51%` in England) are now quantified across `n = 17,629` assets; catchment-level WFD polygon aggregation remains optional.
3. **WwTW capacity covariates *(Resolved in §§2.6, 3.6)*:** EA `dwf_consent_m3d` is now linked across `2,691` English WwTWs (`3,526` English assets total); adding Flow-to-Full-Treatment (`FFT`) / population-equivalent covariates via EIR remains desirable for sub-set deep-dives.
4. **`[DATA NEEDED]` Continuous live telemetry accumulation:** Our live cross-company telemetry check currently rests on two snapshot runs (`2026-12-19`). Allowing the automated 15-minute `csodata` poller to accumulate across winter and summer seasons will enable a definitive test of MNAR monitor failure, storm-correlated blackouts, and silent retrospective timestamp edits.

---

## 5. Conclusions

By uniting five years of UK annual returns (`77,772` asset-years across 12 entities) with national hydro-receptor and river-network topologies, this study provides the first England–Wales–Scotland baseline of CSO temporal, geographical, and monitoring-integrity performance. Three conclusions stand out for regulators, water utilities, and researchers. First, UK CSO pollution is overwhelmingly concentrated in a persistent minority of assets (`46.8%` of 2025 hours in the top `5%`; `40.7%` of five-year English balanced-panel hours in `1,032` chronic repeat spillers) and at WwTW storm-tank and inlet bottlenecks (`57.5%` of English hours). Second, geographical burden is sharpest across western coastal and upland catchments of Wales, South West England, and Scotland, cutting across privatised, mutual, and public governance models. Third, non-functioning EDMs, cross-border schema gaps, and identifier churn systematically bias raw spill totals downwards—most acutely in Scotland (`+13.73%` MAR lower-bound uplift)—demonstrating that robust environmental accountability requires auditing monitor reliability and data integrity with the same rigour as the spills themselves.

---

## Data & Code Availability

All harmonised datasets, SQL/Python analytics pipelines, and reproducibility scripts are maintained in the open-source `csodata v2` repository (`https://github.com/csodata/observatory`). [Zenodo DOI for the frozen manuscript data bundle to be minted upon submission.]

## Author Contributions

[To be completed with co-authors.]

## Conflicts of Interest

There are no conflicts to declare.

## Acknowledgements

[To be completed with co-authors.]

---

## References

1. J. C. Woodward, J. Li, J. J. Rothwell and R. R. Hurley, Acute riverine microplastic contamination due to avoidable releases of untreated wastewater, *Nat. Sustain.*, 2021, DOI: `10.1038/s41893-021-00718-2`.
2. W. B. Perry, R. Ahmadian, M. Munday *et al.*, Addressing the challenges of combined sewer overflows, *Environ. Pollut.*, 2023, DOI: `10.1016/j.envpol.2023.123225`.
3. H. J. Tipper, I. C. Stanton, R. A. Payne *et al.*, Do storm overflows influence AMR in the environment and is this relevant to human health? A UK perspective on a global issue, *Water Res.*, 2024, DOI: `10.1016/j.watres.2024.121952`.
4. A. T. Ford and F. Ginley, Insights into PFAS contaminants before and after sewage discharges into a marine protected harbour, *Chemosphere*, 2024, DOI: `10.1016/j.chemosphere.2024.143526`.
5. A. T. Ford *et al.*, PFAS contaminants in surface waters, effluents, sediments and coastal food webs off the Solent coastline UK, *Mar. Environ. Res.*, 2026, DOI: `10.1016/j.marenvres.2026.108094`.
6. A. D. Younger, S. Kershaw and C. J. A. Campos, Performance of Storm Overflows Impacting on Shellfish Waters in England, *Land*, 2022, **11**(9), 1576, DOI: `10.3390/land11091576`.
7. A. T. Ford, R. Boakes, J. Richardson and M. Owens, A comprehensive analysis of combined stormwater overflow (CSO) discharges to coastal waters and data communications by a UK water company between 2021 and 2023, *Environ. Sci.: Water Res. Technol.*, 2025, **11**(11), 2516–2528, DOI: `10.1039/d4ew00693c`.
8. T. Giakoumis and N. Voulvoulis, Combined sewer overflows: relating event duration monitoring data to wastewater systems' capacity in England, *Environ. Sci.: Water Res. Technol.*, 2023, DOI: `10.1039/d2ew00637e`.
9. T. Giakoumis and N. Voulvoulis, The pollution load of combined sewer overflows and risks to England's waterbodies: relating event duration monitoring data to discharge consents from wastewater treatment works, *Environ. Sci.: Water Res. Technol.*, 2026, DOI: `10.1039/d5ew00860c`.
10. C. S. de Vito, A. M. Moreno-Rodenas, A. Schellart, J. Shucksmith and Z. Kapelan, Spatial Analysis of Combined Sewer Overflow Durations in England and Wales, *16th International Conference on Urban Drainage (ICUD)*, Delft, 2024.
11. A. Lipp and B. Dobson, Infiltration drives a heavy–tailed distribution of combined sewer overflow spill durations, *Environ. Res. Commun.*, 2026, **8**(4), DOI: `10.1088/2515-7620/ae60cc`.
12. P. Hammond, M. Suttie, V. T. Lewis, A. P. Smith and A. C. Singer, Detection of untreated sewage discharges to watercourses using machine learning, *npj Clean Water*, 2021, DOI: `10.1038/s41545-021-00108-3`.
13. A. Lipp, J. Dawe and S. Balaji, www.SewageMap.co.uk and POOPy: Open-source tools for understanding and communicating the environmental impacts of combined sewer overflows in real-time, *EarthArXiv*, 2025, DOI: `10.31223/x5xf1n`.
14. A. T. Ford, A. C. Singer, P. Hammond and J. Woodward, Water industry strategies to manufacture doubt and deflect blame for sewage pollution in England, *Nat. Water*, 2025, DOI: `10.1038/s44221-024-00370-y`.
15. S. Jaffer, The regulation, governance and performance of the water and sewerage industry in England and Wales, *Int. J. Water Resour. Dev.*, 2025, DOI: `10.1080/07900627.2024.2442449`.
16. A. O. Sojobi and T. M. Zayed, Impact of sewer overflow on public health: A comprehensive scientometric analysis and systematic review, *Environ. Res.*, 2021, DOI: `10.1016/j.envres.2021.111609`.
17. D. M. Oliver, R. Metcalf and D. L. Jones, Plastic pollution and human pathogens: Towards a conceptual shift in risk management at bathing water and beach environments, *Water Res.*, 2024, DOI: `10.1016/j.watres.2024.122028`.
18. D. M. Oliver, Designating river environments as bathing waters: challenges and opportunities at the science-policy interface, *Sustain. Microbiol.*, 2025, DOI: `10.1093/sumbio/qvaf015`.
19. B. M. Haley, Y. Sun and J. S. Jagai, Association between Combined Sewer Overflow Events and Gastrointestinal Illness in Massachusetts Municipalities with and without River-Sourced Drinking Water, 2014–2019, *Environ. Health Perspect.*, 2024, DOI: `10.1289/ehp14213`.
20. S. Kim, Code and derived tables for “Dry on the gauge, wet on the radar: using overflow responses to test the classification of dry-weather sewer spills”, *Zenodo*, 2026, DOI: `10.5281/zenodo.25238743`.
