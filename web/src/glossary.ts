export interface GlossaryEntry {
  title: string;
  summary: string;
  formula: string;
  caveat?: string;
  methodAnchor?: string;
}

export const GLOSSARY = {
  data_freshness: {
    title: "Static Snapshot Freshness",
    summary:
      "This observatory is a static build updated on a 6-hour schedule from 15-minute archived water-company telemetry.",
    formula:
      "Latest build timestamp vs. each company's most recent polled observation (click the Snapshot badge for per-company times).",
    caveat: "Between 6-hour rebuilds, live feeds at individual water companies may have updated.",
    methodAnchor: "method-bitemporal",
  },
  status_discharging: {
    title: "Active Discharge",
    summary: "Monitor is currently reporting an active storm overflow discharge.",
    formula: "Latest polled status_code = 1.",
    caveat: "Active discharges are never hidden inside map clusters.",
    methodAnchor: "method-bitemporal",
  },
  status_recent_48h: {
    title: "Recent Discharge (≤48h)",
    summary: "Monitor is not currently discharging, but ended a spill within the past 48 hours of observation.",
    formula: "status_code = 0 AND latest_event_end_utc ≥ (observed_at_utc − 48 hours).",
    methodAnchor: "method-bitemporal",
  },
  status_not_discharging: {
    title: "Not Discharging",
    summary: "Monitor is online and had not reported a discharge in the 48 hours prior to observation.",
    formula: "status_code = 0 AND (no recent event or ended >48 hours before observed_at_utc).",
  },
  status_offline: {
    title: "Offline / No Data",
    summary: "Monitor telemetry is offline, faulted, or reporting an invalid/missing status.",
    formula: "status_code = -1 in the latest water-company feed.",
    caveat: "High offline rates during heavy rain can mask spills (see Storm Blackouts).",
    methodAnchor: "method-bitemporal",
  },
  monitor_status: {
    title: "Monitor status",
    summary:
      "What each storm overflow monitor last reported to its water company. Select a status to show only those monitors, then select others to add them.",
    formula:
      "Discharging: status_code = 1. Recent ≤48 h: status_code = 0 and latest_event_end_utc within 48 hours of observed_at_utc. Not discharging: status_code = 0 with no such event. Offline: status_code = -1. Each count applies every filter except status.",
    caveat:
      "Not discharging does not mean the water is safe. Monitors record storm overflow discharges only, and an offline monitor may miss one.",
    methodAnchor: "method-bitemporal",
  },
  map_clusters: {
    title: "Clustered Monitors (Supercluster)",
    summary:
      "MapLibre groups nearby non-active monitors using Supercluster's greedy screen-space algorithm to keep dense areas readable.",
    formula:
      "Any 2+ non-active monitors within clusterRadius screen pixels (default 42px) merge into one circle at their mean position; clusters expand above clusterMaxZoom (default ≤z9).",
    caveat:
      "Active discharges (red with halo) are rendered in a separate unclustered layer and are never merged. Use the Cluster controls to toggle clustering Off or tune radius/zoom.",
  },
  flag_dry_day: {
    title: "Dry-Day Spill Flag",
    summary:
      "Filters to monitors whose latest reconstructed event began in dry weather, suggesting groundwater infiltration, blockages, or operational faults rather than storm runoff.",
    formula:
      "24h antecedent rain < 0.25 mm AND 48h rain < 0.5 mm AND 5-day Antecedent Precipitation Index (API-5) < 10.0 mm.",
    caveat:
      "Applies to the latest reconstructed event only. Monitors without matched rainfall telemetry are excluded.",
    methodAnchor: "method-dry-day",
  },
  flag_coastal: {
    title: "Bathing / Shellfish Receptor",
    summary:
      "Filters to monitors directly linked to a designated UK Bathing or Shellfish Water (~9% of UK outfalls), and optionally extends upstream along feeding rivers using travel-time (hours) or river-distance (km) ranges.",
    formula:
      "Direct: bathing_water_name IS NOT NULL OR shellfish_water_name IS NOT NULL. Upstream: river mouth within Mouth ≤ km AND upstream reach within selected hours/km.",
    caveat:
      "Full-basin mode includes ~43% of UK outfalls (including major inland catchments like the Trent and Severn). Use the 12h/24h travel-time or distance sliders to isolate acute faecal-bacteria risk.",
    methodAnchor: "method-transport",
  },
  coastal_upstream_range: {
    title: "Upstream River Scope (Hours vs. km)",
    summary:
      "Choose how far upstream along rivers feeding Bathing/Shellfish Waters to include CSOs: Direct only, Hydraulic Travel Time (hours to sea), River Distance (km to sea), or Full Basin.",
    formula:
      "Travel time = Σ (reach_length / v), where v = clip(0.35 · Q^0.34, 0.15, 1.60) m/s (Leopold–Maddock). E. coli T90 = 24h (~10% survival at 24h).",
    caveat:
      "Also filters the Rivers map layer so only the feeding reaches within your chosen range are shown.",
    methodAnchor: "method-transport",
  },
  upstream_overflows: {
    title: "Upstream overflows",
    summary:
      "Other monitored overflows whose water flows past this point on its way down the river, with the latest status of each.",
    formula:
      "Monitor page: overflows whose path down the river network passes this one. River page: overflows on rivers that flow into it. Bathing or shellfish water page: overflows upstream of one recorded against the water, and all those on rivers that reach the sea within 5 km of one, in a straight line. Distance is measured along the river. Links from river_paths.json (Derived); status from the latest poll (Observed).",
    caveat:
      "Counts only overflows that can be placed on the river network, so the true number can be higher. A discharge upstream may not have reached this point, and this does not show what state the water is in.",
    methodAnchor: "method-transport",
  },
  leads_to_water: {
    title: "Bathing or shellfish water reached",
    summary:
      "The designated bathing or shellfish water that this river leads to first.",
    formula:
      "1. The water named on the annual return of the first overflow downstream that has one. 2. Otherwise the water nearest to the river mouth within 10 km: a straight line from the mouth to the nearest overflow recorded against it. 3. Otherwise nothing is shown. Fields dbw and dmk, where dmk = 0 means rule 1 (Derived).",
    caveat:
      "A bathing water is missed when no overflow on that stretch is recorded against it. This shows where the river leads. It does not show that a discharge arrives there, or in what state.",
    methodAnchor: "method-transport",
  },
  coastal_mouth_range: {
    title: "Mouth-to-Beach Proximity (0–10 km)",
    summary:
      "Controls which rivers count as leading to a designated bathing or shellfish water. At 0 km, only rivers that pass an overflow recorded against one. At 0.5 to 10 km, also rivers whose mouth is that close to one.",
    formula:
      "dmk = 0: the river passes an overflow recorded against a designated water. dmk > 0: straight-line km from the river mouth to the nearest overflow recorded against one.",
    methodAnchor: "method-transport",
  },
  flag_high_spiller: {
    title: "High-Spilling Outfall (≥40 / yr)",
    summary:
      "Monitors that recorded 40 or more counted spills in the latest annual regulatory return (EA, NRW, or SEPA).",
    formula: "ea_latest_spills (12/24h block method) ≥ 40.",
    caveat: "Scottish Water reports raw event counts rather than EA 12/24h blocks in some returns.",
    methodAnchor: "method-12-24h",
  },
  weather_attribution: {
    title: "Rainfall Attribution Class",
    summary:
      "Classifies each spill onset against antecedent 24h, 48h, and 5-day decayed rainfall (API-5, 0.85 daily decay).",
    formula:
      "Storm: 24h ≥ 2.0 mm · Dry-Day: 24h < 0.25 mm & 48h < 0.5 mm & API-5 < 10 · Infiltration Tail: dry 48h but API-5 ≥ 10 · Low Rain: 0.25–2.0 mm.",
    caveat: "Unmatched events lack nearby rainfall telemetry in the lookback window.",
    methodAnchor: "method-dry-day",
  },
  weather_unknown: {
    title: "Unmatched Weather Denominator",
    summary:
      "Live events where local 15-minute rainfall telemetry could not be matched at spill onset.",
    formula: "Count of reconstructed live events with weather_class = 'unknown'.",
    caveat:
      "Always interpret dry-day and storm counts against the matched subset, not the entire UK fleet.",
    methodAnchor: "method-dry-day",
  },
  ea_crosswalk: {
    title: "UK Annual Return Cross-Walk",
    summary:
      "Matches live water-company monitors to official annual returns from EA (England), NRW (Wales), and SEPA (Scotland).",
    formula: "Two-pass match on unique ID, permit ID, and normalized site name + coordinates.",
    methodAnchor: "method-coverage",
  },
  m2_tidal_cycle: {
    title: "M2 Tidal Cycle Persistence",
    summary:
      "Checks whether a coastal discharge lasted longer than one principal lunar semi-diurnal tidal cycle (~12.42 hours).",
    formula: "duration_hours / 12.42. Values ≥ 1.0 span both ebb and flood phases.",
    caveat: "Events ≥ 1.0 cycle contradict claims that a spill only occurred on an outgoing tide.",
    methodAnchor: "method-tidal",
  },
  storm_blackout: {
    title: "Storm Blackouts (-1 in Rain)",
    summary:
      "Detects monitors that went offline (status_code = -1) during significant rainfall (≥5 mm in 24h).",
    formula: "Offline interval overlapping 24h antecedent rainfall ≥ 5.0 mm.",
    methodAnchor: "method-bitemporal",
  },
  ml_roc_auc: {
    title: "Held-Out ROC-AUC",
    summary:
      "Measures how well the temporal gradient-boosted model separates spilling vs. non-spilling hours on unseen future days.",
    formula: "Area under the ROC curve on the held-out temporal validation split (0.50 = random, 1.00 = perfect).",
    methodAnchor: "method-ml",
  },
  ml_brier: {
    title: "Brier Score",
    summary:
      "Measures probability calibration accuracy—how close predicted spill probabilities P(spill) are to observed outcomes.",
    formula: "Mean squared difference between P(spill) and binary spill state (0.00 = perfect).",
    methodAnchor: "method-ml",
  },
  ml_false_positive: {
    title: "Suspected False-Positive Hours",
    summary:
      "Hours where a sensor reported discharging in dry weather despite very low model spill probability.",
    formula: "Reported status = 1 AND rain_24h < 0.25 mm AND model P(spill) < 0.15.",
    caveat: "Can indicate a stuck sensor or an unpermitted dry-weather discharge; requires field inspection.",
    methodAnchor: "method-ml",
  },
  ml_false_negative: {
    title: "Suspected False-Negative Hours",
    summary:
      "Hours where a sensor reported silent or offline while neighbouring sites spilled heavily or rainfall was high.",
    formula:
      "(Reported status = 0 AND ≥50% neighbours spilling AND P(spill) > 0.80) OR (offline in ≥5 mm/24h rain).",
    methodAnchor: "method-ml",
  },
  spills_12_24h: {
    title: "12/24h Regulatory Spill Counting",
    summary:
      "Standard Environment Agency / NRW counting block rule that compresses raw discharge intervals into counted spill events.",
    formula:
      "First block covers up to 12 hours from onset (= 1 spill); each subsequent 24-hour block with discharge adds +1 spill.",
    caveat: "Scottish Water / SEPA returns may report ungrouped event counts rather than 12/24h blocks.",
    methodAnchor: "method-12-24h",
  },
  edm_uptime: {
    title: "Mean EDM Uptime %",
    summary: "Average percentage of the calendar year that Event Duration Monitors were operational.",
    formula: "Mean of asset-level edm_operation_pct across reporting assets in the selected scope.",
    methodAnchor: "method-coverage",
  },
  coverage_shift_2023: {
    title: "Why Totals Jump in 2023 & 2025",
    summary:
      "Multi-year UK totals reflect both weather and major regulatory reporting expansions—especially Wales in 2023 and Scotland in 2025.",
    formula:
      "Dŵr Cymru Welsh Water grew from 124 → 2,177 assets in 2023; Scottish Water grew from 273 → 1,287 assets in 2025.",
    caveat: "Use the 'Per Monitor' toggle to compare spill intensity fairly across years.",
    methodAnchor: "method-coverage",
  },
  cso_meta_inflation: {
    title: "historicSpillsList Inflation (+46.8%)",
    summary:
      "Legacy Southern Water Beachbuoy JSON duplicated multi-receptor events in its summary list, inflating reported minutes.",
    formula: "(Original CSO-all-meta minutes − True Genuine outfall minutes) / True Genuine minutes × 100.",
    methodAnchor: "method-bitemporal",
  },
  false_alarm_outfalls: {
    title: "100% False-Alarm Outfalls",
    summary:
      "Outfalls in the 2020–2023 Beachbuoy archive where every single reported event was later reclassified as 'Not Genuine'.",
    formula: "genuine_events = 0 AND not_genuine_events > 0.",
    methodAnchor: "method-bitemporal",
  },
  ongoing_truncated: {
    title: "Ongoing Truncated Events",
    summary:
      "Events whose start/end timestamps were clipped because the discharge was still marked ongoing at archive capture.",
    formula: "Count of events flagged ongoing_truncated in the deduplicated archive.",
  },
  year_end_clipped: {
    title: "Year-End Clipped Events",
    summary: "Events split or truncated across a 31 Dec / 1 Jan regulatory reporting boundary.",
    formula: "Count of events flagged year_end_truncated in the deduplicated archive.",
  },
  non_impacting_claim: {
    title: "'Non-Impacting' Tidal Claims",
    summary:
      "Southern Water classified 3,933 genuine coastal events as 'Not Impacting' designated bathing/shellfish waters, yet 121 lasted ≥1 full tidal cycle.",
    formula: "company_claimed_impacting = false AND duration ≥ 12.42h (1 M2 cycle) or ≥ 24.84h (2 cycles).",
    methodAnchor: "method-tidal",
  },
  solent_bwq: {
    title: "Solent Bathing Water Quality Linkage",
    summary:
      "Compares EA Bathing Water E. coli and enterococci samples taken ≤48h after a genuine spill against baseline samples (>48h).",
    formula: "Median cfu/100 ml for post-spill (≤48h) vs. baseline samples across 2021–2023.",
    caveat:
      "If n = 0, no cached EA Bathing Water samples were available for this static build (API rate-limit / offline build).",
    methodAnchor: "method-tidal",
  },
  morning_peak: {
    title: "Morning Behavioral Peak (~09:00 UK)",
    summary:
      "Normalized to % of daily onsets, both dry-day and storm spills peak sharply around 08:00–10:00 UK local time.",
    formula: "Hourly onset_count / total daily onsets × 100%, binned in Europe/London (BST/GMT-safe).",
    caveat:
      "Normalizing by % puts Dry-Day (n=379) and Storm (n=14,599) on the same scale so the 20× volume difference does not hide the shape.",
    methodAnchor: "method-dry-day",
  },
  hydro_receptors: {
    title: "Hydrological Receptor Taxonomy",
    summary:
      "Not all inland CSOs spill into rivers: ~85–90% discharge to rivers/streams or drainage channels, while others go to groundwater/soakaways, impounded canals, lakes/reservoirs, estuaries, or directly to sea.",
    formula:
      "Classified from WFD Waterbody IDs (GB1=River, GB2=Drain, GB3=Lake, GB4=Groundwater, GB5=Estuary, GB6=Coastal, GB7=Canal) + receiving-water rules.",
    caveat:
      "Groundwater soakaways, canals, and lakes are excluded from 1D gravity river routing.",
    methodAnchor: "method-transport",
  },
  river_mouth: {
    title: "Path to the sea and river mouth",
    summary:
      "The route a discharge is estimated to take from a monitor or river reach to the sea. The line is dashed below the tidal limit, where the tide carries water both up and down the river.",
    formula:
      "Tidal limit = where the reach type changes from inlandRiver to tidalRiver (OS Open Rivers, normal tidal limit). River mouth = the first point on the way upstream from the end of the supplied river line that is behind a spit, between banks or in a harbour, meaning that a circle of 1 km radius does not fit in the water there. If the water widens again behind it, the mouth is the narrowest point of that entrance, and the plume starts just outside. Lines that run more than 4 km through open water end at the official estuary boundary instead (WFD transitional water body).",
    caveat:
      "The mouth is found from a 100 m shoreline map, so it can be a few hundred metres out. The model still moves water one way through tidal reaches, so it gets water to the sea too soon in long estuaries.",
    methodAnchor: "method-transport",
  },
  river_transport_model: {
    title: "1D River Advection-Dispersion-Decay",
    summary:
      "Routes active spills down the OS Open Rivers DAG and sums overlapping upstream CSOs by linear superposition. River speed follows hourly EA river-flow gauges (m³/s), so water spilled at high flow reaches the sea sooner than water spilled at low flow.",
    formula:
      "C(r,t) = Σ s_i · min(1, Q_src/Q_r) · exp(−k·T) · P(t − T − lag, σ_t), with v = clip(0.35·Q^0.34, 0.15, 1.60) m/s. Q_r(t) = Q_est,r × the basin median of hourly gauge ÷ estimate ratios, clipped to 0.2–8. Each part of a spill is timed through each reach using the flow when it enters that reach.",
    caveat:
      "EDMs record binary on/off duration—not flow volume (m³/s) or concentration. Outputs are relative CSO-hour indices, not calibrated mg/L or CFU/100ml. Basins with no EA flow gauge use a constant flow estimated from upstream river length.",
    methodAnchor: "method-transport",
  },
  tracer_modes: {
    title: "Tracer Modes (Decay vs. Persistent)",
    summary:
      "Switch between faecal bacteria die-off (E. coli T90=24h in rivers, 8h day/30h night at sea), conservative persistent chemicals (k=0, dilution only), active upstream spill count, and 2025 annual cumulative hours.",
    formula:
      "E. coli: k = ln(10)/24 h⁻¹ · Persistent: k = 0 · Upstream Spills: count of overlapping waves with P ≥ 0.05.",
    methodAnchor: "method-transport",
  },
  coastal_plume_model: {
    title: "Coastal plume model",
    summary:
      "Estimates where discharges from coastal outfalls and river mouths spread at sea over the last 72 hours. The shaded field is drawn only on water cells of a 100 m shoreline mask, so it cannot cover land.",
    formula:
      "Particles (8 per source-hour, mass = hourly CSO-hour load / 8) move with surface currents (tier `forcing_tier`: Met Office AMM15 1.5 km when available, else Open-Meteo point currents, else a synthetic M2 + S2 tide used only for hours with no current) plus wind drift (1.5% on AMM15, 3% otherwise), and a random walk with K_h = 12 m²/s. Within 500 m of land the cross-shore K_h ramps down to 10% with the Visser (1997) drift correction. A step that would cross land is reflected about the shore normal, or held. Mass is deposited on water cells of a 100 m OSGB mask from OpenStreetMap land polygons and smoothed by no-flux diffusion (about 200 m for particles under 6 h old, 600 m after). Value = relative CSO-hour index per 100 m cell. E. coli tracer decays with T90 = 8 h by day, 30 h by night.",
    caveat:
      "Screening estimate, not yet checked against bathing-water samples. Coarse forcing tiers miss harbour and channel circulation, and the upper tidal reaches of some estuaries (for example the Thames above Southend) sit outside the coastal mask and are covered by the river model instead.",
    methodAnchor: "method-transport",
  },
  map_mode: {
    title: "Monitors or spread estimate",
    summary:
      "The map shows one kind of evidence at a time. Monitors (observed) shows what each storm overflow monitor last reported. Spread estimate (model) adds the 72-hour river and coastal model, with its timeline.",
    formula:
      "Observed: latest company feed status per monitor. Model: river load and coastal plume field from the transport model, driven by reported discharge durations (Model estimate).",
    caveat:
      "The spread estimate is a screening model built from discharge durations, not water samples. It does not show where water is safe or unsafe.",
    methodAnchor: "method-transport",
  },
  puff_contours: {
    title: "Model particles",
    summary:
      "Shows a sample of the individual particles behind the coastal plume field, coloured by origin, so you can see how the model moves them. Particles never sit on land.",
    formula:
      "Up to 1,500 particles per hour, sampled at random (`plume_particles.bin`, loaded when the layer is switched on). Sky blue = from an inland river mouth; indigo = from a direct coastal or estuarine outfall.",
    caveat: "A sample, not every particle; dot density is not concentration.",
    methodAnchor: "method-transport",
  },
  cumulative_dose: {
    title: "Cumulative 72h Dose Toggle",
    summary:
      "Switches the river and plume view between the instantaneous passing pollution wave at the selected hour and the cumulative integrated load up to that hour.",
    formula: "Cumulative(r, t) = Σ_{τ=0..t} C(r, τ) Δτ (unit-hours of CSO load).",
    methodAnchor: "method-transport",
  },
  top_basins: {
    title: "Top River Basins & Coastal Receptors",
    summary:
      "Ranks UK sea-outlet river basins by 72-hour active river-borne CSO load and 2025 cumulative upstream annual hours. Click any row to fly the map to that river mouth.",
    formula:
      "Max CSOs = peak concurrent overlapping upstream CSOs · 72h Dose = integrated persistent load · 2025 Hrs = sum of upstream annual hours.",
    methodAnchor: "method-transport",
  },
  map_dock_controls: {
    title: "Key and layers",
    summary:
      "Shows what each colour and shape on the map means. Use the same rows to change what colour shows and to turn layers on or off.",
    formula:
      "Monitors use the latest poll, at the time shown in the header. Spread estimate layers and rain use the hour on the timeline (`transport_timeline.json`, `rain_radar.bin`), which is rounded to the hour and can trail the latest poll.",
    caveat:
      "Each layer has its own data time. Spread estimate layers appear only when the map shows the spread estimate.",
  },
  timestamp_revisions: {
    title: "Revised times",
    summary:
      "The company feed reported a start or stop time for a discharge, then changed it or stopped reporting that discharge. The feed shows that a time changed, not why.",
    formula:
      "Consecutive polls of one monitor compared on latest_event_start_utc and latest_event_end_utc, tolerance 60 s. Changed: same start with a different end, same end with a different start, an earlier start that overlaps, or two finished versions that overlap. Withdrawn: the feed goes back to an older discharge. Not counted: a first value, a blanked value, or a later start (the next discharge). Rate = revised discharges / discharges that began in the same polls × 1,000.",
    caveat:
      "Late telemetry and routine checking can both change a time. Undercounts changes made and undone between polls, and changes to a discharge after a newer one replaced it in the feed. Companies publish times at different stages of checking, so rates are not a measure of conduct.",
    methodAnchor: "method-bitemporal",
  },
  map_color_mode: {
    title: "What colour shows",
    summary:
      "Colours the monitors by live status, by discharge times the feed later revised, by the reason a monitor worked under 90% of the year, by monitor age, or by sensor type.",
    formula:
      "Live status = polled status_code · Fault reasons = EA/NRW primary reason for operation below 90% · Monitor age = data_start_calendar_year / initial_edm_commission_date · Sensor type = EIR CSV import · Revised times = effect of the latest change in timestamp_revisions.json.",
    caveat:
      "Sensor hardware types (ultrasonic, radar, float/ballcock, optical) are not published in open UK feeds and remain 'Undisclosed' until WaSC EIR responses are imported.",
    methodAnchor: "method-sensors",
  },
  edm_fault_reason: {
    title: "EDM <90% Operational Fault Reason",
    summary:
      "When an Event Duration Monitor operates for <90% of the reporting year, EA (England) and NRW (Wales) require the water company to select a primary reason (e.g. Sensor failure, Comms failure, or Non-telemetry local data logger).",
    formula:
      "ea_latest_edm_reason from latest annual return; ea_fault_years = distinct years with hardware/sensor/comms/telemetry/power/install/non-telemetry faults.",
    caveat:
      "Scottish Water / SEPA returns do not include the EA/NRW <90% fault-reason taxonomy.",
    methodAnchor: "method-sensors",
  },
  edm_vintage: {
    title: "EDM Commission Vintage Cohort",
    summary:
      "Groups monitors by when EDM data reporting began (pre-2016 early legacy, 2016–2019 AMP6, 2020–2021 & 2022–2023 AMP7 rollouts, 2024+).",
    formula:
      "Derived from EA data_start_calendar_year / initial_edm_commission_date and Wales edmCommissionYear.",
    caveat:
      "Range labels like 'Pre-2010' and 'Pre-2016' are preserved as cohorts without fabricating an exact year.",
    methodAnchor: "method-sensors",
  },
  sensor_hardware_eir: {
    title: "CSO Sensor & Logger Hardware (EIR)",
    summary:
      "Physical sensing mechanism (ultrasonic, radar, mechanical float/ballcock, tilt switch, optical probe, pressure transducer, pump-run) is not included in open UK water-company feeds or EA returns.",
    formula:
      "Populated via `uv run csodata import-sensors <csv>` from Environmental Information Regulations (EIR 2004) disclosures keyed by unique_id or permit_ref.",
    caveat:
      "Shows 'Undisclosed (EIR required)' until a WaSC hardware inventory CSV is imported.",
    methodAnchor: "method-sensors",
  },
  uk_annual_rainfall: {
    title: "UK annual rainfall",
    summary:
      "How wet each year was across the whole UK, compared with the average for 1991 to 2020. Storm overflows respond to rain, so read any change in discharge hours beside it.",
    formula:
      "pct_of_lta_1991_2020 = (rainfall_mm / lta_mm) * 100, where lta_mm is the mean annual UK rainfall for 1991 to 2020. \"9% below average\" means 91% of it. Source: Met Office HadUK-Grid UK.txt (Reported, OGL v3.0), published here as uk_rainfall_by_year in ea_trends.json.",
    caveat:
      "One figure for the whole UK. Rain at a particular place can differ a lot from it, and it does not show how heavy individual storms were.",
    methodAnchor: "method-rainfall-context",
  },
  protected_waters_layer: {
    title: "Designated bathing & shellfish waters",
    summary:
      "Locations of designated bathing waters (EA API + Welsh proximity retrofit) and shellfish waters (case-insensitively deduplicated across annual returns), paired with linked outfall counts and 2025 spill totals.",
    formula:
      "Bathing water points from EA Bathing Water Quality API; unlabelled coastal/Welsh assets matched within 2.0 km; shellfish waters grouped by normalized name.",
    caveat:
      "Annual bathing water classifications (Excellent, Good, Sufficient, Poor) are multi-year regulatory grades and never indicate current bacterial levels or whether water is safe to enter.",
    methodAnchor: "method-protected-waters",
  },
  place_search_radius: {
    title: "Monitors within 3 km",
    summary:
      "Straight-line count of storm overflow monitors within 3.0 km of the searched postcode, place, or device location, broken down by current observed status.",
    formula:
      "Haversine distance <= 3.0 km from search coordinates to outfall coordinates in uk_outfalls.geojson (Observed).",
    caveat:
      "Straight-line radius does not follow river catchments or coastal currents; use the river-linkage and plume layers to inspect downstream connectivity.",
    methodAnchor: "method-transport",
  },
  potential_pollution_hours: {
    title: "Potential pollution hours (offline while discharging)",
    summary:
      "Offline monitor hours that began immediately after an active discharge observation without an intervening stop signal, indicating a spill that may have continued unobserved.",
    formula:
      "Sum of capped intervals (<= 24 h per poll gap) in status_code = -1 following status_code = 1 with no intervening status_code = 0 (Derived).",
    caveat:
      "Measures unobserved duration after an active discharge rather than confirmed discharge; a monitor may have stopped before going offline.",
    methodAnchor: "method-potential-pollution",
  },
  outfall_history_ledger: {
    title: "Outfall spill & offline history",
    summary:
      "Per-monitor historical annual returns (Reported) combined with reconstructed live/backfilled spill events, offline intervals, and daily rainfall pairings (Derived).",
    formula:
      "Annual returns from ea_annual_returns (2021–2025); recent events from spill_events; daily rainfall from nearest EA gauge or 1-degree Open-Meteo grid cell.",
    caveat:
      "Outside Thames Water, most companies do not publish live historical APIs, so reconstructed live history covers only the period observed by this ledger.",
    methodAnchor: "method-bitemporal",
  },
  timeline_rainfall: {
    title: "Rain on the timeline",
    summary:
      "How much rain fell in the hour ending at the timeline time, from Met Office weather radar. Compare it with the monitors discharging in that hour.",
    formula:
      "Mean rain rate of the four radar scans in the hour (at least three), averaged from 1 km pixels to a grid of about 5 km. Rain of 0.1 mm or less is not drawn. The picture is smoothed between cells and fades between hours; the values in `rain_radar.bin` are neither smoothed nor faded.",
    caveat:
      "Radar estimates rain from echoes and can differ from a gauge on the ground. Scans are 15 minutes apart, so a short shower can be missed, and a 5 km average hides local peaks. Areas beyond radar cover, including part of Shetland, are blank, which does not mean dry. Weather classes for each discharge use a different, coarser rainfall source.",
    methodAnchor: "method-rainfall-context",
  },
  notable_forensic_events: {
    title: "Notable forensic events",
    summary:
      "Deterministic shortlist of top dry-day spills, offline-while-discharging interrupts, multi-tidal coastal discharges, and the peak 72-hour river-load window.",
    formula:
      "Selected from spill_events (weather_class = 'dry_day', tidal_cycles_spanned >= 2), audit offline interrupts, and peak reach_frames count (Derived).",
    caveat:
      "Highlights extreme recorded cases for verification rather than a statistically representative sample.",
    methodAnchor: "method-dry-day",
  },
  duration_ecdf: {
    title: "Asset spill duration distribution (ECDF)",
    summary:
      "Shows the percentage of a company's monitors at or below a given annual spill duration, revealing how heavily total hours are concentrated in the top 10% of outfalls.",
    formula:
      "22-point empirical cumulative distribution over ea_annual_returns.total_duration_hrs for each company's latest available annual return year (Reported).",
    caveat:
      "Companies with different reporting years or incomplete monitor coverage (e.g. Scottish Water) are labelled with their exact return year and asset count.",
    methodAnchor: "method-coverage",
  },
  daily_monitor_activity: {
    title: "Daily active & offline monitors",
    summary:
      "Daily distinct count of monitors observed discharging versus offline across the UK polling ledger.",
    formula:
      "COUNT(DISTINCT asset_uid) per UTC day where status_code = 1 (discharging) or status_code = -1 (offline) from monitor_observations (Observed).",
    caveat:
      "Requires at least 2 days of polling snapshots in the local DuckDB ledger to plot a multi-day trend.",
    methodAnchor: "method-bitemporal",
  },
  consent_coord_discrepancy: {
    title: "Permit register coordinate difference",
    summary:
      "Great-circle distance between the coordinates reported in a water company's live feed and the outlet grid reference in the EA/NRW Consented Discharges public register.",
    formula:
      "Haversine distance in metres between assets.(lat, lon) and consented_discharges.(lat, lon) matched on normalized permit_ref (Derived).",
    caveat:
      "Differences over 500 m may reflect a treatment-works centroid vs outfall pipe location, or an erroneous coordinate in either register.",
    methodAnchor: "method-consents",
  },
  aonb_protected_landscape: {
    title: "AONB / National Landscape proximity",
    summary:
      "Indicates storm overflows located inside a designated Area of Outstanding Natural Beauty (National Landscape) or within 200 m of its boundary.",
    formula:
      "Point-in-polygon or boundary segment distance <= 200 m against Natural England / NRW OGL v3 AONB polygons (Derived).",
    caveat:
      "An outfall within 200 m of two adjacent AONBs is counted in both; upstream discharges outside the 200 m buffer that flow into a landscape are not included in this count.",
    methodAnchor: "method-boundaries",
  },
  entity_reporting_gaps: {
    title: "Low & zero reporting monitors",
    summary:
      "Count of monitors in an area whose latest annual return reported <50% EDM operational uptime or 0% uptime, indicating under-monitored discharge time.",
    formula:
      "COUNT(*) where ea_latest_edm_pct = 0 (zero reporting) or 0 < ea_latest_edm_pct < 50 (low reporting) from ea_annual_returns (Reported).",
    caveat:
      "Total spill hours for areas with low-reporting monitors represent a lower bound on actual discharges.",
    methodAnchor: "method-coverage",
  },
  dwf_consent: {
    title: "Dry weather flow (DWF) permit",
    summary:
      "The baseline daily treated effluent volume specified in a wastewater treatment works environmental permit.",
    formula:
      "Matched from the Environment Agency Consented Discharges with Conditions register (Effluents.DWF m3/d) by normalized permit reference (Reported).",
    caveat:
      "Compliance is assessed by EA via Q90 (10th percentile daily flow); total discharge volume can include imported tanker waste.",
    methodAnchor: "method-wwtw-forensics",
  },
  fft_early_spill: {
    title: "Early spill below FFT (PFR)",
    summary:
      "Active storm overflow discharge recorded while Flow Forward to Treatment (FFT) is below the permitted Pass-Forward Flow rate.",
    formula:
      "15-min MCERTS FFT < fft_consent_ls * (1 - 0.08) during an active spill event, excluding 30 min start/end tank-drawdown lags (Derived).",
    caveat:
      "Requires 15-minute MCERTS FFT telemetry (typically obtained via EIR); accounts for the statutory +/-8% MCERTS flow uncertainty.",
    methodAnchor: "method-wwtw-forensics",
  },
  emma_wastewater_fraction: {
    title: "Wastewater fraction & EMMA spill volume",
    summary:
      "Estimated share of untreated wastewater in a storm spill and implied total spill volume using two-component End-Member Mixing Analysis.",
    formula:
      "f_ww = (C_m - C_r) / (C_d - C_r); Q_T = Q_d * (C_d - C_r) / (C_m - C_r); Q_spill = Q_T - Q_FE with 3,000-draw Monte Carlo uncertainty (Model estimate).",
    caveat:
      "Total Nitrogen is non-conservative (first-flush scour) and grab samples carry +/-25% diurnal uncertainty; conservative tracers (chloride, conductivity) are required for valid volume recovery.",
    methodAnchor: "method-wwtw-forensics",
  },
  wwtw_treatment_efficacy: {
    title: "Wet-weather treatment efficacy",
    summary:
      "Percentage reduction in pollutant concentration from crude influent to final treated effluent, which can degrade under high hydraulic loads.",
    formula:
      "eta = (1 - C_final / C_crude) * 100% from paired Operator Self-Monitoring (OSM) samples (Derived).",
    caveat:
      "Budds Farm WwTW has no UV disinfection, so biological nitrogen removal drop during storms is paired with incomplete bacterial reduction.",
    methodAnchor: "method-wwtw-forensics",
  },
  unionized_ammonia_eqs: {
    title: "Un-ionized ammonia vs marine EQS",
    summary:
      "Toxic un-ionized ammonia (NH3-N) fraction computed from total ammonia nitrogen using estuarine pH, temperature, and salinity.",
    formula:
      "Emerson et al. (1975) pKa0 = 0.09018 + 2729.92 / T_K + 0.1552 * I(S); compared against the UK WFD marine EQS of 0.021 mg/L NH3-N (Derived).",
    caveat:
      "Applies before near-field marine dilution; stations lacking continuous pH or temperature use Solent reference conditions (pH 8.1, 10 degC, 33 PSU).",
    methodAnchor: "method-wwtw-forensics",
  },
  national_ammonium_sondes: {
    title: "National EA ammonium sondes",
    summary:
      "Peak ammonium readings from continuous Environment Agency Hydrology API sondes across England, screened against a reference un-ionized ammonia threshold.",
    formula:
      "Observed peak ammonium (mg/L) from the latest 50 readings per station, converted via Emerson et al. (1975) at freshwater reference conditions (10 °C, pH 7.8, 0 PSU) and divided by the 0.021 mg/L NH3-N reference threshold (Derived).",
    caveat:
      "Reference pH and temperature are applied uniformly because co-located continuous pH/temperature measures are not fetched in the national sample; actual un-ionized NH3-N varies with local conditions and probe calibration. Not a water-safety assessment.",
    methodAnchor: "method-wwtw-forensics",
  },
  ro_concentrate_factor: {
    title: "Reverse osmosis concentrate factor",
    summary:
      "Projected enrichment of rejected salts, nitrogen, and persistent chemicals in the brine stream returned to sea from effluent water recycling.",
    formula:
      "C_ROC / C_FE = (1 - (1 - r_rej) * R) / (1 - R), where R = 0.75 permeate recovery and r_rej = 0.95-1.00 rejection (Model estimate).",
    caveat:
      "Screening mass-balance factor before marine outfall mixing-zone dispersion.",
    methodAnchor: "method-wwtw-forensics",
  },
} as const satisfies Record<string, GlossaryEntry>;

export type GlossaryKey = keyof typeof GLOSSARY;
