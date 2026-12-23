export type DisplayState = "discharging" | "recent_48h" | "not_discharging" | "offline";
export type ThemePreference = "system" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";
export type TracerMode = "bacteria" | "persistent" | "spill_count" | "annual_2025";
export type CoastalScopeMode = "direct" | "upstream_hours" | "upstream_km" | "full_basin";
export type MapColorMode = "status" | "fault_reason" | "vintage" | "sensor_type" | "revised";

export interface CoastalScopeConfig {
  enabled: boolean;
  mode: CoastalScopeMode;
  maxHours: number;
  maxKm: number;
  mouthMaxKm: number;
}

export interface OutfallProps {
  u: string; // asset_uid
  c: string; // company
  id: string; // source_asset_id
  n: string; // site_name
  p?: string | null; // ea_permit_id
  w: string; // receiving_water
  s: DisplayState;
  sc: number;
  ls?: string | null; // latest_event_start_utc
  le?: string | null; // latest_event_end_utc
  ss?: string | null; // status_start_utc
  lo?: string; // When the feed last listed it. Set only if the latest poll left it out.
  los?: DisplayState; // Its status then. Its current status (s) is offline: no data.
  at?: string | null; // asset_type
  co?: string | null; // constituency
  bw?: string | null; // bathing_water_name
  sf?: string | null; // shellfish_water_name
  ey?: number | null; // ea_latest_year
  es?: number | null; // ea_latest_spills (12/24h)
  eh?: number | null; // ea_latest_hours
  eu?: number | null; // ea_latest_edm_pct
  ee?: number | null; // ea_latest_events (Scottish Water: events, not 12/24h counts)
  ed?: number | null; // ea_latest_data_days (Scottish Water: days with data)
  wc?: string | null; // weather_class
  tc?: number | null; // tidal_cycles_spanned
  rc?: string | null; // hydro_receptor_class
  lk?: string | null; // snapped river link_id
  rn?: string | null; // snapped river name
  rk?: number | null; // dist_to_sea_km
  th?: number | null; // travel_to_sea_h
  bs?: string | null; // basin_id
  dbw?: string | null; // downstream_bw_sf_name
  dmk?: number | null; // downstream_bw_sf_km
  fr?: string | null; // ea_latest_edm_reason (canonical)
  frt?: string | null; // ea_latest_edm_reason_raw
  fy?: number | null; // ea_fault_years
  cy?: number | null; // edm_commission_year
  cc?: string | null; // edm_commission_cohort
  cl?: string | null; // edm_commission_label
  st?: string | null; // sensor_type (EIR)
  sm?: string | null; // sensor_telemetry_mode
  smf?: string | null; // sensor_manufacturer
  smd?: string | null; // sensor_model
  off_h?: number | null; // observed offline hours
  pp_h?: number | null; // potential pollution hours (offline while discharging)
  dwf?: number | null; // consented dry weather flow (m3/d)
  fft?: number | null; // flow to full treatment (L/s)
  stk?: number | null; // storm tank capacity (m3)
  uv?: boolean | null; // UV disinfection installed
  tnk?: boolean | null; // tanker receiving centre
  crw?: string | null; // consented receiving water
  cdm?: number | null; // coordinate difference vs permit register (m)
  scn?: string | null; // Welsh Senedd constituency
  ao?: string[] | null; // AONB / National Landscape names (<= 200 m)
  rv?: number; // Revised discharge times on record
  rvk?: string; // Effect of the latest one: shorter, longer, moved, withdrawn
}

export interface OutfallFeature {
  type: "Feature";
  geometry: {
    type: "Point";
    coordinates: [number, number];
  };
  properties: OutfallProps;
}

export interface OutfallGeoJSON {
  type: "FeatureCollection";
  features: OutfallFeature[];
}

export interface CompanySummary {
  company: string;
  total: number;
  discharging: number;
  recent_48h: number;
  not_discharging: number;
  /** Offline, or not in the latest poll. */
  offline: number;
  not_in_latest_poll?: number;
  offline_hours?: number;
  potential_pollution_hours?: number;
  offline_interrupts?: number;
  last_observed_utc: string | null;
}

