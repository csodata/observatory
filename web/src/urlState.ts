import type {
  CoastalScopeConfig,
  CoastalScopeMode,
  DisplayState,
  EntityKind,
  MapColorMode,
  TracerMode,
} from "./types";
import type { RevisionPeriod } from "./revisions";

export type TabId =
  | "overview"
  | "live"
  | "places"
  | "forensics"
  | "trends"
  | "reaudit"
  | "coastal"
  | "methods"
  | "credits"
  | "monitor"
  | "company"
  | "compare"
  | "coast";
export type TrendsNorm = "totals" | "per_monitor";
export type TrendsMetric = "hours" | "spills";
export type ReauditMode = "onset" | "active_under24" | "not_genuine";
export type CoastalMode = "compare" | "dry" | "storm";

export interface CameraState {
  lat: number;
  lon: number;
  zoom: number;
}

export type MapMode = "observed" | "model";

export interface LiveUrlState {
  /** Which evidence tier the map shows: observed monitors, or model spread. */
  mapMode: MapMode;
  camera?: CameraState;
  outfall?: string;
  reach?: string;
  company: string;
  receptor: string;
  statuses: DisplayState[];
  query: string;
  dryDayOnly: boolean;
  highSpillerOnly: boolean;
  coastalScope: CoastalScopeConfig;
  colorMode: MapColorMode;
  faultReason: string;
  vintageCohort: string;
  revisionPeriod: RevisionPeriod;
  showRivers: boolean;
  showPlumes: boolean;
  showPuffRings: boolean;
  showProtectedWaters: boolean;
  showTimelineRain: boolean;
  tracerMode: TracerMode;
  cumulative: boolean;
  /** The timeline includes the hours before the latest 72. */
  /** Up to 8 days, not the last 72 hours. */
  longTimeline: boolean;
  timestamp?: string;
  clusterEnabled: boolean;
  clusterRadius: number;
  clusterMaxZoom: number;
}

export interface TrendsUrlState {
  company: string;
  norm: TrendsNorm;
  metric: TrendsMetric;
}

export interface ReauditUrlState {
  mode: ReauditMode;
}

export interface CoastalUrlState {
  mode: CoastalMode;
}

export interface MethodsUrlState {
  section?: string;
}

/** Monitor (#monitor?id=<uid>) and company (#company?id=<slug>) profiles. */
export interface ProfileUrlState {
  monitor?: string;
  company?: string;
  /** Places on the compare page, as "kind:slug". */
  compare?: string[];
}

export interface PlacesUrlState {
  kind: EntityKind;
  slug?: string;
  norm: "per_monitor" | "totals";
}

export interface ParsedRoute {
  tab: TabId;
  live: LiveUrlState;
  places: PlacesUrlState;
  trends: TrendsUrlState;
  reaudit: ReauditUrlState;
  coastal: CoastalUrlState;
  methods: MethodsUrlState;
  profile: ProfileUrlState;
}

export interface FullRouteState {
  live: LiveUrlState;
  places: PlacesUrlState;
  trends: TrendsUrlState;
  reaudit: ReauditUrlState;
  coastal: CoastalUrlState;
  methods: MethodsUrlState;
  profile?: ProfileUrlState;
}

export const VALID_TABS = new Set<TabId>([
  "overview",
  "live",
  "places",
  "forensics",
  "trends",
  "reaudit",
  "coastal",
  "methods",
  "credits",
  "monitor",
  "company",
  "compare",
  "coast",
]);

export const VALID_ENTITY_KINDS = new Set<EntityKind>([
  "constituency",
  "senedd",
  "beach",
  "shellfish",
  "river",
  "aonb",
]);

export const ALL_STATUSES: DisplayState[] = [
  "discharging",
  "recent_48h",
  "not_discharging",
  "offline",
];

export const VALID_RECEPTORS = new Set<string>([
  "river",
  "drainage_channel",
  "estuary_tidal",
  "coastal_sea",
  "canal",
  "lake_reservoir",
  "groundwater_land",
]);

export const VALID_COLOR_MODES = new Set<MapColorMode>([
  "status",
  "fault_reason",
  "vintage",
  "sensor_type",
  "revised",
]);

export const VALID_TRACER_MODES = new Set<TracerMode>([
  "bacteria",
  "persistent",
  "spill_count",
  "annual_2025",
]);

