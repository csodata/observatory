# Outstanding Work Plan (`csodata v2` & Budds Farm / Paper 1)

This document records all remaining work items as of 20 December 2026 so they can be resumed directly in a future session.

---

## 1. Immediate Wrap-Up (Part 4 — Ready to Execute)

1. **Add missing unit tests:**
   - Create `tests/test_spatial_and_capacity.py` covering `compute_global_morans_i`, `compute_lisa_clusters`, and `analyze_dwf_capacity_covariates` in [spatial_and_capacity.py](file:///Users/rjb/Downloads/stormwater2/src/csodata/analytics/spatial_and_capacity.py).
   - Extend [test_wwtw_forensics.py](file:///Users/rjb/Downloads/stormwater2/tests/test_wwtw_forensics.py) with tests for `parse_nrw_consents_csv` ([consents.py](file:///Users/rjb/Downloads/stormwater2/src/csodata/ingest/consents.py)) and mocked `fetch_ea_national_ammonium_sondes` ([wwtw_flows.py](file:///Users/rjb/Downloads/stormwater2/src/csodata/ingest/wwtw_flows.py)).

2. **Tighten [.gitignore](file:///Users/rjb/Downloads/stormwater2/.gitignore):**
   - Ignore `.claude/`, `.licenses/`, `ops/cron-trigger/.wrangler/`, and `web/public/data/history/`.

3. **Run full verification suite:**
   ```bash
   uv run ruff check src tests
   uv run pytest -v
   cd web && npm run build
   ```

4. **Create clean logical local git commits (do not push until requested):**
   1. `docs: Budds Farm academic cross-reference, BibTeX, EIR kit, and design docs`
   2. `feat(csodata): EA/NRW consents, WwTW forensics, Solent/national WQ sondes, and spatial/capacity analytics`
   3. `feat(web): design-language alignment, semantic status tokens, and WwTW/Budds Farm observatory UI`
   4. `docs(paper1): integrate UK spatial autocorrelation (Moran's I / LISA) and WwTW DWF capacity results`

5. **Stop background preview server:**
   - Stop the Vite preview server running on `http://127.0.0.1:4173` once manual visual inspection is complete.

---

## 2. Web UI Visual & Design Checklist Items

Per [review-checklist.md](file:///Users/rjb/Downloads/stormwater2/docs/design/review-checklist.md) and [assessment-2026-12.md](file:///Users/rjb/Downloads/stormwater2/docs/design/assessment-2026-12.md):

- **Visual & contrast inspection:** Open `http://127.0.0.1:4173` (or `cd web && npm run dev`) in a browser and inspect the **Coastal & Solent** WwTW/Budds Farm/Solent sondes section (`#wwtw-forensics-content`) and the **Outfall Drawer** (`Reported` DWF/FFT/tank/UV rows) in both light and dark themes at `375 px` and `1600 px`, verifying 4.5:1 text / 3:1 mark contrast and capturing screenshots.
- **National EA sonde UI surfacing (optional):** The `40` national EA Hydrology continuous ammonium sondes (`2,000` readings) are already exported in `national_sonde_summary` inside [wwtw_forensics.json](file:///Users/rjb/Downloads/stormwater2/web/public/data/wwtw_forensics.json), but only the `8` Solent harbour sondes are currently tabled in `#wwtw-solent-sondes-table`.
- **Remaining P2/P3 polish from [assessment-2026-12.md](file:///Users/rjb/Downloads/stormwater2/docs/design/assessment-2026-12.md):**
  - Split any remaining multi-figure KPIs (e.g. `Storm / Low-Rain / Infil.`), enforce declarative chart titles, align per-layer timestamps, and add "Copy chart as image" / "Copy citation" affordances across all charts.

---

## 3. Paper 1 Pre-Submission Items ([paper1_temporal_geographical_cso_draft.md](file:///Users/rjb/Downloads/stormwater2/reports/paper1_temporal_geographical_cso_draft.md) §4.4)

*(Items #2 Spatial autocorrelation and #3 WwTW DWF capacity covariates are now resolved in §§2.6, 3.6.)*

- **Item #1 (`[DATA NEEDED]` Gridded rainfall normalisation):** Integrate annual/monthly gridded rainfall (Met Office HadUK-Grid or ERA5) by WaSC and OS Open Rivers basin to compute rainfall-normalised spill performance rankings (`spill hours per mm` / residualised regressions).
- **Item #4 (`[DATA NEEDED]` Multi-season live telemetry accumulation):** Accumulate 15-minute `csodata poll` snapshots across winter and summer seasons to test Missing-Not-At-Random (MNAR) monitor failure, storm-correlated blackouts, and silent retrospective timestamp edits directly.
- **Manuscript completion:** Generate publication-ready figures replacing `[Figure 1–5 — Placeholder]`, complete co-author affiliations/contributions, and mint the Zenodo archive DOI upon submission.

---

## 4. Primary Budds Farm / WwTW EIR Data Collection

Send Environmental Information Regulations 2004 (EIR) requests to Southern Water (and other target WaSCs) using [eir_wwtw_flow_quality_request.md](file:///Users/rjb/Downloads/stormwater2/reports/eir_wwtw_flow_quality_request.md) and the starter CSV templates ([eir_mcerts_flow_template.csv](file:///Users/rjb/Downloads/stormwater2/reports/eir_mcerts_flow_template.csv), [eir_osm_quality_template.csv](file:///Users/rjb/Downloads/stormwater2/reports/eir_osm_quality_template.csv)) to obtain:

1. **15-minute MCERTS `FFT`/`FFW` and daily `FE` CSVs** — enables live Hammond `FFT < PFR` early-spill detection and EA Q90 DWF audits via:
   ```bash
   uv run csodata import-mcerts <csv> --asset-uid southern_water:SWS00121 --stream-type fft
   uv run csodata analyze-wwtw --asset-uid southern_water:SWS00121 --ro-recovery 0.75
   ```
2. **Paired Crude Influent & Final Effluent OSM chemistry** — specifically requesting **Chloride** and **Conductivity** (conservative tracers) plus `grab` vs. `24-hour composite` metadata via `uv run csodata import-osm-samples <csv>`.
3. **Daily/monthly tanker import volumes** — needed to separate domestic catchment baseflow from imported cesspit/inter-works tankered waste at tanker-receiving works like Budds Farm.