export interface SummaryStats {
  generated_at_utc: string;
  /** Identifier of this data build, cited with every figure. */
  dataset_version?: string;
  /** Latest poll in the ledger. Older builds omit it; fall back to generated_at_utc. */
  observed_at_utc?: string | null;
  ledger_start_utc?: string | null;
  ledger_poll_count?: number;
  total_monitors: number;
  total_discharging: number;
  total_recent_48h: number;
  total_offline: number;
  total_not_in_latest_poll?: number;
  total_offline_hours?: number;
  total_potential_pollution_hours?: number;
  companies: CompanySummary[];
}

export interface ForensicAuditSummary {
  generated_at_utc: string;
  total_live_assets: number;
  ea_crosswalk_matched: number;
  ea_crosswalk_pct: number;
  coastal_protected_assets: number;
  live_events_analyzed: number;
  weather_breakdown: Record<string, number>;
  coastal_events_analyzed: number;
  coastal_events_spanning_full_tidal_cycle: number;
  storm_blackouts_detected: number;
  reconciled_assets_count: number;
  total_offline_hours?: number;
  total_potential_pollution_hours?: number;
  offline_while_discharging_events?: number;
  by_company_offline?: Record<
    string,
    { offline_hours: number; potential_pollution_hours: number; offline_interrupts: number }
  >;
}

export interface DiurnalBin {
  label: string;
  onset_count: number;
  active_minutes: number;
}

export interface LegacyReaudit {
  unique_events: number;
  receptor_rows: number;
  original_cso_all_meta_minutes: number;
  corrected_total_outfall_minutes: number;
  corrected_genuine_outfall_minutes: number;
  corrected_not_genuine_outfall_minutes: number;
  corrected_under_review_outfall_minutes: number;
  historic_spills_inflation_pct: number;
  hundred_pct_false_alarm_outfalls_count: number;
  hundred_pct_false_alarm_outfalls: Array<{
    outfall_name: string;
    total_events?: number;
    genuine_events?: number;
    not_genuine_events: number;
    not_genuine_minutes: number;
    total_minutes?: number;
  }>;
  top_false_alarm_outfalls?: Array<{
    outfall_name: string;
    total_events: number;
    genuine_events?: number;
    not_genuine_events: number;
    not_genuine_minutes: number;
    total_minutes?: number;
  }>;
  status_summary: Array<{
    status_current: string;
    event_count: number;
    total_minutes: number;
    mean_minutes: number;
    max_minutes: number;
    ongoing_truncated: number;
    year_end_truncated: number;
    non_positive: number;
  }>;
  peak_genuine_under24h_onset_hour_uk: string;
  peak_genuine_under24h_active_hour_uk: string;
  diurnal: Record<string, Record<string, DiurnalBin[]>>;
}

export interface CoastalStudy {
  total_events_analyzed: number;
  genuine_events: number;
  genuine_dry_day_count: number;
  genuine_dry_day_pct: number;
  non_impacting_total: number;
  non_impacting_ge_1_tidal_cycle: number;
  non_impacting_ge_1_tidal_cycle_pct: number;
  non_impacting_ge_2_tidal_cycles: number;
  non_impacting_ge_1_cycle_hours: number;
  non_impacting_ge_2_cycle_hours?: number | null;
  dry_day_genuine_u24_peak_hour_uk: string;
  storm_genuine_u24_peak_hour_uk: string;
  diurnal_dry_day_u24: DiurnalBin[];
  diurnal_storm_u24: DiurnalBin[];
  sectors: Array<{
    sector: string;
    genuine_events: number;
    genuine_hours: number;
    dry_day_events: number;
    storm_events: number;
    ge_1_tidal_cycle: number;
  }>;
  solent_bwq_linkage: {
    total_samples_2021_2023: number;
    /** Why there are none, when there are none. */
    no_samples_reason: string | null;
    waters: number;
    waters_without_a_spill_record: string[];
    post_spill_48h_samples: number;
    baseline_samples: number;
    /** `_is_limit`: the laboratory reported "less than" this value. */
    post_spill_median_ecoli: number | null;
    post_spill_median_ecoli_is_limit: boolean;
    baseline_median_ecoli: number | null;
    baseline_median_ecoli_is_limit: boolean;
    post_spill_median_enterococci: number | null;
    post_spill_median_enterococci_is_limit: boolean;
    baseline_median_enterococci: number | null;
    baseline_median_enterococci_is_limit: boolean;
  };
}