export const VALID_COASTAL_MODES = new Set<CoastalScopeMode>([
  "direct",
  "upstream_hours",
  "upstream_km",
  "full_basin",
]);

export const VALID_CLUSTER_MAX_ZOOMS = [7, 9, 11] as const;

export const DEFAULT_CAMERA: CameraState = { lat: 53.8, lon: -2.2, zoom: 5.3 };

export const DEFAULT_COASTAL_SCOPE: CoastalScopeConfig = {
  enabled: false,
  mode: "direct",
  maxHours: 12,
  maxKm: 15,
  mouthMaxKm: 5.0,
};

export const DEFAULT_CLUSTER_RADIUS = 42;
export const DEFAULT_CLUSTER_MAX_ZOOM = 9;

export function createDefaultLiveState(): LiveUrlState {
  return {
    mapMode: "observed",
    company: "all",
    receptor: "all",
    statuses: [...ALL_STATUSES],
    query: "",
    dryDayOnly: false,
    highSpillerOnly: false,
    coastalScope: { ...DEFAULT_COASTAL_SCOPE },
    colorMode: "status",
    faultReason: "all",
    vintageCohort: "all",
    revisionPeriod: "all",
    showRivers: true,
    showPlumes: true,
    showPuffRings: false,
    showProtectedWaters: false,
    showTimelineRain: true,
    tracerMode: "persistent",
    cumulative: false,
    longTimeline: true,
    clusterEnabled: true,
    clusterRadius: DEFAULT_CLUSTER_RADIUS,
    clusterMaxZoom: DEFAULT_CLUSTER_MAX_ZOOM,
  };
}

export function createDefaultTrendsState(): TrendsUrlState {
  return {
    company: "all",
    norm: "per_monitor",
    metric: "hours",
  };
}

export function createDefaultReauditState(): ReauditUrlState {
  return { mode: "onset" };
}

export function createDefaultCoastalState(): CoastalUrlState {
  return { mode: "compare" };
}

export function createDefaultMethodsState(): MethodsUrlState {
  return {};
}

export function createDefaultPlacesState(): PlacesUrlState {
  return { kind: "constituency", norm: "per_monitor" };
}

export function isDefaultCamera(cam: CameraState): boolean {
  return (
    Math.abs(cam.lat - DEFAULT_CAMERA.lat) <= 0.02 &&
    Math.abs(cam.lon - DEFAULT_CAMERA.lon) <= 0.02 &&
    Math.abs(cam.zoom - DEFAULT_CAMERA.zoom) <= 0.05
  );
}

