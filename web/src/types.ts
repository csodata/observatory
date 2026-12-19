export type DisplayState = "discharging" | "recent_48h" | "not_discharging" | "offline";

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
    not_genuine_events: number;
    not_genuine_minutes: number;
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