/** 12/24 h counts (England, Wales) and Scottish Water's events are different measures, so each
 *  has its own total and its own number of monitors. Null means none was reported. */
export interface ReportedCountTotals {
  total_spills: number | null;
  spill_assets: number;
  total_events: number | null;
  event_assets: number;
}

export interface AnnualReturnYear extends ReportedCountTotals {
  year: number;
  assets: number;
  total_hours: number;
  mean_edm_pct: number | null;
  mean_data_days: number | null;
}

export interface EATrends {
  by_year: AnnualReturnYear[];
  by_company_year: Array<AnnualReturnYear & { company: string }>;
  top_constituencies_2025: Array<
    ReportedCountTotals & { constituency: string; assets: number; total_hours: number }
  >;
  top_outfalls_2025: Array<{
    unique_id: string;
    permit_ref?: string | null;
    site_name: string;
    company: string;
    constituency: string | null;
    spills: number | null;
    events: number | null;
    hours: number;
    bathing_water: string | null;
    shellfish_water: string | null;
  }>;
  top_constituencies_by_company_2025?: Record<
    string,
    Array<ReportedCountTotals & { constituency: string; assets: number; total_hours: number }>
  >;
  top_outfalls_by_company_2025?: Record<
    string,
    Array<{
      unique_id: string;
      permit_ref?: string | null;
      site_name: string;
      company: string;
      constituency: string | null;
      spills: number | null;
      events: number | null;
      hours: number;
      bathing_water: string | null;
      shellfish_water: string | null;
    }>
  >;
  uk_rainfall_by_year?: UkAnnualRainfallYear[];
  duration_ecdf_latest?: CompanyDurationEcdf[];
}

export interface CompanyDurationEcdf {
  company: string;
  year: number;
  asset_count: number;
  total_hours: number;
  median_hours: number;
  p90_hours: number;
  top_10_pct_share_of_hours: number;
  points: Array<[number, number]>;
}

export interface OutfallHistoryEntry {
  /** [year, spills, hours, edm_pct], then [events, days with data] for Scottish Water. */
  ea?: Array<[number, number | null, number | null, number | null, (number | null)?, (number | null)?]>;
  ev?: Array<[string | null, string | null, number | null, string | null, number]>; // [start, end, mins, wc, offline_int]
  off?: Array<[string | null, string | null, number, number]>; // [start, end, mins, was_discharging]
  dy?: Array<[string, number, number | null]>; // [YYYY-MM-DD, spill_hours, rain_mm]
  rs?: { id: string; lat: number; lon: number; provider: string };
}

export interface CompanyHistoryShard {
  company: string;
  generated_at_utc: string;
  ledger_start_utc: string | null;
  ledger_end_utc: string | null;
  has_historical_api: boolean;
  assets: Record<string, OutfallHistoryEntry>;
}

export interface NotableEvent {
  id: string;
  category: "dry_day_spill" | "offline_while_discharging" | "prolonged_coastal" | "peak_wet_window";
  title: string;
  asset_uid: string | null;
  site_name: string;
  company: string;
  lat: number;
  lon: number;
  timestamp_utc: string | null;
  duration_h: number | null;
  rain_24h_mm: number | null;
  tidal_cycles: number | null;
  summary: string;
}

export interface NotableEventsBundle {
  generated_at_utc: string;
  events: NotableEvent[];
}

