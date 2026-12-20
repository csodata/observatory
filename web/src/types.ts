export type DisplayState = "discharging" | "recent_48h" | "not_discharging" | "offline";
export type ThemePreference = "system" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";
export type TracerMode = "bacteria" | "persistent" | "spill_count" | "annual_2025";
export type CoastalScopeMode = "direct" | "upstream_hours" | "upstream_km" | "full_basin";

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
  at?: string | null; // asset_type
  co?: string | null; // constituency
  bw?: string | null; // bathing_water_name
  sf?: string | null; // shellfish_water_name
  ey?: number | null; // ea_latest_year
  es?: number | null; // ea_latest_spills (12/24h)
  eh?: number | null; // ea_latest_hours
  eu?: number | null; // ea_latest_edm_pct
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
  offline: number;
  last_observed_utc: string | null;
}

export interface SummaryStats {
  generated_at_utc: string;
  total_monitors: number;
  total_discharging: number;
  total_recent_48h: number;
  total_offline: number;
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
    post_spill_48h_samples: number;
    baseline_samples: number;
    post_spill_median_ecoli: number | null;
    baseline_median_ecoli: number | null;
    post_spill_mean_ecoli: number | null;
    baseline_mean_ecoli: number | null;
    post_spill_median_enterococci: number | null;
    baseline_median_enterococci: number | null;
  };
}

export interface EATrends {
  by_year: Array<{
    year: number;
    assets: number;
    total_spills: number;
    total_hours: number;
    mean_edm_pct: number | null;
  }>;
  by_company_year: Array<{
    company: string;
    year: number;
    assets: number;
    total_spills: number;
    total_hours: number;
    mean_edm_pct: number | null;
  }>;
  top_constituencies_2025: Array<{
    constituency: string;
    assets: number;
    total_spills: number;
    total_hours: number;
  }>;
  top_outfalls_2025: Array<{
    unique_id: string;
    site_name: string;
    company: string;
    constituency: string | null;
    spills: number | null;
    hours: number;
    bathing_water: string | null;
    shellfish_water: string | null;
  }>;
  top_constituencies_by_company_2025?: Record<
    string,
    Array<{
      constituency: string;
      assets: number;
      total_spills: number;
      total_hours: number;
    }>
  >;
  top_outfalls_by_company_2025?: Record<
    string,
    Array<{
      unique_id: string;
      site_name: string;
      company: string;
      constituency: string | null;
      spills: number | null;
      hours: number;
      bathing_water: string | null;
      shellfish_water: string | null;
    }>
  >;
}

export interface AnomalyReport {
  company: string;
  days: number;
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
// Tuple: [lon, lat, sigma_m, bact, pers, is_river_mouth]
export type PuffFrameTuple = [number, number, number, number, number, number];

export interface TransportTimeline {
  timestamps: string[];
  flow_mode: string;
  gauges_matched: number;
  events_modeled: number;
  marine_sources: number;
  river_mouth_sources: number;
  direct_coastal_sources: number;
  reach_frames: ReachFrameTuple[][];
  puff_frames: PuffFrameTuple[][];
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
