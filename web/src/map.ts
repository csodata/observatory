import {
  loadPlumeBacteria,
  loadPlumeField,
  loadPlumeParticles,
  paintWindow,
  PLUME_SUPERSAMPLE,
  resolveRamp,
  type PlumeField,
} from "./plumeField";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import {
  FAULT_REASON_COLORS,
  readCssToken,
  resolveColorMap,
  SENSOR_TYPE_COLORS,
  VINTAGE_COHORT_COLORS,
} from "./format";
import { REVISION_EFFECT_COLORS, REVISION_RING_EFFECTS, type RevisionEffect } from "./revisions";
import type {
  CoastalScopeConfig,
  DisplayState,
  MapColorMode,
  OutfallFeature,
  OutfallGeoJSON,
  OutfallProps,
  ProtectedWaterProps,
  ProtectedWatersGeoJSON,
  RainfallTimeline,
  ResolvedTheme,
  RiverNetworkGeoJSON,
  RiverReachFeature,
  RiverReachProps,
  TracerMode,
  TransportTimeline,
} from "./types";
import type { CameraState } from "./urlState";

const CLUSTER_SRC = "outfalls-clustered";
const ACTIVE_SRC = "outfalls-active";
const SELECTED_SRC = "outfalls-selected";
const RIVER_SRC = "river-network";
const PATH_SRC = "selected-path-to-sea";
const PLUME_SRC = "coastal-plumes";
const HOVER_BASIN_MOUTH_SRC = "hover-basin-mouth-src";

const CLUSTER_CIRCLES = "clusters";
const CLUSTER_COUNT = "cluster-count";
const UNCLUSTERED_POINTS = "unclustered-point";
const OFFLINE_POINTS = "offline-point";
const ACTIVE_POINTS = "active-discharging";
const SELECTED_RING = "selected-outfall-ring";
const RIVER_BASE = "river-base";
const RIVER_ACTIVE = "river-active";
const RIVER_HOVER_HALO = "river-hover-halo";
const RIVER_HOVER_LINE = "river-hover-line";
const HOVER_BASIN_MOUTH = "hover-basin-mouth";
const PATH_LINE = "path-to-sea-line";
const PATH_TIDAL = "path-to-sea-tidal";
const PATH_TIDAL_LABEL = "path-to-sea-tidal-label";
const PATH_MOUTH = "path-to-sea-mouth";
const PLUME_PUFFS = "coastal-plumes-puffs";
const PLUME_FIELD_PREFIX = "coastal-plume-field-";
const TRANSPARENT_PIXEL =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";
const FORCING_TIER_LABELS: Record<string, string> = {
  amm15: "Met Office AMM15 shelf model (1.5 km)",
  open_meteo: "Open-Meteo point currents (coarse)",
  synthetic: "Synthetic M2 + S2 tide (no current data)",
};

function formatPlumeValue(v: number): string {
  if (v >= 1) return v.toFixed(2);
  if (v >= 0.001) return v.toPrecision(2);
  return "< 0.001";
}
const PROTECTED_WATERS_SRC = "protected-waters-src";
const PROTECTED_WATERS_LAYER = "protected-waters-layer";
const SEARCH_PIN_SRC = "search-pin-src";
const SEARCH_PIN_RING = "search-pin-ring";
const SEARCH_PIN_DOT = "search-pin-dot";
const TIMELINE_RAIN_SRC = "timeline-rain-src";
const TIMELINE_RAIN_FILL = "timeline-rain-fill";
const RAIN_STATION_LINK_SRC = "rain-station-link-src";
const RAIN_STATION_LINK_LINE = "rain-station-link-line";
const RAIN_STATION_LINK_DOT = "rain-station-link-dot";

export interface FilterCriteria {
  company: string;
  receptorClass: string;
  statuses: Set<DisplayState>;
  query: string;
  dryDayOnly: boolean;
  coastalScope: CoastalScopeConfig;
  highSpillerOnly: boolean;
  faultReason: string;
  vintageCohort: string;
}

export interface TransportRenderState {
  showRivers: boolean;
  showPlumes: boolean;
  showPuffRings: boolean;
  tracerMode: TracerMode;
  cumulative: boolean;
  frameIdx: number;
}

export interface FilterResult {
  total: number;
  discharging: number;
  recent_48h: number;
  not_discharging: number;
  offline: number;
  directCoastal: number;
  indirectCoastal: number;
  /** Counts under every filter except status. */
  byStatus: Record<DisplayState, number>;
}

interface MapPalette {
  clusterFill: string;
  clusterStroke: string;
  clusterText: string;
  pointStroke: string;
  activeStroke: string;
  offlineFill: string;
  offlineStroke: string;
  selectedOuter: string;
  selectedInner: string;
}

const EMPTY_FC: OutfallGeoJSON = { type: "FeatureCollection", features: [] };

export class ObservatoryMap {
  private map: maplibregl.Map;
  private theme: ResolvedTheme;
  private fullData: OutfallGeoJSON | null = null;
  private lastFiltered: OutfallFeature[] = [];
  private byUid = new Map<string, OutfallFeature>();
  private selectedFeature: OutfallFeature | null = null;
  private onSelect: (props: OutfallProps, overlapping?: OutfallProps[]) => void;
  private onSelectReach?: (props: RiverReachProps) => void;
  private onCameraChange?: (cam: CameraState) => void;
  private hasGlyphs = true;
  private listenersBound = false;
  private fallbackApplied = false;
  private clusterEnabled = true;
  private clusterRadius = 42;
  private clusterMaxZoom = 9;
  private colorMode: MapColorMode = "status";
  private revisionEffects = new Map<string, RevisionEffect>();