export interface MonitorActivityRow {
  date: string;
  company?: string;
  discharging_assets: number;
  offline_assets: number;
  observed_assets: number;
}

export interface MonitorActivityBundle {
  generated_at_utc: string;
  uk_daily: MonitorActivityRow[];
  by_company_daily: MonitorActivityRow[];
}

export type EntityKind = "constituency" | "senedd" | "beach" | "shellfish" | "river" | "aonb";

export interface EntityYearStat {
  year: number;
  assets: number;
  spills: number | null;
  events: number | null;
  hours: number;
  hours_per_monitor: number;
}

export interface EntitySummary {
  slug: string;
  kind: EntityKind;
  name: string;
  country: string;
  classification?: string;
  /** Year of the annual assessment that gave the classification. */
  classification_year?: number;
  /** Older or local names that records use for a bathing water. */
  other_names?: string[];
  /** False when a bathing water's name is on neither official list. Absent when not known. */
  designated?: false;
  assets: number;
  discharging: number;
  recent_48h: number;
  offline: number;
  low_reporting_lt50: number;
  zero_reporting: number;
  /** Monitors whose return gives the share of the year they worked (not Scottish Water). */
  working_known: number;
  latest_year: number | null;
  latest_hours: number;
  latest_spills: number | null;
  latest_events: number | null;
  latest_hours_per_monitor: number;
  years: EntityYearStat[];
  bbox: [number, number, number, number];
  companies: string[];
  linked_rivers?: string[];
  /** Set when the name is a pre-2024 Westminster boundary (Welsh Water records). */
  boundary?: "pre-2024";
  /** Set when separate rivers share this name: how many the figures add together. */
  separate_rivers?: number;
}

export interface EntityIndexBundle {
  generated_at_utc: string;
  counts: Record<EntityKind, number>;
  entities: Record<EntityKind, EntitySummary[]>;
}

export interface UkAnnualRainfallYear {
  year: number;
  rainfall_mm: number;
  lta_mm: number;
  pct_of_lta_1991_2020: number | null;
  source: string;
}

export interface ProtectedWaterProps {
  id: string;
  kind: "bathing" | "shellfish";
  name: string;
  classification: string;
  classification_year?: number | null;
  country: string;
  outfalls: number;
  discharging: number;
  recent_48h: number;
  offline: number;
  spills_2025: number | null;
  events_2025: number | null;
  hours_2025: number;
  source: string;
}

export interface ProtectedWaterFeature {
  type: "Feature";
  geometry: {
    type: "Point";
    coordinates: [number, number];
  };
  properties: ProtectedWaterProps;
}

export interface ProtectedWatersGeoJSON {
  type: "FeatureCollection";
  features: ProtectedWaterFeature[];
}

export interface AnomalyReport {
  company: string;
  days: number;
  /** The model is trained once a day, so this can be hours older than the rest of the page. */
  trained_at_utc?: string;
  assets_modeled: number;
  panel_rows: number;
  validation_metrics: {
    roc_auc?: number;
    brier?: number;
  };
  suspected_false_positive_hours: number;
  suspected_false_negative_hours: number;
  top_suspected_false_positives: Array<{
    asset_uid: string;
    site_name: string;
    flagged_hours: number;
  }>;
  top_suspected_false_negatives: Array<{
    asset_uid: string;
    site_name: string;
    flagged_hours: number;
  }>;
}

export interface HydroReceptorBucket {
  receptor_class: string;
  assets: number;
  pct: number;
  routing_eligible: boolean;
  spills_2025: number;
  events_2025: number;
  hours_2025: number;
  examples: string[];
}

export interface HydroReceptorsSummary {
  total_live_assets: number;
  routing_eligible_assets: number;
  non_river_inland_assets: number;
  breakdown: HydroReceptorBucket[];
  by_company: Record<string, Record<string, number>>;
}

export interface RiverReachProps {
  lid: string;
  nxt: string | null;
  n: string;
  bn: string;
  bid?: string | null;
  dk: number;
  th?: number | null;
  ord: number;
  f: string;
  ah: number;
  as: number;
  ae: number;
  ao: number;
  pkb: number;
  pkp: number;
  dp: number;
  ms: number;
  dmk?: number | null;
  dbw?: string | null;
}

