# EIR / EIRs Request Kit: WwTW MCERTS Flow, Paired OSM Chemistry, and Tanker Imports

Public UK water-company EDM feeds and annual returns disclose spill counts and durations, **not** 15-minute Flow Forward to Treatment (`FFT`), Flow From Works (`FFW`), paired Crude Influent / Final Effluent chemistry, or imported tanker volumes. Under the **Environmental Information Regulations 2004 (EIR)** (England & Wales) and **Environmental Information (Scotland) Regulations 2004 (EIRs)**, emissions and flow-monitoring records at permitted Wastewater Treatment Works (WwTWs) constitute environmental information.

This kit is designed to obtain the exact primary datasets needed for hardened mass-balance, early-spill (`FFT < PFR`), DWF-compliance, and treatment-efficacy analysis in `csodata v2`—specifically addressing the methodological gaps identified in the June 2024 SOSCA Budds Farm investigation (most notably **conservative tracers such as Chloride and Conductivity**, **grab vs. 24-hour composite metadata**, and **tanker import volumes**).

---

## 1. Ready-to-Send Request Letter (England & Wales — EIR 2004)

> **Subject:** Environmental Information Regulations 2004 Request — WwTW MCERTS Flow Telemetry, UWWTR/OSM Influent & Effluent Quality, and Tanker Imports for [Site Name / Permit Ref]
>
> Dear Information Governance / EIR Team,
>
> Under the Environmental Information Regulations 2004 (EIR), please provide the following environmental information in machine-readable CSV or Excel format for **[Site Name, e.g., Budds Farm WwTW]** (Environmental Permit **[Permit Ref, e.g., A00751 / A00752 / A00753 / A00754]**) for the period **[Start Date, e.g., 01/01/2023]** to **[End Date, e.g., 31/12/2025]**:
>
> **Tier 1 — Permit Parameters & 15-Minute MCERTS Flow Telemetry:**
> 1. Permitted **Dry Weather Flow (DWF)** (`m³/day`), **Flow to Full Treatment / Pass-Forward Flow (`FFT` / `PFR`)** (`L/s`), **storm containment tank capacity** (`m³`), and whether the works has **UV disinfection** installed.
> 2. **15-minute MCERTS flow time series** (`L/s`) for **Flow Forward to Treatment (`FFT`)** and **Flow From Works (`FFW`)** (and incoming **Flow To Works (`FTW`)** if metered), plus **daily Final Effluent (`FE`)** discharge volumes (`m³/day`).
>
> **Tier 2 — Paired Crude Influent & Final Effluent Chemistry (UWWTR / OSM):**
> 3. All statutory **Operator Self-Monitoring (OSM)** / UWWTR sample results for **Crude Influent** (identifying sub-catchment inlet where applicable, e.g. Eastney vs. Havant) and **Final Effluent**, including:
>    - Exact sample **date and time** (UTC or Europe/London with timezone stated) and **sampling mode** (`grab` vs. `24-hour flow/time-proportional composite`).
>    - Determinands: **Total Nitrogen (`TN`)**, **Ammoniacal Nitrogen (`NH4-N`)**, **Chloride (`Cl⁻`)**, **Electrical Conductivity (`µS/cm`)**, **BOD5**, **COD**, **Total Suspended Solids (`TSS`)**, **Total Phosphorus (`TP`)**, and **Orthophosphate**.
>
> **Tier 3 — Tanker Import Volumes (where the WwTW is a designated receiving centre):**
> 4. **Daily (or monthly) volume (`m³`)** of imported wastewater, cesspit/septic-tank waste, and inter-works tankered sludge/effluent discharged into the works inlet during the same period.
>
> **Format & Proportionality (Reg. 6 & Reg. 12(4)(b)):**
> - Please supply the data in CSV or `.xlsx` format. Starter templates are attached ([`eir_mcerts_flow_template.csv`](eir_mcerts_flow_template.csv) and [`eir_osm_quality_template.csv`](eir_osm_quality_template.csv)).
> - If Tier 3 tanker logs require separate extraction, please release **Tiers 1 and 2** immediately rather than delaying the full request.
>
> Yours faithfully,  
> [Your Name]

### Scotland Variant (Scottish Water — EIRs 2004)

Replace `"Environmental Information Regulations 2004 (EIR)"` with `"Environmental Information (Scotland) Regulations 2004 (EIRs)"`, replace `"Environmental Permit"` with `"SEPA CAR Licence"`, and replace `"Regulation 12(4)(b)"` with `"Regulation 10(4)(b)"`.

---

## 2. Importing Disclosed CSVs into `csodata v2`

```bash
# 1. (Optional) Update permit parameters (DWF, FFT, storm tank capacity, UV)
uv run csodata import-dwf-permits data/eir/budds_farm_permits.csv

# 2. Import 15-min MCERTS FFT / FFW or daily FE flow CSV
uv run csodata import-mcerts data/eir/budds_farm_fft_2023.csv \
  --asset-uid southern_water:SWS00121 \
  --permit-ref A00751 \
  --stream-type fft \
  --sub-catchment main \
  --source-eir-ref EIR-2026-SW

# 3. Import paired Crude Influent / Final Effluent OSM chemistry CSV
uv run csodata import-osm-samples data/eir/budds_farm_osm_2023.csv \
  --asset-uid southern_water:SWS00121 \
  --permit-ref A00751 \
  --source-ref EIR-2026-SW

# 4. Run hardened WwTW forensics (Q90 DWF, Hammond FFT<PFR, EMMA + Monte Carlo, Emerson NH3, RO)
uv run csodata analyze-wwtw \
  --asset-uid southern_water:SWS00121 \
  --ro-recovery 0.75 \
  --out-json data/exports/wwtw_forensics.json \
  --out-md reports/budds_farm_wwtw_forensics.md
```
