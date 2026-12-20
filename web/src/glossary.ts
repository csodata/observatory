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
    summary: "Monitor is not currently discharging, but ended a spill within the past 48 hours.",
    formula: "status_code = 0 AND latest_event_end_utc ≥ (export_time − 48 hours).",
    methodAnchor: "method-bitemporal",
  },
  status_not_discharging: {
    title: "Not Discharging",
    summary: "Monitor is online and has not reported a discharge in the last 48 hours.",
    formula: "status_code = 0 AND (no recent event or ended >48 hours before export).",
  },
  status_offline: {
    title: "Offline / No Data",
    summary: "Monitor telemetry is offline, faulted, or reporting an invalid/missing status.",
    formula: "status_code = -1 in the latest water-company feed.",
    caveat: "High offline rates during heavy rain can mask spills (see Storm Blackouts).",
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
  coastal_mouth_range: {
    title: "Mouth-to-Beach Proximity (0–10 km)",
    summary:
      "Controls which river mouths count as feeding a designated Bathing or Shellfish Water. Set to 0 km for basins that directly contain a designated outfall, or 0.5–10 km to include nearby river mouths within tidal excursion.",
    formula:
      "0 km = basin contains ≥1 designated outfall; >0 km = nearest designated Bathing/Shellfish Water centroid within d_mouth km of the OS Open Rivers sea outlet.",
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
  river_transport_model: {
    title: "1D River Advection-Dispersion-Decay",
    summary:
      "Routes active spills down the OS Open Rivers DAG using EA river-flow gauges (m³/s) and Leopold–Maddock velocity, summing overlapping upstream CSOs by linear superposition.",
    formula:
      "C(r,t) = Σ s_i · min(1, Q_src/Q_r) · exp(−k·T) · P_erf(t − T − lag, σ_t), with v = clip(0.35·Q^0.34, 0.15, 1.60) m/s.",
    caveat:
      "EDMs record binary on/off duration—not flow volume (m³/s) or concentration. Outputs are relative CSO-hour indices, not calibrated mg/L or CFU/100ml.",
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
    title: "Unified 2D Coastal & River-Mouth Plumes",
    summary:
      "Treats both direct coastal/estuarine CSOs and inland river-mouth fluxes identically in a 2D Lagrangian Gaussian-puff model driven by M2+S2 tides, Open-Meteo marine currents, 3% wind drift, and Okubo diffusion.",
    formula:
      "σ(τ) = √(σ₀² + 2·K_h·τ) with K_h = 12 m²/s and 2 km GB land-mask coastal sliding.",
    caveat:
      "Screening-level 2D dispersion model—not a 3D bathymetric solver (e.g. TELEMAC-3D) for complex double-high-water basins like the Solent.",
    methodAnchor: "method-transport",
  },
  puff_contours: {
    title: "Coastal Puff Contours",
    summary:
      "Overlays individual Lagrangian dispersion puff rings on top of the smooth plume heatmap to distinguish river-borne plumes from direct coastal discharges.",
    formula:
      "Cyan rings = plumes originating from inland river mouths · Amber rings = plumes from direct coastal/estuarine CSOs.",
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
    title: "Connected Key & Timeline Dock",
    summary:
      "The map Key and 72-hour Transport Timeline are docked together and can be collapsed independently using the (− / +) header buttons.",
    formula: "Minimized states are saved locally in your browser (localStorage).",
  },
} as const satisfies Record<string, GlossaryEntry>;

export type GlossaryKey = keyof typeof GLOSSARY;
