# EIR / EIRs Request Kit: CSO Event Duration Monitor (EDM) Hardware Types

Public UK water-company feeds, Environment Agency (EA) annual returns, NRW returns, and Scottish Water / SEPA datasets **do not disclose the physical sensor or logger hardware** installed at each storm overflow.

Under the **Environmental Information Regulations 2004 (EIR)** (England & Wales) and the **Environmental Information (Scotland) Regulations 2004 (EIRs)**, discharge monitoring infrastructure constitutes environmental information and can be requested from each Water and Sewerage Company (WaSC).

---

## 1. Ready-to-Send Request Letter (England & Wales — EIR 2004)

> **Subject:** Environmental Information Regulations 2004 Request — Event Duration Monitor (EDM) Sensor & Logger Hardware Inventory
>
> Dear Information Governance / EIR Team,
>
> Under the Environmental Information Regulations 2004 (EIR), please provide the following information in machine-readable CSV or Excel format for every permitted storm overflow / combined sewer overflow (CSO) in your operational area that is equipped with an Event Duration Monitor (EDM):
>
> **Tier 1 — Asset Identifier & Sensing Principle (core request):**
> 1. **EA / NRW Unique ID** (as reported in the EDM Annual Return, e.g. `unique_id`) and **Environmental Permit Reference**.
> 2. **Site Name** and **National Grid Reference (NGR)** (or Easting/Northing).
> 3. **Primary sensing / measurement principle** used to detect overflow activation at that site (for example: non-contact ultrasonic, non-contact radar, mechanical float switch / ballcock, tilt switch, optical / infrared probe, hydrostatic pressure transducer, conductivity / electrode probe, pump-run signal, flow meter, or dual/hybrid).
> 4. **Telemetry mode** (e.g. near-real-time cellular/radio telemetry, SCADA, or local non-telemetry data logger).
>
> **Tier 2 — Instrument Detail (where held in central asset/telemetry systems):**
> 5. **Instrument manufacturer / make** and **model** (if held centrally).
> 6. **MCERTS certification status** (Yes/No) and **initial installation / commission year**.
>
> **Format & Proportionality (Reg. 6 & Reg. 12(4)(b)):**
> - Please supply the data as a single CSV or `.xlsx` table keyed by `unique_id` and `permit_ref` (a 12-column template is available if helpful).
> - If manufacturer/model details for legacy installations are held only in local contractor maintenance records and would trigger a manifestly unreasonable collation burden under Regulation 12(4)(b), please still disclose **Tier 1 (items 1–4)** from your central telemetry / SCADA / EDM asset register rather than refusing the request in full.
>
> Yours faithfully,  
> [Your Name]

### Scotland Variant (Scottish Water — EIRs 2004)

Replace `"Environmental Information Regulations 2004 (EIR)"` with `"Environmental Information (Scotland) Regulations 2004 (EIRs)"`, replace `"EA / NRW Unique ID"` with `"Scottish Water Asset ID (e.g. CSO001319) and SEPA CAR Licence / Permit Number"`, and replace `"Regulation 12(4)(b)"` with `"Regulation 10(4)(b)"`.

---

## 2. All 11 UK Water & Sewerage Companies

| Company Key (`--company`) | Water Company | Regulator | Recommended Channel |
|---|---|---|---|
| `anglian_water` | Anglian Water | EA | WhatDoTheyKnow / Anglian EIR inbox |
| `northumbrian_water` | Northumbrian Water | EA | WhatDoTheyKnow / Northumbrian EIR inbox |
| `severn_trent` | Severn Trent Water | EA | WhatDoTheyKnow / Severn Trent EIR inbox |
| `southern_water` | Southern Water | EA | WhatDoTheyKnow / Southern Water EIR inbox |
| `southwest_water` | South West Water | EA | WhatDoTheyKnow / SWW EIR inbox |
| `thames_water` | Thames Water | EA | WhatDoTheyKnow / Thames Water EIR inbox |
| `united_utilities` | United Utilities | EA | WhatDoTheyKnow / UU EIR inbox |
| `wessex_water` | Wessex Water | EA | WhatDoTheyKnow / Wessex Water EIR inbox |
| `yorkshire_water` | Yorkshire Water | EA | WhatDoTheyKnow / Yorkshire Water EIR inbox |
| `welsh_water` | Welsh Water (Dŵr Cymru) | NRW | WhatDoTheyKnow / Dŵr Cymru EIR inbox |
| `scottish_water` | Scottish Water | SEPA | WhatDoTheyKnow / Scottish Water FOI/EIRs |

---

## 3. Importing Disclosed CSVs into `csodata`

A blank starter CSV matching the expected columns is at [`reports/eir_sensor_template.csv`](eir_sensor_template.csv). Header aliases such as `monitor_type`, `technology`, `permit_number`, and `uid` are also accepted automatically.

Canonical `sensor_type` categories recognized by `csodata`:
- `ultrasonic`, `radar`, `float_switch` (includes `ballcock`), `tilt_switch`, `optical`, `pressure_transducer`, `conductivity_probe`, `pump_run`, `flow_meter`, `hybrid`, `other`.

Once you receive a response CSV (e.g. `data/eir/thames_sensors.csv`):

```bash
# 1. Import and cross-walk to assets (by unique_id, with permit_ref fallback)
uv run csodata import-sensors data/eir/thames_sensors.csv --company thames_water --source-ref EIR-2026-TW

# 2. Re-export the static observatory bundles
uv run csodata export-web

# 3. Rebuild or preview the web observatory
cd web && npm run build
```

Once imported, the **Live UK Map** (`Color by -> Sensor (EIR)`), outfall detail drawer, and **Forensics & ML** tab will automatically render the disclosed hardware breakdown.