  private riverData: RiverNetworkGeoJSON | null = null;
  private riverByLid = new Map<string, RiverReachFeature>();
  private timelineData: TransportTimeline | null = null;
  private pathToSeaFC: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };
  private transportState: TransportRenderState = {
    showRivers: true,
    showPlumes: true,
    showPuffRings: false,
    tracerMode: "persistent",
    cumulative: false,
    frameIdx: 0,
  };
  private lastCoastalScope: CoastalScopeConfig = {
    enabled: false,
    mode: "direct",
    maxHours: 12,
    maxKm: 15,
    mouthMaxKm: 5,
  };
  private activeFeatureIds: number[] = [];
  private hoveredBasinId: string | null = null;
  private hoveredBasinOutlet: [number, number] | null = null;
  private plumePopup: maplibregl.Popup | null = null;
  private plumeField: PlumeField | null = null;
  private plumeFieldRequested = false;
  private plumeBacteriaRequested = false;
  private plumeParticles: Array<Array<[number, number, number]>> | null = null;
  private plumeParticlesRequested = false;
  private plumeFieldLayerCount = 0;
  private plumeCanvas: HTMLCanvasElement | null = null;
  /** Per window: key of what is currently drawn ("" = transparent). */
  private plumeDrawn: string[] = [];
  private protectedWatersData: ProtectedWatersGeoJSON | null = null;
  private showProtectedWaters = false;
  private searchPinFC: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };
  private onSelectProtectedWater?: (props: ProtectedWaterProps) => void;
  private rainfallTimelineData: RainfallTimeline | null = null;
  private showTimelineRain = true;
  private lastOutfallFrameKey = "";
  /** Zoom a flight to an outfall is heading for, so a sheet opening mid-flight keeps it. */
  private flightZoom: number | null = null;
  private isTimelineHistorical = false;
  private rainStationLinkFC: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

  constructor(
    containerId: string,
    onSelect: (props: OutfallProps, overlapping?: OutfallProps[]) => void,
    initialTheme: ResolvedTheme = "dark",
    onSelectReach?: (props: RiverReachProps) => void,
    initialCamera?: CameraState,
    onCameraChange?: (cam: CameraState) => void
  ) {
    this.onSelect = onSelect;
    this.onSelectReach = onSelectReach;
    this.onCameraChange = onCameraChange;
    this.theme = initialTheme;

    this.map = new maplibregl.Map({
      container: containerId,
      style: this.buildStyle(initialTheme),
      center: initialCamera ? [initialCamera.lon, initialCamera.lat] : [-2.2, 53.8],
      zoom: initialCamera ? initialCamera.zoom : 5.3,
      // The credit to OpenStreetMap and CARTO must always be readable, so it never collapses.
      attributionControl: false,
    });
    this.map.addControl(new maplibregl.AttributionControl({ compact: false }), "bottom-right");
    this.map.addControl(new maplibregl.NavigationControl(), "top-left");

    this.map.on("moveend", () => {
      this.onCameraChange?.(this.getCamera());
    });

    this.map.on("error", (ev) => {
      if (this.fallbackApplied || !this.hasGlyphs) return;
      const msg = String((ev as { error?: { message?: string } })?.error?.message ?? "");
      if (msg.includes("cartocdn") || msg.includes("Failed to fetch") || msg.includes("style")) {
        this.fallbackApplied = true;
        this.hasGlyphs = false;
        this.map.setStyle(this.buildOsmFallbackStyle());
        this.map.once("style.load", () => this.renderLayers());
      }
    });
  }

  private buildStyle(theme: ResolvedTheme): string | maplibregl.StyleSpecification {
    if (this.fallbackApplied) {
      this.hasGlyphs = false;
      return this.buildOsmFallbackStyle();
    }
    this.hasGlyphs = true;
    const cartoKey = (import.meta.env.VITE_CARTO_API_KEY ?? "").trim();
    const base =
      theme === "light"
        ? "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json"
        : "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json";
    return cartoKey ? `${base}?key=${encodeURIComponent(cartoKey)}` : base;
  }

  private buildOsmFallbackStyle(): maplibregl.StyleSpecification {
    return {
      version: 8,
      sources: {
        osm: {
          type: "raster",
          tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
          tileSize: 256,
          attribution: "© OpenStreetMap contributors",
        },
      },
      layers: [{ id: "osm-raster", type: "raster", source: "osm" }],
    };
  }

  setTheme(theme: ResolvedTheme): void {
    if (this.theme === theme) return;
    this.theme = theme;
    this.map.setStyle(this.buildStyle(theme));
    this.map.once("style.load", () => {
      this.renderLayers();
    });
  }

  /** Put a page button in the map's own control stack, below the zoom buttons. */
  addButtonControl(button: HTMLElement): void {
    const group = document.createElement("div");
    group.className = "maplibregl-ctrl maplibregl-ctrl-group";
    group.appendChild(button);
    this.map.addControl({ onAdd: () => group, onRemove: () => group.remove() }, "top-left");
  }

  fitToBounds([west, south, east, north]: [number, number, number, number]): void {
    this.map.fitBounds([west, south, east, north], {
      padding: 48,
      maxZoom: 12,
      duration: this.motionDuration(600),
    });
  }

  setClusterConfig(opts: { enabled?: boolean; radius?: number; maxZoom?: number }): void {
    if (opts.enabled !== undefined) this.clusterEnabled = opts.enabled;
    if (opts.radius !== undefined) this.clusterRadius = opts.radius;
    if (opts.maxZoom !== undefined) this.clusterMaxZoom = opts.maxZoom;
    const src = this.map.getSource(CLUSTER_SRC) as maplibregl.GeoJSONSource | undefined;
    src?.setClusterOptions({
      cluster: this.clusterEnabled,
      clusterRadius: this.clusterRadius,
      clusterMaxZoom: this.clusterMaxZoom,
    });
  }

  private motionDuration(ms: number): number {
    if (typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      return 0;
    }
    return ms;
  }

  getCamera(): CameraState {
    const c = this.map.getCenter();
    return {
      lat: c.lat,
      lon: c.lng,
      zoom: this.map.getZoom(),
    };
  }

  setCamera(cam: CameraState, animate = false): void {
    const dur = animate ? this.motionDuration(550) : 0;
    if (dur === 0) {
      this.map.jumpTo({ center: [cam.lon, cam.lat], zoom: cam.zoom });
    } else {
      this.map.flyTo({ center: [cam.lon, cam.lat], zoom: cam.zoom, duration: dur });
    }
  }

  resize(): void {
    this.map.resize();
  }

  resetView(): void {
    this.map.flyTo({ center: [-2.2, 53.8], zoom: 5.3, duration: this.motionDuration(550) });
  }

  private splitFeatures(features: OutfallFeature[]): {
    clustered: OutfallGeoJSON;
    active: OutfallGeoJSON;
  } {
    const nonActive: OutfallFeature[] = [];
    const active: OutfallFeature[] = [];
    for (const f of features) {
      const p = f.properties;
      let isHighlight = false;
      if (this.colorMode === "revised") {
        const effect = this.revisionEffects.get(p.u);
        if (effect) active.push({ ...f, properties: { ...p, rvk: effect } });
        else nonActive.push(f);
        continue;
      }
      if (this.colorMode === "fault_reason") {
        isHighlight = Boolean(p.fr);
      } else if (this.colorMode === "sensor_type") {
        isHighlight = Boolean(p.st);
      } else if (this.colorMode === "vintage") {
        isHighlight = false;
      } else {
        isHighlight = p.s === "discharging";
      }
      if (isHighlight) {
        active.push(f);
      } else {
        nonActive.push(f);
      }
    }
    return {
      clustered: { type: "FeatureCollection", features: nonActive },
      active: { type: "FeatureCollection", features: active },
    };
  }

  private readMapPalette(): MapPalette {
    return {
      clusterFill: readCssToken("--cluster-fill"),
      clusterStroke: readCssToken("--map-cluster-stroke"),
      clusterText: readCssToken("--map-cluster-text"),
      pointStroke: readCssToken("--map-point-stroke"),
      activeStroke: readCssToken("--map-active-stroke"),
      offlineFill: readCssToken("--map-offline-fill"),
      offlineStroke: readCssToken("--map-offline-stroke"),
      selectedOuter: readCssToken("--map-selected-outer"),
      selectedInner: readCssToken("--map-selected-inner"),
    };
  }

  private buildMatchExpr(
    prop: string,
    palette: Record<string, string>,
    fallback: string
  ): maplibregl.ExpressionSpecification {
    const resolved = resolveColorMap(palette);
    const pairs: unknown[] = [];
    for (const [k, v] of Object.entries(resolved)) {
      pairs.push(k, v);
    }
    return [
      "match",
      ["coalesce", ["get", prop], "__none__"],
      ...pairs,
      fallback,
    ] as unknown as maplibregl.ExpressionSpecification;
  }

  private getPointColorExpr(layer: "unclustered" | "active" | "offline"): maplibregl.ExpressionSpecification | string {
    const mutedHealthy = readCssToken("--map-muted-healthy");
    const mutedUnknown = readCssToken("--map-muted-unknown");
    if (this.colorMode === "fault_reason") {
      return this.buildMatchExpr("fr", FAULT_REASON_COLORS, mutedHealthy);
    }
    if (this.colorMode === "vintage") {
      return this.buildMatchExpr("cc", VINTAGE_COHORT_COLORS, mutedUnknown);
    }
    if (this.colorMode === "sensor_type") {
      return this.buildMatchExpr("st", SENSOR_TYPE_COLORS, mutedUnknown);
    }
    if (this.colorMode === "revised") {
      if (layer !== "active") return mutedUnknown;
      const rings = Object.fromEntries(
        Object.entries(REVISION_EFFECT_COLORS).map(([k, v]) => [
          k,
          REVISION_RING_EFFECTS.includes(k as RevisionEffect) ? "var(--map-offline-fill)" : v,
        ])
      );
      return this.buildMatchExpr("rvk", rings, mutedUnknown);
    }
    if (layer === "active") {
      return [
        "match",
        ["coalesce", ["get", "_tl_state"], "discharging"],
        "off",
        readCssToken("--map-status-idle"),
        "recent_48h",
        readCssToken("--amber"),
        readCssToken("--red"),
      ] as maplibregl.ExpressionSpecification;
    }
    if (layer === "offline") return this.readMapPalette().offlineFill;
    if (this.isTimelineHistorical) {
      return readCssToken("--map-status-idle");
    }
    return [
      "match",
      ["get", "s"],
      "recent_48h",
      readCssToken("--amber"),
      readCssToken("--map-status-idle"),
    ] as maplibregl.ExpressionSpecification;
  }

  private activeStrokeColor(pal: MapPalette): maplibregl.ExpressionSpecification {
    if (this.colorMode === "revised") {
      const strokes = Object.fromEntries(
        Object.entries(REVISION_EFFECT_COLORS).map(([k, v]) => [
          k,
          REVISION_RING_EFFECTS.includes(k as RevisionEffect) ? v : "var(--map-point-stroke)",
        ])
      );
      return this.buildMatchExpr("rvk", strokes, pal.pointStroke);
    }
    return [
      "match",
      ["coalesce", ["get", "_tl_state"], "discharging"],
      "off",
      pal.pointStroke,
      "recent_48h",
      pal.pointStroke,
      this.colorMode === "status" ? pal.activeStroke : pal.pointStroke,
    ];
  }

  private activeStrokeWidth(): maplibregl.ExpressionSpecification | number {
    if (this.colorMode !== "revised") return 0.7;
    return ["match", ["get", "rvk"], REVISION_RING_EFFECTS, 2.4, 0.7] as maplibregl.ExpressionSpecification;
  }

  private activeRadius(): maplibregl.ExpressionSpecification {
    // Few monitors are marked in this mode, so all of its marks are drawn larger.
    const [far, near] = this.colorMode === "revised" ? [4.2, 7] : [2.8, 5.8];
    return ["interpolate", ["linear"], ["zoom"], 5, far, 11, near];
  }

  /** Monitors to colour in the "revised" mode, with the effect of the latest change. */
  setRevisionEffects(effects: Map<string, RevisionEffect>): void {
    this.revisionEffects = effects;
    if (this.colorMode !== "revised" || !this.map.getSource(CLUSTER_SRC)) return;
    const { clustered, active } = this.splitFeatures(this.lastFiltered);
    (this.map.getSource(CLUSTER_SRC) as maplibregl.GeoJSONSource).setData(clustered as unknown as GeoJSON.GeoJSON);
    (this.map.getSource(ACTIVE_SRC) as maplibregl.GeoJSONSource).setData(active as unknown as GeoJSON.GeoJSON);
  }

  /** Monitors with a revision, and all monitors, after the current filters. */
  revisedCounts(): { shown: number; total: number } {
    const shown = this.lastFiltered.filter((f) => this.revisionEffects.has(f.properties.u)).length;
    return { shown, total: this.lastFiltered.length };
  }

  setColorMode(mode: MapColorMode): void {
    if (this.colorMode === mode) return;
    this.colorMode = mode;
    this.isTimelineHistorical = false;
    this.lastOutfallFrameKey = "";
    // Do not gate on isStyleLoaded(): it is false just after renderLayers() adds its sources,
    // so a colour mode set by a link would leave the points in status colours. The checks below
    // cover a map with no layers yet, and renderLayers() then uses the new mode.

    if (this.map.getSource(CLUSTER_SRC)) {
      const { clustered, active } = this.splitFeatures(this.lastFiltered);
      (this.map.getSource(CLUSTER_SRC) as maplibregl.GeoJSONSource).setData(
        clustered as unknown as GeoJSON.GeoJSON
      );
      (this.map.getSource(ACTIVE_SRC) as maplibregl.GeoJSONSource).setData(
        active as unknown as GeoJSON.GeoJSON
      );
    }

    const pal = this.readMapPalette();
    if (this.map.getLayer(UNCLUSTERED_POINTS)) {
      this.map.setPaintProperty(UNCLUSTERED_POINTS, "circle-color", this.getPointColorExpr("unclustered"));
      this.map.setPaintProperty(
        UNCLUSTERED_POINTS,
        "circle-opacity",
        mode === "fault_reason" ? 0.55 : 0.88
      );
    }
    if (this.map.getLayer(OFFLINE_POINTS)) {
      this.map.setPaintProperty(OFFLINE_POINTS, "circle-color", this.getPointColorExpr("offline"));
      this.map.setPaintProperty(
        OFFLINE_POINTS,
        "circle-stroke-color",
        mode === "status" ? pal.offlineStroke : pal.pointStroke
      );
      this.map.setPaintProperty(OFFLINE_POINTS, "circle-stroke-width", mode === "status" ? 1.8 : 0.8);
    }
    if (this.map.getLayer(ACTIVE_POINTS)) {
      this.map.setPaintProperty(ACTIVE_POINTS, "circle-color", this.getPointColorExpr("active"));
      this.map.setPaintProperty(
        ACTIVE_POINTS,
        "circle-stroke-color",
        this.activeStrokeColor(pal)
      );
      this.map.setPaintProperty(ACTIVE_POINTS, "circle-stroke-width", this.activeStrokeWidth());
      this.map.setPaintProperty(ACTIVE_POINTS, "circle-radius", this.activeRadius());
    }
    this.syncTimelineOutfalls();
  }

  private readModelPalette() {
    const val = (name: string) => readCssToken(name, "transparent");
    return {
      model0: val("--model-0"),
      model1: val("--model-1"),
      model2: val("--model-2"),
      model3: val("--model-3"),
      model4: val("--model-4"),
      solid1: val("--model-1-solid"),
      solid2: val("--model-2-solid"),
      solid3: val("--model-3-solid"),
      solid4: val("--model-4-solid"),
      puffRiver: val("--model-puff-river"),
      puffCoastal: val("--model-puff-coastal"),
      path: val("--model-path"),
      surface: val("--surface"),
    };
  }

  private bindListenersOnce(): void {
    if (this.listenersBound) return;
    this.listenersBound = true;

    this.map.on("click", CLUSTER_CIRCLES, async (e) => {
      const features = this.map.queryRenderedFeatures(e.point, { layers: [CLUSTER_CIRCLES] });
      const clusterId = features[0]?.properties?.cluster_id;
      if (clusterId === undefined) return;
      const src = this.map.getSource(CLUSTER_SRC) as maplibregl.GeoJSONSource;
      const zoom = await src.getClusterExpansionZoom(Number(clusterId));
      const geom = features[0].geometry as GeoJSON.Point;
      this.map.easeTo({
        center: geom.coordinates as [number, number],
        zoom,
        duration: this.motionDuration(450),
      });
    });

    for (const layerId of [UNCLUSTERED_POINTS, OFFLINE_POINTS, ACTIVE_POINTS]) {
      this.map.on("click", layerId, (e) => {
        const hitLayers = [ACTIVE_POINTS, OFFLINE_POINTS, UNCLUSTERED_POINTS].filter((id) =>
          Boolean(this.map.getLayer(id))
        );
        const bbox: [maplibregl.PointLike, maplibregl.PointLike] = [
          [e.point.x - 6, e.point.y - 6],
          [e.point.x + 6, e.point.y + 6],
        ];
        const hits = this.map.queryRenderedFeatures(bbox, { layers: hitLayers });
        const seen = new Set<string>();
        const unique: OutfallFeature[] = [];
        for (const h of hits) {
          const uid = (h.properties as unknown as OutfallProps | undefined)?.u;
          if (!uid || seen.has(uid)) continue;
          seen.add(uid);
          const stored = this.byUid.get(uid) ?? (h as unknown as OutfallFeature);
          unique.push(stored);
        }
        const primary = unique[0];
        if (primary?.properties) {
          this.setSelection(primary);
          this.onSelect(
            primary.properties,
            unique.length > 1 ? unique.map((f) => f.properties) : undefined
          );
        }
      });
      this.map.on("mouseenter", layerId, () => {
        this.map.getCanvas().style.cursor = "pointer";
      });
      this.map.on("mouseleave", layerId, () => {
        this.map.getCanvas().style.cursor = "";
      });
    }

    this.map.on("mouseenter", CLUSTER_CIRCLES, () => {
      this.map.getCanvas().style.cursor = "pointer";
    });
    this.map.on("mouseleave", CLUSTER_CIRCLES, () => {
      this.map.getCanvas().style.cursor = "";
    });

    for (const rLayer of [RIVER_ACTIVE, RIVER_BASE]) {
      this.map.on("click", rLayer, (e) => {
        // Avoid firing if an outfall point was clicked directly on top
        const outfallHits = this.map.queryRenderedFeatures(e.point, {
          layers: [UNCLUSTERED_POINTS, OFFLINE_POINTS, ACTIVE_POINTS].filter((id) =>
            Boolean(this.map.getLayer(id))
          ),
        });
        if (outfallHits.length > 0) return;
        const feat = e.features?.[0];
        if (feat?.properties && this.onSelectReach) {
          this.setSelection(null);
          this.onSelectReach(feat.properties as unknown as RiverReachProps);
        }
      });
      this.map.on("mouseenter", rLayer, () => {
        this.map.getCanvas().style.cursor = "pointer";
      });
      this.map.on("mouseleave", rLayer, () => {
        this.map.getCanvas().style.cursor = "";
      });
    }

    this.map.on("mousemove", (e) => this.handlePlumeHover(e));
    this.map.on("moveend", () => this.renderPlumeField());
    this.map.on("mouseout", () => this.plumePopup?.remove());

    this.map.on("click", PROTECTED_WATERS_LAYER, (e) => {
      const outfallHits = this.map.queryRenderedFeatures(e.point, {
        layers: [UNCLUSTERED_POINTS, OFFLINE_POINTS, ACTIVE_POINTS].filter((id) =>
          Boolean(this.map.getLayer(id))
        ),
      });
      if (outfallHits.length > 0) return;
      const feat = e.features?.[0];
      if (feat?.properties && this.onSelectProtectedWater) {
        this.onSelectProtectedWater(feat.properties as unknown as ProtectedWaterProps);
      }
    });
    this.map.on("mouseenter", PROTECTED_WATERS_LAYER, () => {
      this.map.getCanvas().style.cursor = "pointer";
    });
    this.map.on("mouseleave", PROTECTED_WATERS_LAYER, () => {
      this.map.getCanvas().style.cursor = "";
    });
  }

  private renderLayers(): void {
    if (!this.fullData) return;
    const { clustered, active } = this.splitFeatures(this.lastFiltered);
    const pal = this.readMapPalette();

    if (this.map.getSource(CLUSTER_SRC)) {
      (this.map.getSource(CLUSTER_SRC) as maplibregl.GeoJSONSource).setData(
        clustered as unknown as GeoJSON.GeoJSON
      );
      (this.map.getSource(ACTIVE_SRC) as maplibregl.GeoJSONSource).setData(
        active as unknown as GeoJSON.GeoJSON
      );
      this.syncSelectionSource();
      return;
    }

    this.map.addSource(CLUSTER_SRC, {
      type: "geojson",
      data: clustered as unknown as GeoJSON.GeoJSON,
      cluster: this.clusterEnabled,
      clusterMaxZoom: this.clusterMaxZoom,
      clusterRadius: this.clusterRadius,
    });

    this.map.addSource(ACTIVE_SRC, {
      type: "geojson",
      data: active as unknown as GeoJSON.GeoJSON,
    });

    this.map.addSource(SELECTED_SRC, {
      type: "geojson",
      data: (this.selectedFeature
        ? { type: "FeatureCollection", features: [this.selectedFeature] }
        : EMPTY_FC) as unknown as GeoJSON.GeoJSON,
    });

    // River & coastal plume sources (rendered underneath outfall markers)
    this.map.addSource(RIVER_SRC, {
      type: "geojson",
      data: (this.riverData ?? EMPTY_FC) as unknown as GeoJSON.GeoJSON,
    });
    this.map.addSource(PATH_SRC, {
      type: "geojson",
      data: this.pathToSeaFC as unknown as GeoJSON.GeoJSON,
    });
    this.map.addSource(PLUME_SRC, {
      type: "geojson",
      data: EMPTY_FC as unknown as GeoJSON.GeoJSON,
    });
    this.map.addSource(HOVER_BASIN_MOUTH_SRC, {
      type: "geojson",
      data: this.buildHoverOutletFC() as unknown as GeoJSON.GeoJSON,
    });
    this.map.addSource(PROTECTED_WATERS_SRC, {
      type: "geojson",
      data: (this.protectedWatersData ?? EMPTY_FC) as unknown as GeoJSON.GeoJSON,
    });
    this.map.addSource(SEARCH_PIN_SRC, {
      type: "geojson",
      data: this.searchPinFC as unknown as GeoJSON.GeoJSON,
    });
    this.map.addSource(TIMELINE_RAIN_SRC, {
      type: "geojson",
      data: EMPTY_FC as unknown as GeoJSON.GeoJSON,
    });
    this.map.addSource(RAIN_STATION_LINK_SRC, {
      type: "geojson",
      data: this.rainStationLinkFC as unknown as GeoJSON.GeoJSON,
    });

    const cssRain = getComputedStyle(document.documentElement);
    const r1 = cssRain.getPropertyValue("--rain-1").trim() || "transparent";
    const r2 = cssRain.getPropertyValue("--rain-2").trim() || "transparent";
    const r3 = cssRain.getPropertyValue("--rain-3").trim() || "transparent";
    const r4 = cssRain.getPropertyValue("--rain-4").trim() || "transparent";
    const rainAccent = cssRain.getPropertyValue("--accent").trim() || "currentColor";
    const rainStroke = cssRain.getPropertyValue("--protected-stroke").trim() || "transparent";

    this.map.addLayer({
      id: TIMELINE_RAIN_FILL,
      type: "fill",
      source: TIMELINE_RAIN_SRC,
      layout: { visibility: this.showTimelineRain ? "visible" : "none" },
      paint: {
        // Dry cells (under 0.1 mm/h) draw nothing; tinting them read as rain.
        "fill-color": [
          "step",
          ["coalesce", ["get", "mm"], 0],
          "transparent",
          0.1,
          r1,
          0.5,
          r2,
          2.0,
          r3,
          5.0,
          r4,
        ],
        "fill-opacity": 0.85,
      },
    });

    this.map.addLayer({
      id: RAIN_STATION_LINK_LINE,
      type: "line",
      source: RAIN_STATION_LINK_SRC,
      filter: ["==", ["geometry-type"], "LineString"],
      paint: {
        "line-color": rainAccent,
        "line-width": 1.6,
        "line-dasharray": [3, 3],
        "line-opacity": 0.85,
      },
    });

    this.map.addLayer({
      id: RAIN_STATION_LINK_DOT,
      type: "circle",
      source: RAIN_STATION_LINK_SRC,
      filter: ["==", ["geometry-type"], "Point"],
      paint: {
        "circle-radius": 5,
        "circle-color": rainAccent,
        "circle-stroke-width": 1.5,
        "circle-stroke-color": rainStroke,
      },
    });

    const modelPal = this.readModelPalette();
    // Optional particle layer: sampled model particles, always in water.
    this.map.addLayer({
      id: PLUME_PUFFS,
      type: "circle",
      source: PLUME_SRC,
      layout: { visibility: this.transportState.showPuffRings ? "visible" : "none" },
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 1, 9, 1.8, 13, 3],
        "circle-color": ["match", ["get", "rm"], 1, modelPal.puffRiver, modelPal.puffCoastal],
        "circle-opacity": 0.7,
      },
    });
    this.plumeFieldLayerCount = 0;
    this.syncPlumeFieldLayers();

    this.map.addLayer({
      id: RIVER_BASE,
      type: "line",
      source: RIVER_SRC,
      layout: {
        visibility: this.transportState.showRivers ? "visible" : "none",
        "line-cap": "round",
        "line-join": "round",
      },
      paint: {
        "line-color": modelPal.solid1,
        "line-opacity": 0.28,
        "line-width": ["interpolate", ["linear"], ["zoom"], 5, 0.9, 10, 2.0],
      },
    });

    this.map.addLayer({
      id: RIVER_ACTIVE,
      type: "line",
      source: RIVER_SRC,
      layout: {
        visibility: this.transportState.showRivers ? "visible" : "none",
        "line-cap": "round",
        "line-join": "round",
      },
      paint: {
        "line-color": [
          "interpolate",
          ["linear"],
          ["coalesce", ["feature-state", "norm"], 0],
          0.0,
          modelPal.model0,
          0.05,
          modelPal.solid1,
          0.25,
          modelPal.solid2,
          0.6,
          modelPal.solid3,
          1.0,
          modelPal.solid4,
        ],
        "line-opacity": [
          "case",
          [">", ["coalesce", ["feature-state", "norm"], 0], 0.01],
          0.9,
          0.0,
        ],
        "line-width": [
          "interpolate",
          ["linear"],
          ["coalesce", ["feature-state", "norm"], 0],
          0.0,
          1.0,
          0.2,
          2.6,
          0.6,
          4.2,
          1.0,
          6.0,
        ],
      },
    });

    this.map.addLayer({
      id: PATH_LINE,
      type: "line",
      source: PATH_SRC,
      filter: ["all", ["==", ["geometry-type"], "LineString"], ["!", ["get", "tidal"]]],
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": modelPal.path,
        "line-width": 4.5,
        "line-opacity": 0.95,
      },
    });

    this.map.addLayer({
      id: PATH_TIDAL,
      type: "line",
      source: PATH_SRC,
      filter: ["all", ["==", ["geometry-type"], "LineString"], ["get", "tidal"]],
      layout: { "line-join": "round" },
      paint: {
        "line-color": modelPal.path,
        "line-width": 4.5,
        "line-opacity": 0.95,
        "line-dasharray": [1.6, 0.9],
      },
    });

    if (this.hasGlyphs) {
      this.map.addLayer({
        id: PATH_TIDAL_LABEL,
        type: "symbol",
        source: PATH_SRC,
        minzoom: 9,
        filter: ["all", ["==", ["geometry-type"], "LineString"], ["get", "tidal"]],
        layout: {
          "symbol-placement": "line",
          "text-field": "Tidal: water moves both ways here",
          "text-font": ["Open Sans Bold", "Noto Sans Bold"],
          "text-size": 12,
          "text-offset": [0, 1.2],
          "text-max-angle": 40,
        },
        paint: {
          "text-color": modelPal.path,
          "text-halo-color": modelPal.surface,
          "text-halo-width": 2,
        },
      });
    }

    this.map.addLayer({
      id: PATH_MOUTH,
      type: "circle",
      source: PATH_SRC,
      filter: ["==", ["geometry-type"], "Point"],
      paint: {
        "circle-radius": 7,
        "circle-color": modelPal.path,
        "circle-stroke-width": 2,
        "circle-stroke-color": modelPal.surface,
      },
    });

    const css = getComputedStyle(document.documentElement);
    const pwBath = css.getPropertyValue("--protected-bathing").trim() || "currentColor";
    const pwShell = css.getPropertyValue("--protected-shellfish").trim() || "currentColor";
    const pwStroke = css.getPropertyValue("--protected-stroke").trim() || "transparent";
    const searchPinCol = css.getPropertyValue("--search-pin").trim() || "currentColor";

    this.map.addLayer({
      id: PROTECTED_WATERS_LAYER,
      type: "circle",
      source: PROTECTED_WATERS_SRC,
      layout: { visibility: this.showProtectedWaters ? "visible" : "none" },
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 4.2, 10, 7.5],
        "circle-color": ["match", ["get", "kind"], "bathing", pwBath, pwShell],
        "circle-opacity": 0.9,
        "circle-stroke-width": 1.6,
        "circle-stroke-color": pwStroke,
      },
    });

    this.map.addLayer({
      id: SEARCH_PIN_RING,
      type: "circle",
      source: SEARCH_PIN_SRC,
      paint: {
        "circle-radius": 13,
        "circle-color": "transparent",
        "circle-stroke-width": 2.2,
        "circle-stroke-color": searchPinCol,
      },
    });

    this.map.addLayer({
      id: SEARCH_PIN_DOT,
      type: "circle",
      source: SEARCH_PIN_SRC,
      paint: {
        "circle-radius": 5,
        "circle-color": searchPinCol,
        "circle-stroke-width": 1.5,
        "circle-stroke-color": pwStroke,
      },
    });

    this.map.addLayer({
      id: CLUSTER_CIRCLES,
      type: "circle",
      source: CLUSTER_SRC,
      filter: ["has", "point_count"],
      paint: {
        "circle-color": pal.clusterFill,
        "circle-stroke-color": pal.clusterStroke,
        "circle-stroke-width": 1.3,
        "circle-radius": ["step", ["get", "point_count"], 13, 50, 17, 250, 22],
        "circle-opacity": 0.88,
      },
    });

    if (this.hasGlyphs) {
      this.map.addLayer({
        id: CLUSTER_COUNT,
        type: "symbol",
        source: CLUSTER_SRC,
        filter: ["has", "point_count"],
        layout: {
          "text-field": ["get", "point_count_abbreviated"],
          "text-font": ["Open Sans Bold", "Noto Sans Bold"],
          "text-size": 11,
        },
        paint: {
          "text-color": pal.clusterText,
        },
      });
    }

    this.map.addLayer({
      id: UNCLUSTERED_POINTS,
      type: "circle",
      source: CLUSTER_SRC,
      filter: ["all", ["!", ["has", "point_count"]], ["!=", ["get", "s"], "offline"]],
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 2.8, 11, 5.8],
        "circle-color": this.getPointColorExpr("unclustered"),
        "circle-opacity": this.colorMode === "fault_reason" ? 0.55 : 0.88,
        "circle-stroke-width": 0.7,
        "circle-stroke-color": pal.pointStroke,
      },
    });

    // Offline monitors double-encoded as hollow purple rings in status mode
    this.map.addLayer({
      id: OFFLINE_POINTS,
      type: "circle",
      source: CLUSTER_SRC,
      filter: ["all", ["!", ["has", "point_count"]], ["==", ["get", "s"], "offline"]],
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 2.8, 11, 5.6],
        "circle-color": this.getPointColorExpr("offline"),
        "circle-stroke-width": this.colorMode === "status" ? 1.8 : 0.8,
        "circle-stroke-color": this.colorMode === "status" ? pal.offlineStroke : pal.pointStroke,
      },
    });

    // Hovered river basin highlight (above clusters & base rivers, below active discharges)
    this.map.addLayer({
      id: RIVER_HOVER_HALO,
      type: "line",
      source: RIVER_SRC,
      filter: ["==", ["get", "bid"], this.hoveredBasinId ?? ""],
      layout: {
        "line-cap": "round",
        "line-join": "round",
      },
      paint: {
        "line-color": readCssToken("--map-hover-halo"),
        "line-opacity": 0.38,
        "line-width": ["interpolate", ["linear"], ["zoom"], 5, 8, 10, 13],
      },
    });

    this.map.addLayer({
      id: RIVER_HOVER_LINE,
      type: "line",
      source: RIVER_SRC,
      filter: ["==", ["get", "bid"], this.hoveredBasinId ?? ""],
      layout: {
        "line-cap": "round",
        "line-join": "round",
      },
      paint: {
        "line-color": readCssToken("--map-hover-line"),
        "line-opacity": 0.98,
        "line-width": ["interpolate", ["linear"], ["zoom"], 5, 3.0, 10, 5.2],
      },
    });

    this.map.addLayer({
      id: HOVER_BASIN_MOUTH,
      type: "circle",
      source: HOVER_BASIN_MOUTH_SRC,
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 6.5, 10, 9],
        "circle-color": readCssToken("--map-hover-line"),
        "circle-stroke-width": 2,
        "circle-stroke-color": readCssToken("--map-hover-stroke"),
      },
    });

    // Active discharges (or highlighted faults/sensors) are never hidden inside clusters
    this.map.addLayer({
      id: ACTIVE_POINTS,
      type: "circle",
      source: ACTIVE_SRC,
      paint: {
        "circle-radius": this.activeRadius(),
        "circle-color": this.getPointColorExpr("active"),
        "circle-opacity": [
          "match",
          ["coalesce", ["get", "_tl_state"], "discharging"],
          "off",
          0.55,
          "recent_48h",
          0.9,
          0.94,
        ],
        "circle-stroke-width": this.activeStrokeWidth(),
        "circle-stroke-color": this.activeStrokeColor(pal),
      },
    });

    this.map.addLayer({
      id: SELECTED_RING,
      type: "circle",
      source: SELECTED_SRC,
      paint: {
        "circle-radius": 12,
        "circle-color": "transparent",
        "circle-stroke-width": 2.5,
        "circle-stroke-color": pal.selectedOuter,
      },
    });

    this.bindListenersOnce();
    this.applyTransportToMap();
    this.syncRiverLayerFilter();
  }

  private syncSelectionSource(): void {
    const src = this.map.getSource(SELECTED_SRC) as maplibregl.GeoJSONSource | undefined;
    if (!src) return;
    src.setData(
      (this.selectedFeature
        ? { type: "FeatureCollection", features: [this.selectedFeature] }
        : EMPTY_FC) as unknown as GeoJSON.GeoJSON
    );
  }

  setSelection(feature: OutfallFeature | null): void {
    this.selectedFeature = feature;
    this.syncSelectionSource();
  }

  clearSelection(): void {
    this.setSelection(null);
    this.clearPathToSea();
    this.clearRainStationLink();
  }

  private buildHoverOutletFC(): GeoJSON.FeatureCollection {
    if (!this.hoveredBasinId || !this.hoveredBasinOutlet) return EMPTY_FC;
    return {
      type: "FeatureCollection",
      features: [
        {
          type: "Feature",
          geometry: { type: "Point", coordinates: this.hoveredBasinOutlet },
          properties: { bid: this.hoveredBasinId },
        },
      ],
    };
  }

  setHoveredBasin(basinId: string | null, outlet?: [number, number] | null): void {
    const nextOutlet = basinId && outlet ? outlet : null;
    const sameId = basinId === this.hoveredBasinId;
    const sameOutlet =
      nextOutlet?.[0] === this.hoveredBasinOutlet?.[0] &&
      nextOutlet?.[1] === this.hoveredBasinOutlet?.[1];
    if (sameId && sameOutlet) return;

    this.hoveredBasinId = basinId;
    this.hoveredBasinOutlet = nextOutlet;

    if (!this.map.isStyleLoaded()) return;
    const filter: maplibregl.FilterSpecification = ["==", ["get", "bid"], basinId ?? ""];
    for (const layerId of [RIVER_HOVER_HALO, RIVER_HOVER_LINE]) {
      if (this.map.getLayer(layerId)) {
        this.map.setFilter(layerId, filter);
      }
    }
    const mouthSrc = this.map.getSource(HOVER_BASIN_MOUTH_SRC) as
      | maplibregl.GeoJSONSource
      | undefined;
    mouthSrc?.setData(this.buildHoverOutletFC() as unknown as GeoJSON.GeoJSON);
  }

  setTransportData(
    rivers: RiverNetworkGeoJSON,
    timeline: TransportTimeline,
    initialState?: Partial<TransportRenderState>
  ): void {
    this.riverData = rivers;
    this.timelineData = timeline;
    if (!this.plumeFieldRequested) {
      this.plumeFieldRequested = true;
      void loadPlumeField("./data/plume_field.bin").then((field) => {
        this.plumeField = field;
        this.syncPlumeFieldLayers();
        this.applyTransportToMap();
      });
    }
    if (initialState) {
      this.transportState = { ...this.transportState, ...initialState };
    }
    this.riverByLid.clear();
    for (const f of rivers.features) {
      this.riverByLid.set(f.properties.lid, f);
    }
    const rSrc = this.map.getSource(RIVER_SRC) as maplibregl.GeoJSONSource | undefined;
    if (rSrc) {
      rSrc.setData(rivers as unknown as GeoJSON.GeoJSON);
      this.applyTransportToMap();
    }
  }

  /** Add one image source + raster layer per field window (idempotent, survives style reloads). */
  private syncPlumeFieldLayers(): void {
    const field = this.plumeField;
    if (!field || !this.map.getSource(PLUME_SRC)) return;
    const n = field.header.windows.length;
    const visible =
      this.transportState.showPlumes && this.transportState.tracerMode !== "annual_2025";
    for (let i = 0; i < n; i++) {
      const id = `${PLUME_FIELD_PREFIX}${i}`;
      if (!this.map.getSource(id)) {
        this.map.addSource(id, {
          type: "image",
          url: TRANSPARENT_PIXEL,
          coordinates: field.windowCoordinates(i),
        });
      }
      if (!this.map.getLayer(id)) {
        this.map.addLayer(
          {
            id,
            type: "raster",
            source: id,
            layout: { visibility: visible ? "visible" : "none" },
            paint: {
              "raster-resampling": "nearest",
              "raster-fade-duration": 0,
              "raster-opacity": 1,
            },
          },
          this.map.getLayer(PLUME_PUFFS) ? PLUME_PUFFS : undefined
        );
      }
    }
    this.plumeFieldLayerCount = n;
    this.plumeDrawn = new Array(n).fill("");
  }

  /** Paint the active frame of the field into each window's image source. */
  private renderPlumeField(): void {
    const field = this.plumeField;
    if (!field || this.plumeFieldLayerCount === 0) return;
    const { showPlumes, tracerMode, cumulative, frameIdx } = this.transportState;
    if (!showPlumes || tracerMode === "annual_2025") return;
    const tracer = tracerMode === "bacteria" ? "bacteria" : "persistent";
    if (tracer === "bacteria" && !field.hasBacteria) {
      // The E. coli layer is a separate file, fetched the first time it is shown.
      if (!this.plumeBacteriaRequested) {
        this.plumeBacteriaRequested = true;
        void loadPlumeBacteria(field, "./data/").then((ok) => {
          if (ok) {
            this.plumeDrawn.fill("");
            this.renderPlumeField();
          } else {
            this.plumeBacteriaRequested = false;
          }
        });
      }
      return;
    }
    const vRef = field.referenceMax(cumulative, tracer);
    const dense = field.compute(frameIdx, cumulative, tracer);
    const pal = this.readModelPalette();
    const ramp = resolveRamp([
      [0, pal.model0],
      [0.12, pal.model1],
      [0.38, pal.model2],
      [0.68, pal.model3],
      [1, pal.model4],
    ]);
    if (!this.plumeCanvas) this.plumeCanvas = document.createElement("canvas");
    const canvas = this.plumeCanvas;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    // Paint only windows in view (plus a margin) that have values; clear the rest once.
    const bounds = this.map.getBounds();
    const padLon = (bounds.getEast() - bounds.getWest()) * 0.25;
    const padLat = (bounds.getNorth() - bounds.getSouth()) * 0.25;
    const frameKey = `${frameIdx}:${cumulative ? 1 : 0}:${tracer}:${document.documentElement.dataset.theme ?? ""}`;
    field.header.windows.forEach((win, i) => {
      const src = this.map.getSource(`${PLUME_FIELD_PREFIX}${i}`) as
        | maplibregl.ImageSource
        | undefined;
      if (!src) return;
      const [[west, north], , [east, south]] = field.windowCoordinates(i);
      const inView =
        east >= bounds.getWest() - padLon &&
        west <= bounds.getEast() + padLon &&
        north >= bounds.getSouth() - padLat &&
        south <= bounds.getNorth() + padLat;
      const values = dense[i];
      let hasValue = false;
      if (inView) {
        for (let k = 0; k < values.length; k++) {
          if (values[k] > 0) {
            hasValue = true;
            break;
          }
        }
      }
      if (!inView || !hasValue) {
        // Off-screen windows keep their last image until they come into view.
        if (inView && this.plumeDrawn[i] !== "") {
          src.updateImage({ url: TRANSPARENT_PIXEL, coordinates: field.windowCoordinates(i) });
          this.plumeDrawn[i] = "";
        }
        return;
      }
      if (this.plumeDrawn[i] === frameKey) return;
      this.plumeDrawn[i] = frameKey;
      const ss = PLUME_SUPERSAMPLE;
      canvas.width = win.w * ss;
      canvas.height = win.h * ss;
      const image = ctx.createImageData(win.w * ss, win.h * ss);
      paintWindow(
        dense[i],
        win.w,
        win.h,
        vRef,
        ramp,
        image,
        Math.round(win.lon0 / field.header.dlon),
        Math.round(-win.lat1 / field.header.dlat)
      );
      ctx.putImageData(image, 0, 0);
      src.updateImage({ url: canvas.toDataURL("image/png"), coordinates: field.windowCoordinates(i) });
    });
  }

  private handlePlumeHover(e: maplibregl.MapMouseEvent): void {
    const field = this.plumeField;
    const { showPlumes, tracerMode, cumulative } = this.transportState;
    if (!field || !showPlumes || tracerMode === "annual_2025") {
      this.plumePopup?.remove();
      return;
    }
    const topHits = this.map.queryRenderedFeatures(e.point, {
      layers: [UNCLUSTERED_POINTS, OFFLINE_POINTS, ACTIVE_POINTS, RIVER_ACTIVE, RIVER_BASE].filter((id) =>
        Boolean(this.map.getLayer(id))
      ),
    });
    const value = topHits.length > 0 ? null : field.valueAt(e.lngLat.lng, e.lngLat.lat);
    if (value === null) {
      this.plumePopup?.remove();
      return;
    }
    const modeLabel = tracerMode === "bacteria" ? "E. coli (24 h)" : "Persistent";
    const windowLabel = cumulative ? "cumulative 72 h" : "hourly";
    const tierLabel = FORCING_TIER_LABELS[field.header.forcing_tier] ?? field.header.forcing_tier;
    if (!this.plumePopup) {
      this.plumePopup = new maplibregl.Popup({
        closeButton: false,
        closeOnClick: false,
        className: "plume-popup",
        offset: 10,
      });
    }
    this.plumePopup
      .setLngLat(e.lngLat)
      .setHTML(
        `<span class="tier-tag">Model estimate</span>` +
          `<div class="plume-popup-title">Coastal plume</div>` +
          `<div class="plume-popup-meta">${formatPlumeValue(value)} relative CSO-hour index per 100 m cell (${modeLabel}, ${windowLabel})</div>` +
          `<div class="plume-popup-meta">Currents: ${tierLabel}</div>`
      )
      .addTo(this.map);
  }

  setTransportState(next: Partial<TransportRenderState>): void {
    this.transportState = { ...this.transportState, ...next };
    this.applyTransportToMap();
  }

  private syncRiverLayerFilter(): void {
    if (!this.map.getLayer(RIVER_BASE) && !this.map.getLayer(RIVER_ACTIVE)) return;
    const cs = this.lastCoastalScope;
    let filter: maplibregl.FilterSpecification | null = null;
    if (cs.enabled && cs.mode !== "direct") {
      const clauses: maplibregl.FilterSpecification[] = [
        ["has", "dmk"],
        ["<=", ["get", "dmk"], cs.mouthMaxKm],
      ];
      if (cs.mode === "upstream_hours") {
        clauses.push(["<=", ["coalesce", ["get", "th"], 9999], cs.maxHours]);
      } else if (cs.mode === "upstream_km") {
        clauses.push(["<=", ["coalesce", ["get", "dk"], 9999], cs.maxKm]);
      }
      filter = ["all", ...clauses] as maplibregl.FilterSpecification;
    }
    for (const layerId of [RIVER_BASE, RIVER_ACTIVE]) {
      if (this.map.getLayer(layerId)) {
        this.map.setFilter(layerId, filter);
      }
    }
  }

  private applyTransportToMap(): void {
    // Do not gate on isStyleLoaded(): MapLibre returns false immediately after rSrc.setData()
    // marks the river source in _updatedSources, which would skip populating PLUME_SRC on load.
    if (!this.map.getSource(RIVER_SRC)) return;
    const { showRivers, showPlumes, showPuffRings, tracerMode, cumulative, frameIdx } =
      this.transportState;

    if (this.map.getLayer(RIVER_BASE)) {
      this.map.setLayoutProperty(RIVER_BASE, "visibility", showRivers ? "visible" : "none");
    }
    if (this.map.getLayer(RIVER_ACTIVE)) {
      this.map.setLayoutProperty(RIVER_ACTIVE, "visibility", showRivers ? "visible" : "none");
    }
    const fieldVisible = showPlumes && tracerMode !== "annual_2025";
    for (let i = 0; i < this.plumeFieldLayerCount; i++) {
      const id = `${PLUME_FIELD_PREFIX}${i}`;
      if (this.map.getLayer(id)) {
        this.map.setLayoutProperty(id, "visibility", fieldVisible ? "visible" : "none");
      }
    }
    if (this.map.getLayer(PLUME_PUFFS)) {
      this.map.setLayoutProperty(
        PLUME_PUFFS,
        "visibility",
        showPlumes && showPuffRings && tracerMode !== "annual_2025" ? "visible" : "none"
      );
    }

    // Clear previous active river feature states
    for (const fid of this.activeFeatureIds) {
      this.map.setFeatureState({ source: RIVER_SRC, id: fid }, { norm: 0 });
    }
    this.activeFeatureIds = [];

    if (showRivers && this.riverData) {
      if (tracerMode === "annual_2025") {
        const nextIds: number[] = [];
        for (const f of this.riverData.features) {
          const ah = f.properties.ah ?? 0;
          if (ah > 0) {
            const norm = Math.min(1, Math.log10(1 + ah) / 4.2);
            this.map.setFeatureState({ source: RIVER_SRC, id: f.id }, { norm });
            nextIds.push(f.id);
          }
        }
        this.activeFeatureIds = nextIds;
      } else if (this.timelineData) {
        const frames = this.timelineData.reach_frames;
        const idx = Math.max(0, Math.min(frames.length - 1, frameIdx));
        const frame = frames[idx] ?? [];
        const nextIds: number[] = [];
        for (const [fid, bact, pers, nSpillers, cumPers] of frame) {
          let raw = 0;
          let scale = 1;
          if (tracerMode === "spill_count") {
            raw = nSpillers;
            scale = 5;
          } else if (tracerMode === "bacteria") {
            raw = cumulative ? cumPers * 0.6 : bact;
            scale = cumulative ? 18 : 2.5;
          } else {
            raw = cumulative ? cumPers : pers;
            scale = cumulative ? 25 : 3.0;
          }
          const norm = Math.min(1, raw / scale);
          if (norm > 0.01) {
            this.map.setFeatureState({ source: RIVER_SRC, id: fid }, { norm });
            nextIds.push(fid);
          }
        }
        this.activeFeatureIds = nextIds;
      }
    }

    // Update synchronised 72h rainfall grid if enabled
    this.syncTimelineRainFrame();

    // Update animated CSO discharging status for active timeline frame
    this.syncTimelineOutfalls();

    // Coastal plume: water-masked field for the active frame, plus sampled particles
    this.renderPlumeField();
    const pSrc = this.map.getSource(PLUME_SRC) as maplibregl.GeoJSONSource | undefined;
    if (pSrc && this.timelineData) {
      const wantParticles = showPlumes && showPuffRings && tracerMode !== "annual_2025";
      if (wantParticles && !this.plumeParticles && !this.plumeParticlesRequested) {
        // Particles are a separate file, fetched the first time the layer is switched on.
        this.plumeParticlesRequested = true;
        void loadPlumeParticles("./data/plume_particles.bin").then((frames) => {
          this.plumeParticles = frames;
          if (!frames) this.plumeParticlesRequested = false;
          else this.applyTransportToMap();
        });
      }
      const pFrames = this.plumeParticles ?? [];
      const features: GeoJSON.Feature[] = [];
      if (wantParticles && pFrames.length) {
        const idx = Math.max(0, Math.min(pFrames.length - 1, frameIdx));
        for (const [lon, lat, rm] of pFrames[idx] ?? []) {
          features.push({
            type: "Feature",
            geometry: { type: "Point", coordinates: [lon, lat] },
            properties: { rm },
          });
        }
      }
      pSrc.setData({ type: "FeatureCollection", features } as GeoJSON.GeoJSON);
    }
  }

  traceOutfallToSea(startLinkId: string | null | undefined, fly = true): number {
    if (!startLinkId || this.riverByLid.size === 0) {
      this.clearPathToSea();
      return 0;
    }
    const coords: [number, number][] = [];
    // Consecutive reaches of the same kind share one line, so dashes run on without breaks.
    const runs: Array<{ tidal: boolean; coords: [number, number][] }> = [];
    const seen = new Set<string>();
    let curLid: string | null | undefined = startLinkId;
    let steps = 0;

    while (curLid && !seen.has(curLid) && steps < 4000) {
      seen.add(curLid);
      steps++;
      const feat = this.riverByLid.get(curLid);
      if (!feat) break;
      const tidal = feat.properties.f === "tidalRiver";
      let run = runs[runs.length - 1];
      if (!run || run.tidal !== tidal) {
        run = { tidal, coords: coords.length ? [coords[coords.length - 1]] : [] };
        runs.push(run);
      }
      for (const pt of feat.geometry.coordinates) {
        const prev = coords[coords.length - 1];
        if (prev && prev[0] === pt[0] && prev[1] === pt[1]) continue;
        coords.push(pt);
        run.coords.push(pt);
      }
      curLid = feat.properties.nxt;
    }

    const features: GeoJSON.Feature[] = [];
    if (coords.length >= 2) {
      for (const run of runs) {
        if (run.coords.length < 2) continue;
        features.push({
          type: "Feature",
          geometry: { type: "LineString", coordinates: run.coords },
          properties: { tidal: run.tidal },
        });
      }
      features.push({
        type: "Feature",
        geometry: { type: "Point", coordinates: coords[coords.length - 1] },
        properties: {},
      });
    }
    this.pathToSeaFC = { type: "FeatureCollection", features };
    this.syncPathKey();
    const src = this.map.getSource(PATH_SRC) as maplibregl.GeoJSONSource | undefined;
    src?.setData(this.pathToSeaFC as unknown as GeoJSON.GeoJSON);

    if (fly && coords.length >= 2) {
      const bounds = new maplibregl.LngLatBounds();
      for (const pt of coords) bounds.extend(pt);
      this.map.fitBounds(bounds, { padding: 64, maxZoom: 11.5, duration: this.motionDuration(650) });
    }
    return coords.length;
  }

  /** Whether a path from a monitor or reach to its river mouth is drawn. */
  hasPathToSea(): boolean {
    return this.pathToSeaFC.features.length > 0;
  }

  private syncPathKey(): void {
    document.getElementById("legend-path-group")?.classList.toggle("hidden", !this.hasPathToSea());
  }

  clearPathToSea(): void {
    this.pathToSeaFC = { type: "FeatureCollection", features: [] };
    this.syncPathKey();
    const src = this.map.getSource(PATH_SRC) as maplibregl.GeoJSONSource | undefined;
    src?.setData(this.pathToSeaFC as unknown as GeoJSON.GeoJSON);
  }

  flyToPoint(lon: number, lat: number, zoom = 10.2): void {
    this.map.flyTo({ center: [lon, lat], zoom, duration: this.motionDuration(600) });
  }

  setOnSelectProtectedWater(cb: (props: ProtectedWaterProps) => void): void {
    this.onSelectProtectedWater = cb;
  }

  setProtectedWatersData(fc: ProtectedWatersGeoJSON): void {
    this.protectedWatersData = fc;
    const src = this.map.getSource(PROTECTED_WATERS_SRC) as maplibregl.GeoJSONSource | undefined;
    src?.setData(fc as unknown as GeoJSON.GeoJSON);
  }

  setShowProtectedWaters(visible: boolean): void {
    this.showProtectedWaters = visible;
    // Not gated on isStyleLoaded(), for the reason given in setColorMode().
    if (this.map.getLayer(PROTECTED_WATERS_LAYER)) {
      this.map.setLayoutProperty(
        PROTECTED_WATERS_LAYER,
        "visibility",
        visible ? "visible" : "none"
      );
    }
  }

  setSearchPin(lat: number, lon: number, label: string): void {
    this.searchPinFC = {
      type: "FeatureCollection",
      features: [
        {
          type: "Feature",
          geometry: { type: "Point", coordinates: [lon, lat] },
          properties: { label },
        },
      ],
    };
    const src = this.map.getSource(SEARCH_PIN_SRC) as maplibregl.GeoJSONSource | undefined;
    src?.setData(this.searchPinFC as unknown as GeoJSON.GeoJSON);
  }

  clearSearchPin(): void {
    this.searchPinFC = EMPTY_FC;
    const src = this.map.getSource(SEARCH_PIN_SRC) as maplibregl.GeoJSONSource | undefined;
    src?.setData(EMPTY_FC as unknown as GeoJSON.GeoJSON);
  }

  getOutfallCoords(uid: string): [number, number] | null {
    const feat = this.byUid.get(uid);
    return feat ? feat.geometry.coordinates : null;
  }

  setRainStationLink(
    outfallLon: number,
    outfallLat: number,
    stationLon: number,
    stationLat: number,
    label: string
  ): void {
    this.rainStationLinkFC = {
      type: "FeatureCollection",
      features: [
        {
          type: "Feature",
          geometry: {
            type: "LineString",
            coordinates: [
              [outfallLon, outfallLat],
              [stationLon, stationLat],
            ],
          },
          properties: { label },
        },
        {
          type: "Feature",
          geometry: { type: "Point", coordinates: [stationLon, stationLat] },
          properties: { label },
        },
      ],
    };
    const src = this.map.getSource(RAIN_STATION_LINK_SRC) as maplibregl.GeoJSONSource | undefined;
    src?.setData(this.rainStationLinkFC as unknown as GeoJSON.GeoJSON);
  }

  clearRainStationLink(): void {
    this.rainStationLinkFC = EMPTY_FC;
    const src = this.map.getSource(RAIN_STATION_LINK_SRC) as maplibregl.GeoJSONSource | undefined;
    src?.setData(EMPTY_FC as unknown as GeoJSON.GeoJSON);
  }

  setRainfallTimelineData(data: RainfallTimeline): void {
    this.rainfallTimelineData = data;
    this.syncTimelineRainFrame();
  }

  setShowTimelineRain(visible: boolean): void {
    this.showTimelineRain = visible;
    if (!visible) {
      const src = this.map.getSource(TIMELINE_RAIN_SRC) as
        | maplibregl.GeoJSONSource
        | undefined;
      src?.setData(EMPTY_FC as unknown as GeoJSON.GeoJSON);
    }
    // Not gated on isStyleLoaded(), for the reason given in setColorMode().
    if (this.map.getLayer(TIMELINE_RAIN_FILL)) {
      this.map.setLayoutProperty(
        TIMELINE_RAIN_FILL,
        "visibility",
        visible ? "visible" : "none"
      );
    }
    if (visible) {
      this.syncTimelineRainFrame();
    }
  }

  private syncTimelineOutfalls(): void {
    const src = this.map.getSource(ACTIVE_SRC) as maplibregl.GeoJSONSource | undefined;
    if (!src) return;
    const { tracerMode, frameIdx } = this.transportState;
    const uids = this.timelineData?.outfall_uids;
    const frames = this.timelineData?.outfall_frames;
    const recentFrames = this.timelineData?.outfall_recent_frames;
    const canAnimate =
      this.colorMode === "status" &&
      tracerMode !== "annual_2025" &&
      Boolean(uids && frames && frames.length > 0);
    const idx = canAnimate && frames ? Math.max(0, Math.min(frames.length - 1, frameIdx)) : -1;
    const useLiveSnapshot = !canAnimate || !frames || idx === frames.length - 1;
    const nextHistorical = !useLiveSnapshot;
    const nextKey = useLiveSnapshot
      ? `live:${this.colorMode}:${this.lastFiltered.length}`
      : `tl:${idx}:${this.lastFiltered.length}`;
    if (nextKey === this.lastOutfallFrameKey && nextHistorical === this.isTimelineHistorical) return;
    this.lastOutfallFrameKey = nextKey;

    if (nextHistorical !== this.isTimelineHistorical) {
      this.isTimelineHistorical = nextHistorical;
      if (this.map.getLayer(UNCLUSTERED_POINTS)) {
        this.map.setPaintProperty(
          UNCLUSTERED_POINTS,
          "circle-color",
          this.getPointColorExpr("unclustered")
        );
      }
    }

    if (useLiveSnapshot || !uids || !frames) {
      const { active } = this.splitFeatures(this.lastFiltered);
      src.setData(active as unknown as GeoJSON.GeoJSON);
      return;
    }

    const activeSet = new Set<string>();
    for (const uIdx of frames[idx] ?? []) {
      const uid = uids[uIdx];
      if (uid) activeSet.add(uid);
    }
    const recentSet = new Set<string>();
    for (const uIdx of recentFrames?.[idx] ?? []) {
      const uid = uids[uIdx];
      if (uid && !activeSet.has(uid)) recentSet.add(uid);
    }
    const offOut: GeoJSON.Feature[] = [];
    const recentOut: GeoJSON.Feature[] = [];
    const activeOut: GeoJSON.Feature[] = [];
    for (const f of this.lastFiltered) {
      const uid = f.properties.u;
      if (activeSet.has(uid)) {
        activeOut.push({
          type: "Feature",
          geometry: f.geometry,
          properties: { ...f.properties, _tl_state: "discharging" },
        });
      } else if (recentSet.has(uid)) {
        recentOut.push({
          type: "Feature",
          geometry: f.geometry,
          properties: { ...f.properties, _tl_state: "recent_48h" },
        });
      } else if (f.properties.s === "discharging") {
        // Live-snapshot red dot that was neither discharging nor recent at this historical hour
        offOut.push({
          type: "Feature",
          geometry: f.geometry,
          properties: { ...f.properties, _tl_state: "off" },
        });
      }
    }
    src.setData({
      type: "FeatureCollection",
      features: [...offOut, ...recentOut, ...activeOut],
    } as unknown as GeoJSON.GeoJSON);
  }

  private syncTimelineRainFrame(): void {
    const src = this.map.getSource(TIMELINE_RAIN_SRC) as maplibregl.GeoJSONSource | undefined;
    if (!src) return;
    if (!this.showTimelineRain || !this.rainfallTimelineData) {
      src.setData(EMPTY_FC as unknown as GeoJSON.GeoJSON);
      return;
    }
    const frames = this.rainfallTimelineData.frames;
    if (!frames.length) {
      src.setData(EMPTY_FC as unknown as GeoJSON.GeoJSON);
      return;
    }
    const idx = Math.max(0, Math.min(frames.length - 1, this.transportState.frameIdx));
    const half = (this.rainfallTimelineData.cell_size_deg || 1.0) / 2;
    const features: GeoJSON.Feature[] = [];
    for (const [cellIdx, mm] of frames[idx] ?? []) {
      const cell = this.rainfallTimelineData.cells[cellIdx];
      if (!cell) continue;
      const [lat, lon] = cell;
      features.push({
        type: "Feature",
        geometry: {
          type: "Polygon",
          coordinates: [
            [
              [lon - half, lat - half],
              [lon + half, lat - half],
              [lon + half, lat + half],
              [lon - half, lat + half],
              [lon - half, lat - half],
            ],
          ],
        },
        properties: { mm },
      });
    }
    src.setData({ type: "FeatureCollection", features } as unknown as GeoJSON.GeoJSON);
  }

  /**
   * Keep an outfall visible above a bottom overlay such as the mobile sheet.
   * Sets bottom camera padding so later moves respect the sheet; pass 0 to clear.
   */
  /** Monitors that pass the current filters, for export. */
  getFilteredFeatures(): OutfallFeature[] {
    return this.lastFiltered;
  }

  keepPointAboveInset(uid: string | null, insetPx: number): void {
    const bottom = Math.max(0, Math.round(insetPx));
    const padding = { top: 0, right: 0, left: 0, bottom };
    const feat = uid ? this.byUid.get(uid) : undefined;
    if (!feat || bottom === 0) {
      if (this.map.getPadding().bottom !== bottom) {
        this.map.easeTo({ padding, duration: this.motionDuration(250) });
      }
      return;
    }
    const coords = feat.geometry.coordinates as [number, number];
    const pt = this.map.project(coords);
    const h = this.map.getContainer().clientHeight;
    const margin = 32;
    // A camera move in flight (deep link, search, focusOutfall) is replaced by
    // this ease, so always recentre then; otherwise only when the sheet hides it.
    const hidden = this.map.isMoving() || pt.y > h - bottom - margin || pt.y < margin;
    const zoom = this.flightZoom;
    this.map.easeTo({
      padding,
      ...(hidden ? { center: coords } : {}),
      ...(zoom !== null ? { zoom } : {}),
      duration: this.motionDuration(300),
    });
  }

  focusOutfall(uid: string, fly = true): OutfallFeature | null {
    const feat = this.byUid.get(uid) ?? null;
    if (!feat) return null;
    this.setSelection(feat);
    if (fly) {
      const zoom = Math.max(this.map.getZoom(), 11.5);
      this.map.flyTo({ center: feat.geometry.coordinates, zoom, duration: this.motionDuration(650) });
      if (this.map.isMoving()) {
        this.flightZoom = zoom;
        void this.map.once("moveend", () => (this.flightZoom = null));
      }
    }
    this.onSelect(feat.properties);
    return feat;
  }

  zoomToOutfall(uid: string): void {
    const feat = this.byUid.get(uid);
    if (!feat) return;
    this.map.flyTo({
      center: feat.geometry.coordinates,
      zoom: Math.max(this.map.getZoom(), 12.5),
      duration: this.motionDuration(500),
    });
  }

  hasReach(lid: string | null | undefined): boolean {
    return Boolean(lid && this.riverByLid.has(lid));
  }

  focusReach(lid: string, fly = true): RiverReachFeature | null {
    const feat = this.riverByLid.get(lid) ?? null;
    if (!feat) return null;
    this.setSelection(null);
    this.onSelectReach?.(feat.properties);
    if (fly && feat.geometry.coordinates.length > 0) {
      const bounds = new maplibregl.LngLatBounds();
      for (const pt of feat.geometry.coordinates) bounds.extend(pt);
      this.map.fitBounds(bounds, { padding: 64, maxZoom: 12, duration: this.motionDuration(600) });
    }
    return feat;
  }

  zoomToReach(lid: string): void {
    const feat = this.riverByLid.get(lid);
    if (!feat || feat.geometry.coordinates.length === 0) return;
    const bounds = new maplibregl.LngLatBounds();
    for (const pt of feat.geometry.coordinates) bounds.extend(pt);
    this.map.fitBounds(bounds, { padding: 64, maxZoom: 12.5, duration: this.motionDuration(500) });
  }

  setData(geojson: OutfallGeoJSON): void {
    this.fullData = geojson;
    this.lastFiltered = geojson.features;
    this.byUid.clear();
    for (const f of geojson.features) {
      this.byUid.set(f.properties.u, f);
    }

    if (this.map.isStyleLoaded()) {
      this.renderLayers();
    } else {
      this.map.once("load", () => this.renderLayers());
    }
  }

  applyFilters(criteria: FilterCriteria, fitCompany = false): FilterResult {
    const byStatus: Record<DisplayState, number> = {
      discharging: 0,
      recent_48h: 0,
      not_discharging: 0,
      offline: 0,
    };
    if (!this.fullData) {
      return {
        total: 0,
        discharging: 0,
        recent_48h: 0,
        not_discharging: 0,
        offline: 0,
        directCoastal: 0,
        indirectCoastal: 0,
        byStatus,
      };
    }
    this.lastCoastalScope = { ...criteria.coastalScope };
    const q = criteria.query.trim().toLowerCase();
    const cs = criteria.coastalScope;

    let directCoastal = 0;
    let indirectCoastal = 0;

    const matched = this.fullData.features.filter((f) => {
      const p = f.properties;
      if (criteria.company !== "all" && p.c !== criteria.company) return false;
      if (
        criteria.receptorClass !== "all" &&
        (p.rc ?? "unknown") !== criteria.receptorClass
      ) {
        return false;
      }
      if (criteria.dryDayOnly && p.wc !== "dry_day") return false;
      const isDirect = Boolean(p.bw || p.sf);
      let isIndirect = false;
      if (cs.enabled && !isDirect && cs.mode !== "direct") {
        const mouthOk = p.dmk !== undefined && p.dmk !== null && p.dmk <= cs.mouthMaxKm;
        if (mouthOk) {
          if (cs.mode === "upstream_hours") {
            isIndirect = (p.th ?? 9999) <= cs.maxHours;
          } else if (cs.mode === "upstream_km") {
            isIndirect = (p.rk ?? 9999) <= cs.maxKm;
          } else {
            isIndirect = true;
          }
        }
      }
      if (cs.enabled && !isDirect && !isIndirect) return false;
      if (criteria.highSpillerOnly && (p.es ?? 0) < 40) return false;
      if (criteria.faultReason !== "all" && (p.fr ?? "none") !== criteria.faultReason) {
        return false;
      }
      if (criteria.vintageCohort !== "all" && (p.cc ?? "unknown") !== criteria.vintageCohort) {
        return false;
      }
      if (q) {
        const hay = `${p.id} ${p.n} ${p.w} ${p.p ?? ""} ${p.co ?? ""} ${p.bw ?? ""} ${p.dbw ?? ""} ${p.rn ?? ""} ${p.frt ?? ""} ${p.st ?? ""} ${p.cl ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      byStatus[p.s]++;
      if (!criteria.statuses.has(p.s)) return false;
      if (isDirect) directCoastal++;
      else if (isIndirect) indirectCoastal++;
      return true;
    });

    this.lastFiltered = matched;
    this.lastOutfallFrameKey = "";
    this.syncRiverLayerFilter();

    if (this.map.getSource(CLUSTER_SRC)) {
      const { clustered } = this.splitFeatures(matched);
      (this.map.getSource(CLUSTER_SRC) as maplibregl.GeoJSONSource).setData(
        clustered as unknown as GeoJSON.GeoJSON
      );
      this.syncTimelineOutfalls();
    }

    if (fitCompany) {
      if (criteria.company === "all") {
        this.resetView();
      } else if (matched.length > 0) {
        const bounds = new maplibregl.LngLatBounds();
        for (const f of matched) {
          bounds.extend(f.geometry.coordinates);
        }
        this.map.fitBounds(bounds, { padding: 48, maxZoom: 10, duration: this.motionDuration(600) });
      }
    }

    let discharging = 0;
    let recent_48h = 0;
    let not_discharging = 0;
    let offline = 0;
    for (const f of matched) {
      const s = f.properties.s;
      if (s === "discharging") discharging++;
      else if (s === "recent_48h") recent_48h++;
      else if (s === "not_discharging") not_discharging++;
      else if (s === "offline") offline++;
    }

    return {
      total: matched.length,
      discharging,
      recent_48h,
      not_discharging,
      offline,
      directCoastal,
      indirectCoastal,
      byStatus,
    };
  }
}
