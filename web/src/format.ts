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
  discharging: { label: "Discharging", short: "Discharging", color: "var(--red)" },
  recent_48h: { label: "Recent ≤48 h", short: "Recent ≤48 h", color: "var(--amber)" },
  not_discharging: { label: "Not discharging", short: "Not discharging", color: "var(--status-idle)" },
  offline: { label: "Offline / no data", short: "Offline", color: "var(--purple)" },
};

export const WEATHER_LABELS: Record<string, string> = {
  dry_day: "Dry day",
  storm: "Storm",
  low_rain: "Low rain",
  infiltration_tail: "Infiltration tail",
  unknown: "Unmatched",
};

export const WEATHER_COLORS: Record<string, string> = {
  storm: "var(--wx-storm)",
  low_rain: "var(--wx-low-rain)",
  dry_day: "var(--wx-dry)",
  infiltration_tail: "var(--wx-tail)",
  unknown: "var(--wx-unmatched)",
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

/** Read a CSS custom property value from `:root` (for WebGL/MapLibre literals). */
export function readCssToken(name: string, fallback = "currentColor"): string {
  if (typeof document === "undefined") return fallback;
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}

/** Resolve a map of `var(--token)` strings into concrete CSS colour literals for WebGL. */
export function resolveColorMap(colors: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(colors)) {
    const m = /^var\(\s*(--[^,\s)]+)\s*\)$/.exec(v.trim());
    out[k] = m ? readCssToken(m[1], v) : v;
  }
  return out;
}

export const RECEPTOR_COLORS: Record<string, string> = {
  river: "var(--cat-sky)",
  drainage_channel: "var(--cat-blue)",
  estuary_tidal: "var(--cat-teal)",
  coastal_sea: "var(--cat-sky-deep)",
  canal: "var(--cat-purple)",
  lake_reservoir: "var(--cat-indigo)",
  groundwater_land: "var(--cat-amber)",
  unknown: "var(--cat-slate)",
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
  sensor_failure: "var(--cat-red)",
  non_telemetry_logger: "var(--cat-fuchsia)",
  comms_failure: "var(--cat-amber)",
  telemetry_failure: "var(--cat-orange-soft)",
  power_failure: "var(--cat-yellow)",
  install_design: "var(--cat-cyan)",
  maintenance_works: "var(--cat-slate)",
  revoked_decommissioned: "var(--cat-slate-dark)",
  other: "var(--cat-slate-light)",
};

export const VINTAGE_COHORT_LABELS: Record<string, string> = {
  pre_2016: "Pre-2016 (Early legacy)",
  "2016_2019": "2016–2019 (AMP6)",
  "2020_2021": "2020–2021 (AMP7 Wave 1)",
  "2022_2023": "2022–2023 (AMP7 Wave 2)",
  "2024_plus": "2024+ (Recent)",
};

export const VINTAGE_COHORT_COLORS: Record<string, string> = {
  pre_2016: "var(--cat-fuchsia-deep)",
  "2016_2019": "var(--cat-amber)",
  "2020_2021": "var(--cat-sky)",
  "2022_2023": "var(--cat-teal)",
  "2024_plus": "var(--cat-green)",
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
  ultrasonic: "var(--cat-sky)",
  radar: "var(--cat-green)",
  float_switch: "var(--cat-red)",
  tilt_switch: "var(--cat-orange)",
  optical: "var(--cat-fuchsia)",
  pressure_transducer: "var(--cat-teal)",
  conductivity_probe: "var(--cat-yellow)",
  pump_run: "var(--cat-indigo)",
  flow_meter: "var(--cat-cyan)",
  hybrid: "var(--cat-pink)",
  other: "var(--cat-slate-light)",
};

/** "14% above average", "9% below average" or "average", to a whole %. */
export function formatRainDiff(diff: number): string {
  const n = Math.round(Math.abs(diff));
  return n === 0 ? "average" : `${n}% ${diff > 0 ? "above" : "below"} average`;
}

export type EvidenceTier = "Observed" | "Derived" | "Reported" | "Modelled";

/** The evidence tag beside a figure (docs/design/design-language.md, Evidence tiers). */
export function tierTag(tier: EvidenceTier): string {
  if (tier === "Modelled") return `<span class="tier-tag tier-tag-model">Model estimate</span>`;
  return `<span class="tier-tag${tier === "Derived" ? " tier-tag-derived" : ""}">${tier}</span>`;
}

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

/**
 * How a river leads to the designated water named beside it (`dbw`, `dmk`).
 * 0 means the river passes an overflow recorded against that water.
 */
export function leadsToNote(dmk: number | null | undefined): string {
  if (dmk === null || dmk === undefined) return "";
  return dmk === 0 ? "reached by its river" : `${dmk.toFixed(1)} km from the river mouth`;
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

/** Minimum polling history before "offline after a spill" hours mean anything. */
export const MIN_LEDGER_HOURS_FOR_POTENTIAL_POLLUTION = 24;

export interface LedgerCoverage {
  hours: number;
  polls: number;
  sufficient: boolean;
  /** Plain reason shown instead of a figure when coverage is too short. */
  reason: string;
}

/**
 * How much polling history the build holds. Offline-after-spill hours only
 * accrue between polls, so a short ledger reports 0 h even when monitors have
 * gone offline mid-spill. Older builds without ledger fields count as sufficient.
 */
export function ledgerCoverage(stats: {
  ledger_start_utc?: string | null;
  observed_at_utc?: string | null;
  ledger_poll_count?: number;
} | null | undefined): LedgerCoverage {
  if (!stats || !stats.ledger_start_utc || !stats.observed_at_utc) {
    return { hours: Number.NaN, polls: 0, sufficient: true, reason: "" };
  }
  const hours =
    (new Date(stats.observed_at_utc).getTime() - new Date(stats.ledger_start_utc).getTime()) /
    3_600_000;
  const polls = stats.ledger_poll_count ?? 0;
  const sufficient = polls >= 2 && hours >= MIN_LEDGER_HOURS_FOR_POTENTIAL_POLLUTION;
  const span = hours < 1 ? `${Math.round(hours * 60)} min` : `${hours.toFixed(1)} h`;
  return {
    hours,
    polls,
    sufficient,
    reason: `Polling history covers ${span} (${polls.toLocaleString()} ${polls === 1 ? "poll" : "polls"}); at least ${MIN_LEDGER_HOURS_FOR_POTENTIAL_POLLUTION} h is needed.`,
  };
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

/** Readable hours without invented SI prefixes like "Mh" or "kh" (content-style.md). */
export function formatHoursReadable(hours: number): string {
  if (!Number.isFinite(hours)) return "—";
  if (Math.abs(hours) >= 1_000_000) {
    return `${(hours / 1_000_000).toFixed(1)} million h`;
  }
  return `${Math.round(hours).toLocaleString()} h`;
}
