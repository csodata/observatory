import type { DisplayState } from "./types";

export const COMPANY_LABELS: Record<string, string> = {
  southern_water: "Southern Water",
  thames_water: "Thames Water",
  wessex_water: "Wessex Water",
  southwest_water: "South West Water",
  anglian_water: "Anglian Water",
  united_utilities: "United Utilities",
  severn_trent: "Severn Trent",
  yorkshire_water: "Yorkshire Water",
  northumbrian_water: "Northumbrian Water",
  welsh_water: "Welsh Water (Dŵr Cymru)",
  scottish_water: "Scottish Water",
};

export const STATUS_META: Record<
  DisplayState,
  { label: string; short: string; color: string }
> = {
  discharging: { label: "Active Discharge", short: "Discharging", color: "var(--red)" },
  recent_48h: { label: "Recent ≤48h", short: "Recent ≤48h", color: "var(--amber)" },
  not_discharging: { label: "Not Discharging", short: "Not Discharging", color: "var(--status-idle)" },
  offline: { label: "Offline / No Data", short: "Offline", color: "var(--purple)" },
};

export const WEATHER_LABELS: Record<string, string> = {
  dry_day: "Dry-Day",
  storm: "Storm",
  low_rain: "Low Rain",
  infiltration_tail: "Infiltration Tail",
  unknown: "Unmatched",
};

export const SECTOR_LABELS: Record<string, string> = {
  isle_of_wight: "Isle of Wight",
  solent_harbours: "Solent Harbours",
  east_sussex: "East Sussex",
  west_sussex: "West Sussex",
  east_kent: "East Kent",
  north_kent: "North Kent",
};

export const RECEPTOR_LABELS: Record<string, string> = {
  river: "River / Stream",
  drainage_channel: "Drainage Channel / SWS",
  estuary_tidal: "Estuary / Tidal Harbour",
  coastal_sea: "Coastal / Open Sea",
  canal: "Canal (Impounded)",
  lake_reservoir: "Lake / Reservoir",
  groundwater_land: "Groundwater / Soakaway",
  unknown: "Unclassified",
};

export const RECEPTOR_COLORS: Record<string, string> = {
  river: "#38bdf8",
  drainage_channel: "#60a5fa",
  estuary_tidal: "#14b8a6",
  coastal_sea: "#0ea5e9",
  canal: "#a855f7",
  lake_reservoir: "#818cf8",
  groundwater_land: "#f59e0b",
  unknown: "#64748b",
};

export const FAULT_REASON_LABELS: Record<string, string> = {
  sensor_failure: "Sensor failure / issue",
  non_telemetry_logger: "Non-telemetry data logger (access)",
  comms_failure: "Comms failure / issue",
  telemetry_failure: "Telemetry / archiving failure",
  power_failure: "Power failure / issue",
  install_design: "Installation / design issue",
  maintenance_works: "Capital / maintenance works",
  revoked_decommissioned: "Permit revoked / decommissioned",
  other: "Other (<90% uptime)",
};

export const FAULT_REASON_COLORS: Record<string, string> = {
  sensor_failure: "#ef4444",
  non_telemetry_logger: "#e879f9",
  comms_failure: "#f59e0b",
  telemetry_failure: "#fb923c",
  power_failure: "#eab308",
  install_design: "#06b6d4",
  maintenance_works: "#64748b",
  revoked_decommissioned: "#475569",
  other: "#94a3b8",
};

export const VINTAGE_COHORT_LABELS: Record<string, string> = {
  pre_2016: "Pre-2016 (Early legacy)",
  "2016_2019": "2016–2019 (AMP6)",
  "2020_2021": "2020–2021 (AMP7 Wave 1)",
  "2022_2023": "2022–2023 (AMP7 Wave 2)",
  "2024_plus": "2024+ (Recent)",
};

export const VINTAGE_COHORT_COLORS: Record<string, string> = {
  pre_2016: "#c026d3",
  "2016_2019": "#f59e0b",
  "2020_2021": "#38bdf8",
  "2022_2023": "#14b8a6",
  "2024_plus": "#22c55e",
};

export const SENSOR_TYPE_LABELS: Record<string, string> = {
  ultrasonic: "Ultrasonic Level",
  radar: "Radar Level",
  float_switch: "Float Switch / Ballcock",
  tilt_switch: "Tilt Switch",
  optical: "Optical / IR Probe",
  pressure_transducer: "Hydrostatic Pressure",
  conductivity_probe: "Conductivity / Electrode",
  pump_run: "Pump-Run Signal",
  flow_meter: "Flow / Area-Velocity",
  hybrid: "Hybrid / Dual Sensor",
  other: "Other Sensor",
};

export const SENSOR_TYPE_COLORS: Record<string, string> = {
  ultrasonic: "#38bdf8",
  radar: "#22c55e",
  float_switch: "#ef4444",
  tilt_switch: "#f97316",
  optical: "#e879f9",
  pressure_transducer: "#14b8a6",
  conductivity_probe: "#eab308",
  pump_run: "#818cf8",
  flow_meter: "#06b6d4",
  hybrid: "#ec4899",
  other: "#94a3b8",
};

export function escapeHtml(value: unknown): string {
  const s = value === null || value === undefined ? "" : String(value);
  return s
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function companyRegulator(company: string): "EA" | "NRW" | "SEPA" {
  const c = company.toLowerCase();
  if (c.includes("welsh") || c.includes("cymru") || c.includes("hafren")) return "NRW";
  if (c.includes("scottish")) return "SEPA";
  return "EA";
}

const ukDateTimeFmt = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/London",
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  timeZoneName: "short",
});

export function formatUkDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return escapeHtml(iso);
  return ukDateTimeFmt.format(d);
}

export function formatDurationMs(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) return "";
  const mins = Math.floor(ms / 60000);
  if (mins < 1) return "<1m";
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  const remM = mins % 60;
  if (hrs < 48) return remM > 0 ? `${hrs}h ${remM}m` : `${hrs}h`;
  const days = Math.floor(hrs / 24);
  const remH = hrs % 24;
  return remH > 0 ? `${days}d ${remH}h` : `${days}d`;
}

export function formatRelativeAge(iso: string | null | undefined, refMs = Date.now()): string {
  if (!iso) return "";
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "";
  const diff = Math.max(0, refMs - t);
  return `${formatDurationMs(diff)} ago`;
}

export function formatElapsedBetween(
  startIso: string | null | undefined,
  endIso?: string | null,
  refMs = Date.now()
): string {
  if (!startIso) return "";
  const s = new Date(startIso).getTime();
  if (Number.isNaN(s)) return "";
  const e = endIso ? new Date(endIso).getTime() : refMs;
  if (Number.isNaN(e) || e < s) return "";
  return formatDurationMs(e - s);
}

export function formatCompact(n: number): string {
  if (!Number.isFinite(n)) return "—";
  const abs = Math.abs(n);
  if (abs >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (abs >= 10_000) return `${(n / 1_000).toFixed(0)}k`;
  if (abs >= 1_000) return `${(n / 1_000).toFixed(1)}k`;
  if (Number.isInteger(n)) return n.toLocaleString();
  return n.toFixed(1);
}
