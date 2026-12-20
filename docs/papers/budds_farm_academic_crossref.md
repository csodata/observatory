# Academic Cross-Reference, Mathematical Audit, and `csodata v2` Adoption Plan for the SOSCA Budds Farm Investigation

**Target document:** Save Our South Coast Alliance (SOSCA), *An Investigation into wastewater proportion in storm spills and likely volume using primary data: Budds Farm* (BF Investigation v1, June 2024; [local PDF](BUDDS%20FARM%20PUBLICATION.%20%20An%20Investigation%20into%20Budds%20Farm%20wastewater%20proportion%20in%20storm%20spills%20and%20likely%20volume%20using%20primary%20data.pdf)).

**Literature verification note:** All peer-reviewed bibliographic metadata and DOIs cited below were verified using the **OpenAlex** scholarly database (`https://openalex.org/`). Full DOI URLs (`https://doi.org/...`) are provided in the [References](#7-references-apa-7th-edition) section.

---

## 1. Executive Summary and Purpose

The June 2024 Save Our South Coast Alliance (SOSCA) report examines 2023 primary company data for Southern Water's **Budds Farm Wastewater Treatment Works (WwTW)** system—covering Havant WwTW, Henderson Road Eastney Pumping Station (PS), and Fort Cumberland—to test two recurring industry claims: (i) that storm overflow spills are *"highly diluted"* or *"up to 95%"* rainwater, and (ii) that spill volumes cannot be estimated from existing telemetry and sampling records.

The SOSCA report makes a valuable empirical contribution by combining 15-minute MCERTS flow telemetry (`FFT`, `FFW`), daily Final Effluent (`FE`) volumes, Event Duration Monitoring (EDM) spill logs, and 26-day Operator Self-Monitoring (OSM) Crude Influent / Final Effluent lab samples. However, the report cites **11 grey-literature/operator/media sources and zero peer-reviewed academic papers**, and several of its analytical shortcuts contain material mathematical or hydrological vulnerabilities that would not withstand peer review or regulatory challenge.

This document provides:
1. A provenance audit of SOSCA's **11 listed and 5 inline grey/regulatory references** (Section 2).
2. A cross-check of Budds Farm system permits against **2024–2025 Environment Agency (EA) annual returns** in `data/csodata.duckdb` (Section 3).
3. A **thematic cross-reference** mapping SOSCA's seven core concepts to 50 peer-reviewed papers in APA 7th edition format (Section 4).
4. A **reproducible mathematical and methodological audit** of SOSCA pp. 6–8, identifying an algebraic omission in the Eastney Total Nitrogen (TN) mass balance, denominator bias in the diurnal wastewater fraction, grab-sample diurnal uncertainty, and un-ionized ammonia ($\text{NH}_3$) speciation (Section 5).
5. A **hardened adoption mapping** into `csodata v2` (`src/csodata/ingest/wwtw_flows.py` and `src/csodata/analytics/wwtw_forensics.py`) (Section 6).

---

## 2. Audit of SOSCA's Listed and Inline Grey/Regulatory References

| SOSCA Citation (p. 9 / Inline) | Verified Provenance & Technical Context | Audit & Limitation Note |
| --- | --- | --- |
| **Southern Water 15MCERT data** | Continuous 15-minute flow telemetry certified under the EA **MCERTS** (*Monitoring Certification Scheme* for self-monitoring of effluent flow, U_MON4 / U_MON5). | Statutory combined MCERTS flow uncertainty is **±8%** at the 95% confidence level. Measures `FFT` (post-screen pass-forward) and `FFW` (final effluent), *not* gross incoming Flow To Works (`FTW`). |
| **Southern Water Flow & Spill Report** | EDM spill start/stop logs (U_MON3) paired with daily treated Final Effluent (`m³`). | EDM records duration and EA 12/24-hour block counts only; it does not measure overflow depth, weir head, or spill volume. |
| **Southern Water Crude Influent and Final Effluent sample results** | Statutory **Operator Self-Monitoring (OSM)** / Urban Waste Water Treatment Regulations (UWWTR) compliance sampling (26 days/yr at Budds Farm: separate crude influent at Eastney PS & Havant inlet; consolidated Final Effluent). | Spot/grab or morning-timed samples (~09:45–11:00) multiplied by 24 h daily volume introduce strong diurnal concentration bias (Ort et al., 2010). |
| **Ricardo Energy & Environment Nutrient Neutral Review (16 June 2020)** | Technical review for Partnership for South Hampshire (PfSH) / Havant Borough Council assessing nutrient budgets from new residential development draining to Budds Farm WwTW into Solent European designated marine sites (Langstone & Chichester Harbours SPA/SAC/Ramsar). | Establishes the Habitats Regulations Assessment (HRA) nutrient-neutrality basis; SOSCA notes that Solent estuaries differ fundamentally from phosphorus-limited freshwater catchments such as Windermere or the Wye. |
| **Natural England (inline, pp. 3, 8: `2.75 mg/L` TN & Nutrient Neutrality)** | Natural England nutrient-neutrality advice and Water Framework Directive (WFD) transitional/coastal Dissolved Inorganic Nitrogen (DIN) benchmarks. | Regulatory eutrophication standards in estuaries are salinity-normalised winter DIN thresholds rather than a universal `2.75 mg/L` WwTW effluent limit. |
| **Budds Farm WwTW report by WaterProjectOnline by Steve Gray** | *Water Projects Online* engineering case study by Steve Gray (Project Manager, Trant Engineering; designer Grontmij; Tier 1 BTU) on Budds Farm WwTW inlet pumping, storm/full-treatment screening, MCC, and storm-pump upgrades (~2,400 L/s capacity serving ~400,000 population equivalent across Portsmouth, Havant, Waterlooville, and Hayling Island). | Confirms physical works configuration and emergency overflow pathway to Brockhampton Creek / Langstone Harbour; predates the 2024 Havant Thicket recycling proposals. |
| **Office for Environmental Protection (OEP), May 2024 (inline, p. 9: Dame Glenys Stacey)** | OEP statutory review: *A review of implementation of the Water Framework Directive Regulations and River Basin Management Planning in England* (May 2024). Assessed England will miss the 77% Good Ecological Status target by 2027 by a considerable margin (worst-case projection: 21%). | Verbatim quotes in SOSCA p. 9 match the May 2024 OEP report and Chair statement. |
| **Chichester Harbour Partners study group (inline, p. 8)** | Clean Harbours Partnership (CHP) citizen-science collaboration with the University of Portsmouth (Prof. A. T. Ford), Brunel University London (Dr T. H. Miller), and Imperial College London (Prof. L. Barron) ("Project Spotlight"). | Now published in peer-reviewed form by Uhlhorn et al. (2025), confirming >100 pharmaceuticals, pesticides, and PFAS spiking >100× after CSO discharges in Chichester and Langstone Harbours. |
| **Southern Water (2011) *Management of Wastewater in Portsmouth and Havant*; Portsmouth Water *Thicket Reservoir Design & Access Statement*; Southern Water *Thicket Reservoir 2024 Consultation Brochure*** | Catchment transfer architecture (52 Portsmouth PS → Eastney PS → 8 km tunnel → Budds Farm; 15 eastern PS) and the 2024 Hampshire Water Transfer & Water Recycling Project (80 Ml/d Budds Farm FE → Reverse Osmosis [RO] plant → 60 Ml/d purified water to Havant Thicket Reservoir + 20 Ml/d RO concentrate via the 5.7 km Long Sea Outfall to the Solent). | At 75% RO water recovery ($R = 0.75$), rejected solutes and persistent micropollutants experience up to a **4× concentration factor** ($1 / (1 - R)$) in the 20 Ml/d Solent concentrate stream. |
| **Southern Water press statements / BBC News / Havant Borough Matters** | Public media coverage of "up to 95% diluted" statements and £10bn industry spill-count targets (400,000 → 260,000 spills). | Directly contextualised in peer-reviewed literature by Ford et al. (2025, *Nature Water*) on water-industry doubt-manufacturing and blame-deflection strategies. |

---

## 3. DuckDB Cross-Check: Budds Farm System Permits (2024–2025 EA Returns)

Querying `ea_annual_returns` in `data/csodata.duckdb` confirms that all four overflows in the Budds Farm / Eastney / Fort Cumberland system remain active high-duration emitters after SOSCA's 2023 study year:

| `unique_id` | Permit Ref | Site Name (EA) | Asset Type | 2023 (SOSCA) Spills / Hours | 2024 (EA Return) Spills / Hours / EDM% | 2025 (EA Return) Spills / Hours / EDM% |
| --- | --- | --- | --- | --- | --- | --- |
| `SWS00120` | `A00752` | BUDDS FARM HAVANT CEO | Inlet SO at WwTW | — | 5 / 14.3 h / 99.99% | 3 / 7.5 h / 99.50% |
| `SWS00121` | `A00751` | BUDDS FARM WWTW | Storm tank at WwTW | 94 / 1,253.0 h | 94 / 1,292.1 h / 99.86% | 52 / 628.4 h / 99.49% |
| `SWS00325` | `A00753` | FORT CUMBERLAND STORMWATER TANKS | Storm discharge at PS | 24 / 107.5 h | 13 / 44.0 h / 97.30% | 9 / 23.5 h / 99.81% |
| `SWS00416` | `A00754` | HENDERSON ROAD EASTNEY WPS | Inlet SO at WwTW | 140 / 1,179.4 h | 124 / 883.9 h / 99.78% | 86 / 499.6 h / 97.52% |

Note also that in `data/csodata.duckdb`, `assets.dwf_consent_m3d` is currently `NULL` across all 19,030 UK assets—directly motivating Phase 2 of this adoption plan and closing `[DATA NEEDED]` item #3 in `reports/paper1_temporal_geographical_cso_draft.md`.

---

## 4. Thematic Cross-Reference to Peer-Reviewed Literature

### Theme 1: CSO Wastewater Proportion, "Up to 95% Diluted" Framing, and First Flush
SOSCA's core empirical rebuttal of *"up to 95% diluted"* claims aligns with international urban-drainage and UK regulatory studies. Ford, Singer, Hammond, and Woodward (2025) document how English water companies deploy selective dilution and *"non-impacting"* framing to manufacture doubt around sewage pollution. Empirical CSO characterisation studies consistently measure domestic wastewater fractions between ~10% and >60% depending on storm intensity and catchment imperviousness (Botturi et al., 2020; Madoux-Humery et al., 2013; Petrie, 2021). Crucially, Bertrand-Krajewski et al. (1998) established that in-sewer sediment scouring during storm onset creates a **first-flush** effect where suspended solids, particulate organic matter, and adsorbed micropollutants exceed simple hydraulic mixing ratios—a finding confirmed for hormones, pharmaceuticals, and faecal tracers in CSO plumes (Kay et al., 2016; Launay et al., 2016; Phillips et al., 2012).

### Theme 2: Hydrograph Separation, Sewer Infiltration & Inflow (I&I), Tracer EMMA, and Sampling Uncertainty
SOSCA attempts two-component hydrograph separation using dry-weather vs. wet-weather `FFW`/`FFT` and Total Nitrogen (TN). Peer-reviewed sewer-hydrology literature demonstrates that **End-Member Mixing Analysis (EMMA)** requires **conservative, chemically stable tracers**—such as water stable isotopes ($\delta^{18}\text{O}$, $\delta^2\text{H}$), dissolved sulphate, chloride (outside road-salting periods), or persistent artificial sweeteners/pharmaceuticals like carbamazepine and acesulfame—rather than biologically reactive TN (Houhou et al., 2009; Kracht et al., 2007, 2008; Staufer et al., 2012). Recent global reviews of extraneous water in sewers (Zeydalinejad et al., 2024; Zhang et al., 2025) also show that winter groundwater infiltration elevates January baseflow well above June dry-weather flow (DWF), meaning a June baseline underestimates winter clear-water dilution. Furthermore, Ort et al. (2010) proved that single daytime grab samples (such as SOSCA's 09:45–11:00 OSM samples) can misestimate 24-hour pollutant loads by 20–50%+ due to intra-day domestic concentration pulses.

### Theme 3: EDM Duration vs. Volume, MCERTS `FFT` Forensics, and UK WwTW Capacity Bottlenecks
SOSCA's observation that EDM spill counts and durations omit volume—and that spill-count reduction targets can be gamed via fewer, longer spills—is strongly supported by UK empirical work. Giakoumis and Voulvoulis (2023, 2026) linked EA EDM returns to WwTW asset types and discharge consents, showing that WwTW storm tanks and inlet overflows dominate national spill hours (corroborated by our 5-year UK analysis in `paper1`, where WwTW assets are 20.9% of English assets but 57.5% of spill hours). Ford, Boakes, Richardson, and Owens (2025) exposed `+46.84%` receptor-list double-counting and *"non-impacting"* classification artefacts in Southern Water's 2020–2023 Beachbuoy archive. Most importantly, **Hammond et al. (2021)** demonstrated that comparing 15-minute MCERTS `FFT` against permitted `PFR` (`fft_consent_ls`) directly detects illegal "early spilling" without needing chemistry data—automating the visual threshold check SOSCA performed on p. 5. Complementary European studies show how parsimonious hydraulic/quality models and online level sensors can estimate CSO spill volumes where flow meters are absent (Bertels et al., 2023; Brzezinska et al., 2016; Montserrat et al., 2014; Perry et al., 2023; Wambecq et al., 2023).

### Theme 4: Wet-Weather WwTW Treatment Efficacy Degradation and Absence of UV Disinfection
SOSCA documents Budds Farm TN removal dropping from `64.94%–80.15%` during DWF (`27/06/23`) to `46.18%–58.11%` during wet-weather peak flow (`12/01/23`), and highlights the absence of UV disinfection. Full-scale WwTW studies confirm that hydraulic surges shorten hydraulic retention time (HRT), wash out slow-growing nitrifiers and activated-sludge biomass, and degrade both nitrogen and phosphorus removal (Hu et al., 2025; Lawrence et al., 2024; Stinson et al., 2009). Regarding pathogens, Kay et al. (2007) quantified UK WwTW faecal indicator organism (FIO) concentrations across treatment tiers, showing that secondary biological treatment without UV disinfection typically achieves only 1–2 log reduction (leaving $\sim 10^4\text{–}10^5$ CFU/100 mL *E. coli* in Final Effluent), whereas UV disinfection achieves 4–5 log reduction. Un-disinfected effluents and storm overflows also act as pathways for antimicrobial resistance genes (ARGs) into coastal waters (Rizzo et al., 2013; Tipper et al., 2024).

### Theme 5: Langstone & Chichester Harbours Chemical Cocktails, N-Limited Eutrophication, and $\text{NH}_3$ Toxicity
SOSCA critiques applying uniform freshwater nutrient-neutrality rules (designed around phosphorus-limited lakes/rivers) to the Solent harbours. Coastal biogeochemistry confirms that temperate estuaries and marine harbours are predominantly **nitrogen-limited** (Howarth & Marino, 2006), where excess nitrogen drives **opportunistic macroalgal mats** (*Ulva* spp.) monitored under the WFD (Scanlan et al., 2006). Moreover, recent Solent-specific studies by Uhlhorn et al. (2025), Ford and Ginley (2024), and Obanya et al. (2026) detected >100 pharmaceuticals, illicit drugs, pesticides, and PFAS in Langstone and Chichester Harbours—spiking >100-fold after CSO discharges. On fish toxicity (SOSCA p. 8), aquatic toxicology establishes that toxicity is governed by **un-ionized ammonia ($\text{NH}_3$)** rather than total ammonia nitrogen ($\text{TAN} = \text{NH}_3 + \text{NH}_4^+$), controlled by pH, temperature, and salinity (Eddy, 2005; Emerson et al., 1975; Ip & Chew, 2010; Xu et al., 2021).

### Theme 6: Havant Thicket Reverse Osmosis (RO) Concentrate Discharge
SOSCA raises concern over Southern Water's 2024 proposal to feed 80 Ml/d of Budds Farm FE into an RO plant (60 Ml/d purified water → Havant Thicket Reservoir; 20 Ml/d concentrate → Solent LSO). Peer-reviewed membrane-concentrate literature confirms that municipal wastewater RO concentrate (ROC) at ~75% recovery concentrates nutrients, recalcitrant dissolved organic matter (DOM), and trace organics ~4-fold, elevating acute biotoxicity unless treated via advanced oxidation, biological activated carbon, or engineered wetlands prior to discharge (Jones et al., 2018; Pérez-González et al., 2011; Scholes et al., 2021; Sun et al., 2014; Valdés et al., 2021).

### Theme 7: Constructed Wetlands Limits, Urbanisation, Climate Change, and UK Governance
SOSCA questions relying on constructed wetlands in dense, low-lying coastal catchments and highlights fragmented UK oversight (Defra, Ofwat, EA, Natural England, OEP). Review literature confirms that CSO treatment wetlands face severe land-area constraints in high-density urban catchments and vulnerability to coastal flooding, saline intrusion, and rising water tables (Masi et al., 2023; Sarti et al., 2024; Tao et al., 2014), while climate-driven extreme rainfall and urbanisation amplify combined-sewer overload (Miller & Hutchins, 2017; Whitehead et al., 2009). Governance analysis by Jaffer (2025) corroborates the structural regulatory fragmentation highlighted by the OEP (2024).

---

## 5. Reproducible Mathematical and Methodological Audit (SOSCA pp. 6–8)

### 5.1 Algebraic Bug in the Eastney TN Spill-Volume Calculation (pp. 7–8)
On p. 7, SOSCA reports paired Eastney crude influent and daily FE volumes:
- **Dry day (`27/06/23 @ 09:50`):** $Q_d = 42{,}619.08\text{ m}^3$, $C_d = 30.8\text{ mg/L TN} \implies L_d = 1{,}312.67\text{ kg TN}$.
- **Wet day (`12/01/23 @ 11:00`):** $Q_{\text{FE}} = 83{,}209.40\text{ m}^3$, $C_m = 18.5\text{ mg/L TN} \implies L_{\text{FE}} = 1{,}539.37\text{ kg TN}$.
- **Incremental load in treated flow:** $\Delta Q = 40{,}590.32\text{ m}^3$, $\Delta L = 226.71\text{ kg} \implies C_r = 5.59\text{ mg/L TN}$.

On p. 8, SOSCA then calculates total wet-day incoming volume $Q_T$ as:
$$Q_{T,\text{SOSCA}} = \frac{C_d Q_d}{C_m - C_r} = \frac{1{,}312.67\text{ kg}}{18.5 - 5.59\text{ mg/L}} = 101{,}678.5\text{ m}^3 \implies Q_{\text{spill}} = 101{,}678.5 - 83{,}209.4 = 18{,}469.1\text{ m}^3/\text{d}$$

However, the **exact two-component conservative mass balance** for mixing dry wastewater $(Q_d, C_d)$ with stormwater/I&I runoff $(Q_T - Q_d, C_r)$ to yield mixed concentration $C_m$ is:
$$C_m Q_T = C_d Q_d + C_r (Q_T - Q_d) \implies Q_T = Q_d \frac{C_d - C_r}{C_m - C_r}$$

SOSCA omitted $-C_r Q_d$ from the numerator. Substituting SOSCA's self-derived $C_r = 5.59\text{ mg/L}$ into the exact equation identically yields $Q_T = 83{,}209.4\text{ m}^3$ ($Q_{\text{spill}} \equiv 0$). Sensitivity testing across independent urban-stormwater TN literature values ($C_r \in [0, 4.0]\text{ mg/L}$) yields:

| Runoff TN $C_r$ (mg/L) | Exact $f_{ww}$ (%) | Exact $Q_T$ ($\text{m}^3/\text{d}$) | Implied $Q_T - Q_{\text{FE}}$ ($\text{m}^3/\text{d}$) | Diagnosis |
| --- | --- | --- | --- | --- |
| `0.00` | `60.1%` | `70,955.0` | `-12,254.4` | Non-physical ($Q_T < Q_{\text{FE}}$): TN is non-conservative (first-flush scour) and/or grab samples (09:50 vs 11:00) + winter I&I bias $Q_d$. |
| `2.00` | `57.3%` | `74,389.7` | `-8,819.7` | Same |
| `3.00` | `55.8%` | `76,439.4` | `-6,770.0` | Same |
| `4.00` | `54.1%` | `78,771.8` | `-4,437.6` | Same |
| `5.59` (self-derived) | `51.2%` | `83,209.4` | `0.0` | Circular identity ($C_r$ was solved from $Q_{\text{FE}}$) |

For **Havant** (`27/06/23`: $Q_d = 47{,}180.92\text{ m}^3, C_d = 54.4\text{ mg/L}$; `12/01/23`: $Q_{\text{FE}} = 122{,}907.49\text{ m}^3, C_m = 14.4\text{ mg/L}$), SOSCA assumed $C_r = 0$, so their equation *is* algebraically consistent ($Q_T = 178{,}239.0\text{ m}^3$, $Q_{\text{spill}} = 55{,}331.5\text{ m}^3$, $f_{ww} = 26.5\%$; at $C_r = 2.0\text{ mg/L}$, $Q_{\text{spill}} = 76{,}469.9\text{ m}^3$, $f_{ww} = 23.7\%$). However, Havant's dry-day TN (`54.4 mg/L`) is heavily elevated by unmeasured **tanker imports**, creating unquantified end-member uncertainty.

### 5.2 Other Methodological Refinements
- **Diurnal dilution denominator bias (p. 6):** Computing $f_{ww}(t) = Q_{\text{DWF}}(t) / Q_{\text{FFT}}(t)$ omits $Q_{\text{spill}}(t)$ from the denominator ($Q_{\text{FTW}} = Q_{\text{FFT}} + Q_{\text{spill}}$), making 48–54% an **upper bound** on hydraulic wastewater proportion during active spills.
- **Single-day linear annual extrapolation (p. 8):** Scaling one January storm day across 1,287 or 1,253 annual spill hours ignores weir hydraulics and storm-intensity distributions.
- **Un-ionized ammonia ($\text{NH}_3$) speciation (p. 8):** Using Emerson et al. (1975) with estuarine salinity adjustment (Eddy, 2005), Budds Farm's `11.8 mg/L` crude TAN at winter Solent conditions (`10 °C, pH 8.1, 33 PSU`) yields `~0.23 mg/L NH3-N` (~11× the UK WFD marine EQS of `0.021 mg/L NH3-N`), rising to `~0.41 mg/L NH3-N` (~20× EQS) at `18 °C`—providing a rigorous, defensible toxicological metric.
- **RO concentrate screening (p. 8):** At $R = 0.75$ (60 Ml/d permeate from 80 Ml/d feed) and 95%–100% rejection, `7.75 mg/L` TN in Budds Farm FE concentrates to `29.8–31.0 mg/L TN` (`3.85×–4.00×`) in the 20 Ml/d Solent LSO discharge.

---

## 6. Hardened Adoption Mapping into `csodata v2`

| SOSCA Concept | Hardened `csodata v2` Implementation | Evidence Tier |
| --- | --- | --- |
| DWF Permit Breach & Tanker Distortion | `audit_dwf_compliance()` in `wwtw_forensics.py` (EA Q90 + rain-screened dry days) | `Derived` |
| MCERTS `FFT` vs. `PFR` Threshold Check | `detect_early_spills_fft()` (Hammond et al., 2021 rule-based audit with ±8% MCERTS band & tank lag) | `Derived` |
| Diurnal DWF Baseline & Dilution Ratio | `estimate_diurnal_wastewater_fraction()` (96-bin BST/GMT rain-screened median; labelled upper bound) | `Modelled` |
| Tracer Mass Balance & Spill Volume | `estimate_spill_volume_emma()` (exact EMMA, conservative tracer preference, 5,000-draw Monte Carlo bounds, no annual extrapolation) | `Modelled` |
| Wet-Weather Treatment Efficacy & Toxicity | `analyze_treatment_efficacy_and_ro()` (full-dataset $\eta(Q)$ regression, Emerson $\text{NH}_3$ vs. WFD EQS, RO concentrate mass balance) | `Derived` / `Modelled` |

---

## 7. References (APA 7th Edition)

Bertels, D., De Meester, J., Dirckx, G., & Willems, P. A. (2023). Estimation of the impact of combined sewer overflows on surface water quality in a sparsely monitored area. *Water Research*. https://doi.org/10.1016/j.watres.2023.120498

Bertrand-Krajewski, J.-L., Chebbo, G., & Saget, A. (1998). Distribution of pollutant mass vs volume in stormwater discharges and the first flush phenomenon. *Water Research*. https://doi.org/10.1016/s0043-1354(97)00420-x

Botturi, A., Ozbayram, E. G., Tondera, K., Gilbert, N., Rouault, P., Caradot, N., Gutiérrez, O., Daneshgar, S., Frison, N., Akyol, Ç., Foglia, A., Eusebi, A. L., & Fatone, F. (2020). Combined sewer overflows: A critical review on best practice and innovative solutions to mitigate impacts on environment and human health. *Critical Reviews in Environmental Science and Technology*. https://doi.org/10.1080/10643389.2020.1757957

Brzezinska, A., Zawilski, M., & Sakson, G. (2016). Assessment of pollutant load emission from combined sewer overflows based on the online monitoring. *Environmental Monitoring and Assessment*. https://doi.org/10.1007/s10661-016-5461-6

Eddy, F. B. (2005). Ammonia in estuaries and effects on fish. *Journal of Fish Biology*. https://doi.org/10.1111/j.1095-8649.2005.00930.x

Emerson, K., Russo, R. C., Lund, R. E., & Thurston, R. V. (1975). Aqueous ammonia equilibrium calculations: Effect of pH and temperature. *Journal of the Fisheries Research Board of Canada*. https://doi.org/10.1139/f75-274

Ford, A. T., Boakes, R., Richardson, J., & Owens, M. (2025). A comprehensive analysis of combined stormwater overflow (CSO) discharges to coastal waters and data communications by a UK water company between 2021 and 2023. *Environmental Science: Water Research & Technology*. https://doi.org/10.1039/d4ew00693c

Ford, A. T., & Ginley, F. (2024). Insights into PFAS contaminants before and after sewage discharges into a marine protected harbour. *Chemosphere*. https://doi.org/10.1016/j.chemosphere.2024.143526

Ford, A. T., Singer, A. C., Hammond, P., & Woodward, J. C. (2025). Water industry strategies to manufacture doubt and deflect blame for sewage pollution in England. *Nature Water*. https://doi.org/10.1038/s44221-024-00370-y

Giakoumis, T., & Voulvoulis, N. (2023). Combined sewer overflows: Relating event duration monitoring data to wastewater systems' capacity in England. *Environmental Science: Water Research & Technology*. https://doi.org/10.1039/d2ew00637e

Giakoumis, T., & Voulvoulis, N. (2026). The pollution load of combined sewer overflows and risks to England's waterbodies: Relating event duration monitoring data to discharge consents from wastewater treatment works. *Environmental Science: Water Research & Technology*. https://doi.org/10.1039/d5ew00860c

Hammond, P., Suttie, M., Lewis, V. T., Smith, A. P., & Singer, A. C. (2021). Detection of untreated sewage discharges to watercourses using machine learning. *npj Clean Water*. https://doi.org/10.1038/s41545-021-00108-3

Houhou, J., Lartiges, B., France-Lanord, C., Guilmette, C., Poix, S., & Mustin, C. (2009). Isotopic tracing of clear water sources in an urban sewer: A combined water and dissolved sulfate stable isotope approach. *Water Research*. https://doi.org/10.1016/j.watres.2009.09.024

Howarth, R. W., & Marino, R. M. (2006). Nitrogen as the limiting nutrient for eutrophication in coastal marine ecosystems: Evolving views over three decades. *Limnology and Oceanography*. https://doi.org/10.4319/lo.2006.51.1_part_2.0364

Hu, J., Jiang, L.-M., Wang, L., Ding, X., Han, X., Zhang, Y., Wei, H., Qiu, Z., An, Y., & Zhou, Z. X. (2025). Differential impacts of rain event and continuous rainfall on biological phosphorus removal of a full-scale wastewater treatment plant: Performance analysis and optimization strategies. *Journal of Environmental Management*. https://doi.org/10.1016/j.jenvman.2025.126385

Ip, Y. K., & Chew, S. F. (2010). Ammonia production, excretion, toxicity, and defense in fish: A review. *Frontiers in Physiology*. https://doi.org/10.3389/fphys.2010.00134

Jaffer, S. (2025). The regulation, governance and performance of the water and sewerage industry in England and Wales. *International Journal of Water Resources Development*. https://doi.org/10.1080/07900627.2024.2442449

Jones, E. R., Qadir, M., van Vliet, M. T. H., Smakhtin, V. U., & Kang, S. (2018). The state of desalination and brine production: A global outlook. *The Science of The Total Environment*. https://doi.org/10.1016/j.scitotenv.2018.12.076

Kay, D., Crowther, J., Stapleton, C., Wyer, M. D., Fewtrell, L., Edwards, A., Francis, C., McDonald, A. T., Watkins, J. W., & Wilkinson, J. (2007). Faecal indicator organism concentrations in sewage and treated effluents. *Water Research*. https://doi.org/10.1016/j.watres.2007.07.036

Kay, P., Hughes, S. R., Ault, J. R., Ashcroft, A. E., & Brown, L. E. (2016). Widespread, routine occurrence of pharmaceuticals in sewage effluent, combined sewer overflows and receiving waters. *Environmental Pollution*. https://doi.org/10.1016/j.envpol.2016.10.087

Kracht, O., Gresch, M., & Gujer, W. (2007). A stable isotope approach for the quantification of sewer infiltration. *Environmental Science & Technology*. https://doi.org/10.1021/es062960c

Kracht, O., Gresch, M., & Gujer, W. (2008). Innovative tracer methods for sewer infiltration monitoring. *Urban Water Journal*. https://doi.org/10.1080/15730620802180802

Launay, M. A., Dittmer, U., & Steinmetz, H. (2016). Organic micropollutants discharged by combined sewer overflows – Characterisation of pollutant sources and stormwater-related processes. *Water Research*. https://doi.org/10.1016/j.watres.2016.07.068

Lawrence, J., Giurea, R., & Bettinetti, R. (2024). The impact of seasonal variations in rainfall and temperature on the performance of wastewater treatment plant in the context of environmental protection of Lake Como, a tourist region in Italy. *Applied Sciences*. https://doi.org/10.3390/app142411721

Madoux-Humery, A.-S., Dorner, S. M., Sauvé, S., Aboulfadl, K., Galarneau, M., Servais, P., & Prévost, M. (2013). Temporal variability of combined sewer overflow contaminants: Evaluation of wastewater micropollutants as tracers of fecal contamination. *Water Research*. https://doi.org/10.1016/j.watres.2013.04.030

Masi, F., Sarti, C., Cincinelli, A., Bresciani, R., Martinuzzi, N., Bernasconi, M., & Rizzo, A. (2023). Constructed wetlands for the treatment of combined sewer overflow upstream of centralized wastewater treatment plants. *Ecological Engineering*. https://doi.org/10.1016/j.ecoleng.2023.107008

Miller, J. D., & Hutchins, M. G. (2017). The impacts of urbanisation and climate change on urban flooding and urban water quality: A review of the evidence concerning the United Kingdom. *Journal of Hydrology: Regional Studies*. https://doi.org/10.1016/j.ejrh.2017.06.006

Montserrat, A., Bosch, L., Kiser, M. A., Poch, M., & Corominas, L. (2014). Using data from monitoring combined sewer overflows to assess, improve, and maintain combined sewer systems. *The Science of The Total Environment*. https://doi.org/10.1016/j.scitotenv.2014.10.087

Obanya, H. E., Ginley, F., Payne, M. R., & Ford, A. T. (2026). PFAS contaminants in surface waters, effluents, sediments and coastal food webs off the Solent coastline UK. *Marine Environmental Research*. https://doi.org/10.1016/j.marenvres.2026.108094

Office for Environmental Protection. (2024). *A review of implementation of the Water Framework Directive Regulations and River Basin Management Planning in England*. https://www.theoep.org.uk/

Ort, C., Lawrence, M. G., Rieckermann, J., & Joss, A. (2010). Sampling for pharmaceuticals and personal care products (PPCPs) and illicit drugs in wastewater systems: Are your conclusions valid? A critical review. *Environmental Science & Technology*. https://doi.org/10.1021/es100779n

Pérez-González, A., Urtiaga, A. M., Ibáñez, R., & Ortíz, I. (2011). State of the art and review on the treatment technologies of water reverse osmosis concentrates. *Water Research*. https://doi.org/10.1016/j.watres.2011.10.046

Perry, W. B., Ahmadian, R., Munday, M., Jones, O. D., Ormerod, S. J., & Durance, I. (2023). Addressing the challenges of combined sewer overflows. *Environmental Pollution*. https://doi.org/10.1016/j.envpol.2023.123225

Petrie, B. (2021). A review of combined sewer overflows as a source of wastewater-derived emerging contaminants in the environment and their management. *Environmental Science and Pollution Research*. https://doi.org/10.1007/s11356-021-14103-1

Phillips, P. J. J., Chalmers, A. T., Gray, J. L., Kolpin, D. W., Foreman, W. T., & Wall, G. R. (2012). Combined sewer overflows: An environmental source of hormones and wastewater micropollutants. *Environmental Science & Technology*. https://doi.org/10.1021/es3001294

Rizzo, L., Manaia, C. M., Merlin, C., Schwartz, T., Dagot, C., Ploy, M.-C., Michael, I., & Fatta-Kassinos, D. (2013). Urban wastewater treatment plants as hotspots for antibiotic resistant bacteria and genes spread into the environment: A review. *The Science of The Total Environment*. https://doi.org/10.1016/j.scitotenv.2013.01.032

Sarti, C., Cincinelli, A., Bresciani, R., Rizzo, A., Chelazzi, D., & Masi, F. (2024). Microplastic removal and risk assessment framework in a constructed wetland for the treatment of combined sewer overflows. *The Science of The Total Environment*. https://doi.org/10.1016/j.scitotenv.2024.175864

Scanlan, C., Foden, J., Wells, E., & Best, M. (2006). The monitoring of opportunistic macroalgal blooms for the Water Framework Directive. *Marine Pollution Bulletin*. https://doi.org/10.1016/j.marpolbul.2006.09.017

Scholes, R. C., Stiegler, A. N., Anderson, C. M., & Sedlak, D. L. (2021). Enabling water reuse by treatment of reverse osmosis concentrate: The promise of constructed wetlands. *ACS Environmental Au*. https://doi.org/10.1021/acsenvironau.1c00013

Staufer, P., Scheidegger, A., & Rieckermann, J. (2012). Assessing the performance of sewer rehabilitation on the reduction of infiltration and inflow. *Water Research*. https://doi.org/10.1016/j.watres.2012.07.001

Stinson, M. K., Field, R., & Rukovets, R. B. (2009). Impact of wet-weather peak flow blending on disinfection and treatment: A case study at three wastewater treatment plants. *Proceedings of the Water Environment Federation*. https://doi.org/10.2175/193864709793848329

Sun, Y., Gao, Y., Hu, H.-Y., Tang, F., & Yang, Z. (2014). Characterization and biotoxicity assessment of dissolved organic matter in RO concentrate from a municipal wastewater reclamation reverse osmosis system. *Chemosphere*. https://doi.org/10.1016/j.chemosphere.2014.09.024

Tao, W., Bays, J. S., Meyer, D. J., Smardon, R. C., & Levy, Z. F. (2014). Constructed wetlands for treatment of combined sewer overflow in the US: A review of design challenges and application status. *Water*. https://doi.org/10.3390/w6113362

Tipper, H. J., Stanton, I. C., Payne, R. A., Read, D. S., & Singer, A. C. (2024). Do storm overflows influence AMR in the environment and is this relevant to human health? A UK perspective on a global issue. *Water Research*. https://doi.org/10.1016/j.watres.2024.121952

Uhlhorn, J., Ng, K. T., Barron, L., Ford, A. T., & Miller, T. H. (2025). Chemical profiling of surface water and biota in protected marine harbours impacted by combined sewer overflows. *Environment International*. https://doi.org/10.1016/j.envint.2025.109417

Valdés, H., Saavedra, A., Flores, M., Vera-Puerto, I. L., Aviña, H., & Belmonte, M. (2021). Reverse osmosis concentrate: Physicochemical characteristics, environmental impact, and technologies. *Membranes*. https://doi.org/10.3390/membranes11100753

Wambecq, T., Kroll, S., Van Assel, J., & Delgado, R. (2023). CSO Generator—A parsimonious wastewater quality model for combined sewer overflows. *Water*. https://doi.org/10.3390/w15193424

Whitehead, P. G., Wilby, R. L., Battarbee, R. W., Kernan, M., & Wade, A. J. (2009). A review of the potential impacts of climate change on surface water quality. *Hydrological Sciences Journal*. https://doi.org/10.1623/hysj.54.1.101

Xu, Z., Cao, J., Qin, X., Qiu, W., Mei, J., & Xie, J. (2021). Toxic effects on bioaccumulation, hematological parameters, oxidative stress, immune responses and tissue structure in fish exposed to ammonia nitrogen: A review. *Animals*. https://doi.org/10.3390/ani11113304

Zeydalinejad, N., Javadi, A. A., & Webber, J. L. (2024). Global perspectives on groundwater infiltration to sewer networks: A threat to urban sustainability. *Water Research*. https://doi.org/10.1016/j.watres.2024.122098

Zhang, H., Jia, H., Mels, A. R., Rijnaarts, H. H. M., & Chen, W.-S. (2025). Extraneous water in sewer systems: A comprehensive review on sewer infiltration and inflow quantification, localization and mitigation. *Water Research X*. https://doi.org/10.1016/j.wroa.2025.100426