export function formatCompactUtc(iso: string): string {
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return iso;
  const d = new Date(ms);
  const yyyy = d.getUTCFullYear();
  const mm = String(d.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(d.getUTCDate()).padStart(2, "0");
  const hh = String(d.getUTCHours()).padStart(2, "0");
  const min = String(d.getUTCMinutes()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}T${hh}:${min}Z`;
}

export function resolveTimelineFrameIndex(timestamps: string[], requestedIso?: string): number {
  const latestIdx = Math.max(0, timestamps.length - 1);
  if (!requestedIso || timestamps.length === 0) return latestIdx;
  const targetMs = Date.parse(requestedIso);
  if (!Number.isFinite(targetMs)) return latestIdx;

  let bestIdx = latestIdx;
  let bestDiff = Infinity;
  for (let i = 0; i < timestamps.length; i++) {
    const ms = Date.parse(timestamps[i]);
    if (!Number.isFinite(ms)) continue;
    const diff = Math.abs(ms - targetMs);
    if (diff < bestDiff) {
      bestDiff = diff;
      bestIdx = i;
    }
  }
  return bestDiff <= 30 * 60 * 1000 ? bestIdx : latestIdx;
}

function clamp(n: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, n));
}

function parseCamera(params: URLSearchParams): CameraState | undefined {
  const llRaw = params.get("ll");
  const zRaw = params.get("z");
  if (!llRaw || !zRaw) return undefined;
  const parts = llRaw.split(",");
  if (parts.length !== 2) return undefined;
  const lat = Number(parts[0]);
  const lon = Number(parts[1]);
  const zoom = Number(zRaw);
  if (!Number.isFinite(lat) || !Number.isFinite(lon) || !Number.isFinite(zoom)) {
    return undefined;
  }
  if (lat < -90 || lat > 90 || lon < -180 || lon > 180 || zoom < 1 || zoom > 20) {
    return undefined;
  }
  return { lat, lon, zoom };
}

function parseStatuses(raw: string | null): DisplayState[] {
  if (raw === null) return [...ALL_STATUSES];
  const trimmed = raw.trim();
  if (trimmed === "none") return [];
  const requested = new Set(
    trimmed
      .split(",")
      .map((s) => s.trim())
      .filter((s): s is DisplayState => (ALL_STATUSES as string[]).includes(s))
  );
  if (requested.size === 0) return [...ALL_STATUSES];
  return ALL_STATUSES.filter((s) => requested.has(s));
}

export function parseRoute(hash: string): ParsedRoute {
  const raw = hash.replace(/^#/, "");
  const qIdx = raw.indexOf("?");
  const tabPart = (qIdx >= 0 ? raw.slice(0, qIdx) : raw).trim();
  const queryPart = qIdx >= 0 ? raw.slice(qIdx + 1) : "";
  const params = new URLSearchParams(queryPart);

  const live = createDefaultLiveState();
  const places = createDefaultPlacesState();
  const trends = createDefaultTrendsState();
  const reaudit = createDefaultReauditState();
  const coastal = createDefaultCoastalState();
  const methods = createDefaultMethodsState();
  const profile: ProfileUrlState = {};

  // Friendly #entity/<kind>/<slug> redirect support; bare root lands on #overview
  let tab: TabId = VALID_TABS.has(tabPart as TabId) ? (tabPart as TabId) : "overview";
  if (tabPart.startsWith("entity/")) {
    const parts = tabPart.split("/");
    const k = parts[1] as EntityKind | undefined;
    const s = parts[2]?.trim();
    if (k && VALID_ENTITY_KINDS.has(k)) {
      tab = "places";
      places.kind = k;
      if (s) places.slug = s;
    }
  }

  if (tab === "live") {
    live.camera = parseCamera(params);
    const outfall = params.get("outfall")?.trim();
    const reach = params.get("reach")?.trim();
    if (outfall) {
      live.outfall = outfall;
    } else if (reach) {
      live.reach = reach;
    }

    if (params.get("mode") === "model") live.mapMode = "model";
    const company = params.get("company")?.trim();
    if (company) live.company = company;

    const receptor = params.get("receptor")?.trim();
    if (receptor && VALID_RECEPTORS.has(receptor)) {
      live.receptor = receptor;
    }

    live.statuses = parseStatuses(params.get("status"));

    const q = params.get("q");
    if (q !== null) live.query = q;

    if (params.get("dry") === "1") live.dryDayOnly = true;
    if (params.get("high") === "1") live.highSpillerOnly = true;

    const coastalMode = params.get("coastal")?.trim() as CoastalScopeMode | undefined;
    if (coastalMode && VALID_COASTAL_MODES.has(coastalMode)) {
      live.coastalScope.enabled = true;
      live.coastalScope.mode = coastalMode;
      const upRaw = params.get("up");
      if (upRaw !== null) {
        const upNum = Number(upRaw);
        if (Number.isFinite(upNum)) {
          if (coastalMode === "upstream_hours") {
            live.coastalScope.maxHours = Math.round(clamp(upNum, 1, 72));
          } else if (coastalMode === "upstream_km") {
            live.coastalScope.maxKm = Math.round(clamp(upNum, 1, 150));
          }
        }
      }
      const mouthRaw = params.get("mouth");
      if (mouthRaw !== null) {
        const mouthNum = Number(mouthRaw);
        if (Number.isFinite(mouthNum)) {
          const snapped = Math.round(clamp(mouthNum, 0, 10) * 2) / 2;
          live.coastalScope.mouthMaxKm = snapped;
        }
      }
    }

    const color = params.get("color")?.trim() as MapColorMode | undefined;
    if (color && VALID_COLOR_MODES.has(color)) {
      live.colorMode = color;
    }

    const fault = params.get("fault")?.trim();
    if (fault && live.colorMode === "fault_reason") {
      live.faultReason = fault;
    }

    const vintage = params.get("vintage")?.trim();
    if (vintage && live.colorMode === "vintage") {
      live.vintageCohort = vintage;
    }

    const period = params.get("period")?.trim();
    if (live.colorMode === "revised" && (period === "7d" || period === "30d")) {
      live.revisionPeriod = period;
    }

    if (params.get("rivers") === "0") live.showRivers = false;
    if (params.get("plumes") === "0") live.showPlumes = false;
    if (params.get("puffs") === "1") live.showPuffRings = true;
    if (params.get("pw") === "1") live.showProtectedWaters = true;
    if (params.get("train") === "0") live.showTimelineRain = false;
    else if (params.get("train") === "1") live.showTimelineRain = true;

    const tracer = params.get("tracer")?.trim() as TracerMode | undefined;
    if (tracer && VALID_TRACER_MODES.has(tracer)) {
      live.tracerMode = tracer;
    }
    if (params.get("cum") === "1") live.cumulative = true;
    if (params.get("span") === "recent") live.longTimeline = false;

    const ts = params.get("t")?.trim();
    if (ts && Number.isFinite(Date.parse(ts))) {
      live.timestamp = ts;
    }

    if (params.get("cluster") === "0") live.clusterEnabled = false;
    const crRaw = params.get("cr");
    if (crRaw !== null) {
      const cr = Number(crRaw);
      if (Number.isFinite(cr)) {
        live.clusterRadius = Math.round(clamp(cr, 16, 80) / 2) * 2;
      }
    }
    const czRaw = params.get("cz");
    if (czRaw !== null) {
      const cz = Number(czRaw);
      if ((VALID_CLUSTER_MAX_ZOOMS as readonly number[]).includes(cz)) {
        live.clusterMaxZoom = cz;
      }
    }
  } else if (tab === "places") {
    const kind = params.get("kind")?.trim() as EntityKind | undefined;
    if (kind && VALID_ENTITY_KINDS.has(kind)) places.kind = kind;
    const slug = params.get("slug")?.trim();
    if (slug && /^[a-z0-9-]+$/.test(slug)) places.slug = slug;
    const norm = params.get("norm")?.trim();
    if (norm === "totals" || norm === "per_monitor") places.norm = norm;
  } else if (tab === "trends") {
    const company = params.get("company")?.trim();
    if (company) trends.company = company;
    const norm = params.get("norm")?.trim();
    if (norm === "per_monitor" || norm === "totals") trends.norm = norm;
    const metric = params.get("metric")?.trim();
    if (metric === "spills" || metric === "hours") trends.metric = metric;
  } else if (tab === "reaudit") {
    const mode = params.get("mode")?.trim();
    if (mode === "onset" || mode === "active_under24" || mode === "not_genuine") {
      reaudit.mode = mode;
    }
  } else if (tab === "coastal") {
    const mode = params.get("mode")?.trim();
    if (mode === "compare" || mode === "dry" || mode === "storm") {
      coastal.mode = mode;
    }
  } else if (tab === "methods") {
    const section = params.get("section")?.trim();
    if (section && /^[a-zA-Z0-9_-]+$/.test(section)) {
      methods.section = section;
    }
  } else if (tab === "compare") {
    const raw = params.get("p") ?? "";
    profile.compare = raw
      .split(",")
      .map((x) => x.trim())
      .filter((x) => /^[a-z]+:[a-z0-9-]+$/.test(x))
      .slice(0, 4);
  } else if (tab === "monitor" || tab === "company") {
    const id = params.get("id")?.trim();
    if (id && id.length <= 200) {
      if (tab === "monitor") profile.monitor = id;
      else if (/^[a-z_]+$/.test(id)) profile.company = id;
    }
  }

  return { tab, live, places, trends, reaudit, coastal, methods, profile };
}

export function serializeRoute(tab: TabId, state: FullRouteState): string {
  const qs = new URLSearchParams();

  if (tab === "live") {
    const l = state.live;
    if (l.camera && !isDefaultCamera(l.camera)) {
      qs.set("ll", `${l.camera.lat.toFixed(4)},${l.camera.lon.toFixed(4)}`);
      qs.set("z", String(Number(l.camera.zoom.toFixed(2))));
    }
    if (l.outfall) {
      qs.set("outfall", l.outfall);
    } else if (l.reach) {
      qs.set("reach", l.reach);
    }
    if (l.company && l.company !== "all") qs.set("company", l.company);
    if (l.receptor && l.receptor !== "all") qs.set("receptor", l.receptor);

    const statusSet = new Set(l.statuses);
    const canonicalStatuses = ALL_STATUSES.filter((s) => statusSet.has(s));
    if (canonicalStatuses.length === 0) {
      qs.set("status", "none");
    } else if (canonicalStatuses.length < ALL_STATUSES.length) {
      qs.set("status", canonicalStatuses.join(","));
    }

    if (l.query.trim()) qs.set("q", l.query.trim());
    if (l.dryDayOnly) qs.set("dry", "1");
    if (l.highSpillerOnly) qs.set("high", "1");

    if (l.coastalScope.enabled) {
      qs.set("coastal", l.coastalScope.mode);
      if (
        l.coastalScope.mode === "upstream_hours" &&
        l.coastalScope.maxHours !== DEFAULT_COASTAL_SCOPE.maxHours
      ) {
        qs.set("up", String(l.coastalScope.maxHours));
      } else if (
        l.coastalScope.mode === "upstream_km" &&
        l.coastalScope.maxKm !== DEFAULT_COASTAL_SCOPE.maxKm
      ) {
        qs.set("up", String(l.coastalScope.maxKm));
      }
      if (
        l.coastalScope.mode !== "direct" &&
        Math.abs(l.coastalScope.mouthMaxKm - DEFAULT_COASTAL_SCOPE.mouthMaxKm) > 0.01
      ) {
        qs.set("mouth", String(Number(l.coastalScope.mouthMaxKm.toFixed(1))));
      }
    }

    if (l.colorMode !== "status") qs.set("color", l.colorMode);
    if (l.colorMode === "fault_reason" && l.faultReason && l.faultReason !== "all") {
      qs.set("fault", l.faultReason);
    }
    if (l.colorMode === "vintage" && l.vintageCohort && l.vintageCohort !== "all") {
      qs.set("vintage", l.vintageCohort);
    }
    if (l.colorMode === "revised" && l.revisionPeriod !== "all") qs.set("period", l.revisionPeriod);

    if (l.mapMode === "model") qs.set("mode", "model");
    if (!l.showRivers) qs.set("rivers", "0");
    if (!l.showPlumes) qs.set("plumes", "0");
    if (l.showPuffRings) qs.set("puffs", "1");
    if (l.showProtectedWaters) qs.set("pw", "1");
    if (!l.showTimelineRain) qs.set("train", "0");

    if (l.tracerMode !== "persistent") qs.set("tracer", l.tracerMode);
    if (l.cumulative) qs.set("cum", "1");
    if (!l.longTimeline) qs.set("span", "recent");
    if (l.timestamp && l.tracerMode !== "annual_2025") {
      qs.set("t", formatCompactUtc(l.timestamp));
    }

    if (!l.clusterEnabled) {
      qs.set("cluster", "0");
    } else {
      if (l.clusterRadius !== DEFAULT_CLUSTER_RADIUS) {
        qs.set("cr", String(l.clusterRadius));
      }
      if (l.clusterMaxZoom !== DEFAULT_CLUSTER_MAX_ZOOM) {
        qs.set("cz", String(l.clusterMaxZoom));
      }
    }
  } else if (tab === "places") {
    if (state.places.kind !== "constituency") qs.set("kind", state.places.kind);
    if (state.places.slug) qs.set("slug", state.places.slug);
    if (state.places.norm !== "per_monitor") qs.set("norm", state.places.norm);
  } else if (tab === "trends") {
    if (state.trends.company && state.trends.company !== "all") {
      qs.set("company", state.trends.company);
    }
    if (state.trends.norm !== "per_monitor") qs.set("norm", state.trends.norm);
    if (state.trends.metric !== "hours") qs.set("metric", state.trends.metric);
  } else if (tab === "reaudit") {
    if (state.reaudit.mode !== "onset") qs.set("mode", state.reaudit.mode);
  } else if (tab === "coastal") {
    if (state.coastal.mode !== "compare") qs.set("mode", state.coastal.mode);
  } else if (tab === "methods") {
    if (state.methods.section) qs.set("section", state.methods.section);
  } else if (tab === "monitor") {
    if (state.profile?.monitor) qs.set("id", state.profile.monitor);
  } else if (tab === "company") {
    if (state.profile?.company) qs.set("id", state.profile.company);
  } else if (tab === "compare") {
    if (state.profile?.compare?.length) qs.set("p", state.profile.compare.join(","));
  }

  const str = qs.toString();
  return `#${tab}${str ? `?${str}` : ""}`;
}