export interface RiverReachFeature {
  type: "Feature";
  id: number;
  geometry: {
    type: "LineString";
    coordinates: [number, number][];
  };
  properties: RiverReachProps;
}

export interface RiverNetworkGeoJSON {
  type: "FeatureCollection";
  features: RiverReachFeature[];
}

export interface ReachContributor {
  asset_uid: string;
  site_name: string;
  lag_h: number;
  share_pct: number;
}

export interface TopBasinSummary {
  basin_id: string;
  basin_name: string;
  annual_2025_hours: number;
  annual_2025_spills: number;
  annual_2025_outfalls: number;
  active_72h_dose: number;
  max_concurrent_spillers: number;
  outlet_lat: number | null;
  outlet_lon: number | null;
}

export interface BathingWaterAttribution {
  receptor_name: string;
  receptor_type: string;
  lat: number;
  lon: number;
  total_exposure: number;
  direct_coastal_pct: number;
  inland_river_pct: number;
  top_sources: string[];
}

// Tuple: [feature_id, bact, pers, n_spillers, cum_pers]
export type ReachFrameTuple = [number, number, number, number, number];
// Tuple: [lon, lat, is_river_mouth] for a sampled model particle (always in water)
export type ParticleFrameTuple = [number, number, number];

export interface TransportTimeline {
  timestamps: string[];
  /** First hour of `transport_earlier.json`, when this build has one. */
  earlier_from?: string;
  /** Size of the files for those hours, in MB as downloaded. */
  earlier_mb?: number;
  flow_mode: string;
  gauges_matched: number;
  gauges_with_history?: number;
  events_modeled: number;
  marine_sources: number;
  river_mouth_sources: number;
  direct_coastal_sources: number;
  land_repositioned_sources?: number;
  unplaceable_sources?: number;
  shoreline_contacts?: number;
  forcing_tier?: "amm15" | "open_meteo" | "synthetic";
  mask_source?: string;
  land_cells_nonzero?: number;
  reach_frames: ReachFrameTuple[][];
  /** Last frame's sampled particles (hero image); the map loads plume_particles.bin. */
  particle_snapshot?: ParticleFrameTuple[];
  outfall_uids?: string[];
  outfall_frames?: number[][];
  outfall_recent_frames?: number[][];
  reach_contributors: Record<string, ReachContributor[]>;
  river_mouths: Array<{
    outlet_node_id: string;
    basin_id: string;
    basin_name: string;
    lat: number;
    lon: number;
    max_spillers: number;
    total_pers_dose: number;
    top_contributors: Array<{ asset_uid: string; site_name: string; lag_h: number }>;
  }>;
  top_basins: TopBasinSummary[];
  bathing_water_attribution: BathingWaterAttribution[];
}

/** The hours before `TransportTimeline`, in the same form. IDs are those of the main file. */
export interface EarlierTimeline {
  timestamps: string[];
  reach_frames: ReachFrameTuple[][];
  /** [feature_id, load that has passed by the end of these hours]. */
  reach_totals: Array<[number, number]>;
  outfall_frames: number[][];
  outfall_recent_frames: number[][];
}

export interface MonitorHardwareSummary {
  total_live_assets: number;
  matched_vintage_assets: number;
  disclosed_sensor_assets: number;
  faulted_latest_assets: number;
  non_telemetry_logger_all_years: number;
  fault_reasons_latest: Array<{
    reason: string;
    assets: number;
    pct_of_faulted: number;
  }>;
  fault_reasons_by_company: Record<string, Record<string, number>>;
  fault_reasons_all_years: Array<{
    reason: string;
    return_rows: number;
  }>;
  vintage_cohorts: Array<{
    cohort: string;
    assets: number;
    pct: number;
    mean_edm_pct: number | null;
    hardware_fault_assets: number;
    hardware_fault_pct: number;
  }>;
  sensor_types: Array<{
    sensor_type: string;
    assets: number;
    pct: number;
  }>;
  chronic_fault_outfalls: Array<{
    asset_uid: string;
    site_name: string;
    company: string;
    fault_years: number;
    latest_reason: string | null;
    latest_reason_raw: string | null;
    latest_edm_pct: number | null;
    commission_label: string | null;
  }>;
}

export interface WWTWForensicsBundle {
  generated_at_utc: string;
  national_dwf_summary: {
    tier: string;
    total_consents_loaded: number;
    assets_with_dwf_consent: number;
    assets_with_consent_match: number;
    top_dwf_spillers_2025: Array<{
      asset_uid: string;
      site_name: string | null;
      company: string;
      ea_permit_id: string | null;
      dwf_consent_m3d: number | null;
      ea_latest_year: number | null;
      ea_latest_spills: number | null;
      ea_latest_hours: number | null;
      receiving_water: string | null;
    }>;
  };
  budds_farm_audit: {
    permits: Array<{
      asset_uid: string;
      site_name: string | null;
      ea_permit_id: string | null;
      asset_type: string | null;
      receiving_water: string | null;
      dwf_consent_m3d: number | null;
      fft_consent_ls: number | null;
      storm_tank_capacity_m3: number | null;
      uv_disinfection: boolean | null;
      spills_2023: number | null;
      hours_2023: number | null;
      spills_2024: number | null;
      hours_2024: number | null;
      spills_2025: number | null;
      hours_2025: number | null;
      edm_pct_2025: number | null;
    }>;
    emma_audit: {
      eastney: {
        f_ww_point_pct: number | null;
        q_spill_point_m3: number | null;
        physical_consistency_flag: string;
        tracer_class: string;
        caveats: string[];
      };
      havant: {
        f_ww_point_pct: number | null;
        f_ww_p05_pct: number | null;
        f_ww_p50_pct: number | null;
        f_ww_p95_pct: number | null;
        q_spill_point_m3: number | null;
        q_spill_p05_m3: number | null;
        q_spill_p50_m3: number | null;
        q_spill_p95_m3: number | null;
        physical_consistency_flag: string;
        tracer_class: string;
        caveats: string[];
      };
    };
    efficacy_and_toxicity: {
      eastney: { records: Array<{ date: string; c_crude: number; c_final: number; efficacy_pct: number }> };
      havant: { records: Array<{ date: string; c_crude: number; c_final: number; efficacy_pct: number }> };
      crude_nh3_winter_solent: {
        tan_mg_l: number;
        nh3_n_mg_l: number;
        eqs_mg_l: number;
        eqs_ratio: number;
      };
      crude_nh3_summer_solent: {
        tan_mg_l: number;
        nh3_n_mg_l: number;
        eqs_mg_l: number;
        eqs_ratio: number;
      };
      ro_concentrate_tn: {
        c_feed: number;
        c_permeate: number;
        c_concentrate: number;
        concentration_factor: number;
      };
    };
  };
  solent_sonde_wq: {
    tier: string;
    stations: Array<{
      station_id: string;
      label: string;
      lat: number | null;
      lon: number | null;
      n_readings: number;
      latest_timestamp_utc: string | null;
      ammonium_latest_mg_l: number | null;
      ammonium_max_mg_l: number | null;
      conductivity_median_us_cm: number | null;
      ph_median: number | null;
      temp_median_c: number | null;
      salinity_median_psu: number | null;
      do_min_mg_l: number | null;
      peak_nh3_n_mg_l: number | null;
      peak_nh3_eqs_ratio: number | null;
      used_reference_ph_temp: boolean;
    }>;
  };
  national_sonde_summary?: {
    tier: string;
    stations_synced: number;
    stations_exceeding_ref_eqs: number;
    top_stations: Array<{
      station_id: string;
      n_readings: number;
      ammonium_max_mg_l: number;
      derived_freshwater_nh3_n_mg_l: number;
      eqs_ratio: number;
    }>;
  };
}
