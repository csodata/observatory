import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type {
  CoastalScopeConfig,
  DisplayState,
  OutfallFeature,
  OutfallGeoJSON,
  OutfallProps,
  ResolvedTheme,
  RiverNetworkGeoJSON,
  RiverReachFeature,
  RiverReachProps,
  TracerMode,
  TransportTimeline,
} from "./types";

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
const PATH_MOUTH = "path-to-sea-mouth";
const PLUME_HEAT = "coastal-plumes-heat";
const PLUME_PUFFS = "coastal-plumes-puffs";

export interface FilterCriteria {
  company: string;
  receptorClass: string;
  statuses: Set<DisplayState>;
  query: string;
  dryDayOnly: boolean;
  coastalScope: CoastalScopeConfig;
  highSpillerOnly: boolean;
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

const PALETTES: Record<ResolvedTheme, MapPalette> = {
  dark: {
    clusterFill: "#1e3a5f",
    clusterStroke: "#38bdf8",
    clusterText: "#e6edf7",
    pointStroke: "#0b1220",
    activeStroke: "#fee2e2",
    offlineFill: "#0b1220",
    offlineStroke: "#a855f7",
    selectedOuter: "#38bdf8",
    selectedInner: "#ffffff",
  },
  light: {
    clusterFill: "#1d4ed8",
    clusterStroke: "#ffffff",
    clusterText: "#ffffff",
    pointStroke: "#ffffff",
    activeStroke: "#7f1d1d",
    offlineFill: "#ffffff",
    offlineStroke: "#7e22ce",
    selectedOuter: "#0284c7",
    selectedInner: "#0f172a",
  },
};

const EMPTY_FC: OutfallGeoJSON = { type: "FeatureCollection", features: [] };

export class ObservatoryMap {
  private map: maplibregl.Map;
  private theme: ResolvedTheme;
  private fullData: OutfallGeoJSON | null = null;
  private lastFiltered: OutfallFeature[] = [];
  private byUid = new Map<string, OutfallFeature>();
  private selectedFeature: OutfallFeature | null = null;
  private onSelect: (props: OutfallProps) => void;
  private onSelectReach?: (props: RiverReachProps) => void;
  private hasGlyphs = true;
  private listenersBound = false;
  private fallbackApplied = false;
  private clusterEnabled = true;
  private clusterRadius = 42;
  private clusterMaxZoom = 9;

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

  constructor(
    containerId: string,
    onSelect: (props: OutfallProps) => void,
    initialTheme: ResolvedTheme = "dark",
    initialCooperativeGestures = false,
    onSelectReach?: (props: RiverReachProps) => void
  ) {
    this.onSelect = onSelect;
    this.onSelectReach = onSelectReach;
    this.theme = initialTheme;

    this.map = new maplibregl.Map({
      container: containerId,
      style: this.buildStyle(initialTheme),
      center: [-2.2, 53.8],
      zoom: 5.3,
      cooperativeGestures: true,
    });
    if (!initialCooperativeGestures) {
      this.map.cooperativeGestures.disable();
    }
    this.map.addControl(new maplibregl.NavigationControl(), "top-left");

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

  setCooperativeGestures(enabled: boolean): void {
    if (enabled) {
      this.map.cooperativeGestures.enable();
    } else {
      this.map.cooperativeGestures.disable();
    }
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

  resize(): void {
    this.map.resize();
  }

  resetView(): void {
    this.map.flyTo({ center: [-2.2, 53.8], zoom: 5.3, duration: 550 });
  }

  private splitFeatures(features: OutfallFeature[]): {
    clustered: OutfallGeoJSON;
    active: OutfallGeoJSON;
  } {
    const nonActive: OutfallFeature[] = [];
    const active: OutfallFeature[] = [];
    for (const f of features) {
      if (f.properties.s === "discharging") {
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
        duration: 450,
      });
    });

    for (const layerId of [UNCLUSTERED_POINTS, OFFLINE_POINTS, ACTIVE_POINTS]) {
      this.map.on("click", layerId, (e) => {
        const feat = e.features?.[0];
        if (feat?.properties) {
          const props = feat.properties as unknown as OutfallProps;
          const stored = this.byUid.get(props.u) ?? (feat as unknown as OutfallFeature);
          this.setSelection(stored);
          this.onSelect(stored.properties);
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
  }

  private renderLayers(): void {
    if (!this.fullData) return;
    const { clustered, active } = this.splitFeatures(this.lastFiltered);
    const pal = PALETTES[this.theme];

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

    this.map.addLayer({
      id: PLUME_HEAT,
      type: "heatmap",
      source: PLUME_SRC,
      layout: { visibility: this.transportState.showPlumes ? "visible" : "none" },
      paint: {
        "heatmap-weight": ["interpolate", ["linear"], ["get", "w"], 0, 0, 0.5, 0.45, 3, 1],
        "heatmap-intensity": ["interpolate", ["linear"], ["zoom"], 5, 0.9, 11, 2.2],
        "heatmap-radius": ["interpolate", ["linear"], ["zoom"], 5, 14, 9, 28, 12, 46],
        "heatmap-opacity": 0.72,
        "heatmap-color": [
          "interpolate",
          ["linear"],
          ["heatmap-density"],
          0,
          "rgba(14,165,233,0)",
          0.18,
          "rgba(56,189,248,0.45)",
          0.42,
          "rgba(245,158,11,0.68)",
          0.72,
          "rgba(239,68,68,0.82)",
          1.0,
          "rgba(217,70,239,0.92)",
        ],
      },
    });

    this.map.addLayer({
      id: PLUME_PUFFS,
      type: "circle",
      source: PLUME_SRC,
      layout: { visibility: this.transportState.showPuffRings ? "visible" : "none" },
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 3, 10, 10, 13, 18],
        "circle-color": "transparent",
        "circle-stroke-width": 1.4,
        "circle-stroke-opacity": 0.75,
        "circle-stroke-color": ["match", ["get", "rm"], 1, "#38bdf8", "#f59e0b"],
      },
    });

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
        "line-color": this.theme === "dark" ? "#38bdf8" : "#0284c7",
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
          "rgba(56,189,248,0)",
          0.05,
          "#38bdf8",
          0.25,
          "#f59e0b",
          0.6,
          "#ef4444",
          1.0,
          "#e879f9",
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
      filter: ["==", ["geometry-type"], "LineString"],
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": "#22d3ee",
        "line-width": 4.5,
        "line-opacity": 0.95,
      },
    });

    this.map.addLayer({
      id: PATH_MOUTH,
      type: "circle",
      source: PATH_SRC,
      filter: ["==", ["geometry-type"], "Point"],
      paint: {
        "circle-radius": 7,
        "circle-color": "#22d3ee",
        "circle-stroke-width": 2,
        "circle-stroke-color": "#ffffff",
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
        "circle-color": [
          "match",
          ["get", "s"],
          "recent_48h",
          "#f59e0b",
          "#14b8a6",
        ],
        "circle-opacity": 0.88,
        "circle-stroke-width": 0.7,
        "circle-stroke-color": pal.pointStroke,
      },
    });

    // Offline monitors double-encoded as hollow purple rings
    this.map.addLayer({
      id: OFFLINE_POINTS,
      type: "circle",
      source: CLUSTER_SRC,
      filter: ["all", ["!", ["has", "point_count"]], ["==", ["get", "s"], "offline"]],
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 2.8, 11, 5.6],
        "circle-color": pal.offlineFill,
        "circle-stroke-width": 1.8,
        "circle-stroke-color": pal.offlineStroke,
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
        "line-color": this.theme === "dark" ? "#fde047" : "#f59e0b",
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
        "line-color": this.theme === "dark" ? "#fef08a" : "#d97706",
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
        "circle-color": this.theme === "dark" ? "#fef08a" : "#d97706",
        "circle-stroke-width": 2,
        "circle-stroke-color": this.theme === "dark" ? "#0b1220" : "#ffffff",
      },
    });

    // Active discharges are never hidden inside clusters
    this.map.addLayer({
      id: ACTIVE_POINTS,
      type: "circle",
      source: ACTIVE_SRC,
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 4.6, 11, 8.6],
        "circle-color": "#ef4444",
        "circle-opacity": 0.94,
        "circle-stroke-width": 1.5,
        "circle-stroke-color": pal.activeStroke,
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

  setTransportData(rivers: RiverNetworkGeoJSON, timeline: TransportTimeline): void {
    this.riverData = rivers;
    this.timelineData = timeline;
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

  setTransportState(next: Partial<TransportRenderState>): void {
    this.transportState = { ...this.transportState, ...next };
    this.applyTransportToMap();
  }

  private syncRiverLayerFilter(): void {
    if (!this.map.isStyleLoaded()) return;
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
    if (!this.map.isStyleLoaded() || !this.map.getSource(RIVER_SRC)) return;
    const { showRivers, showPlumes, showPuffRings, tracerMode, cumulative, frameIdx } =
      this.transportState;

    if (this.map.getLayer(RIVER_BASE)) {
      this.map.setLayoutProperty(RIVER_BASE, "visibility", showRivers ? "visible" : "none");
    }
    if (this.map.getLayer(RIVER_ACTIVE)) {
      this.map.setLayoutProperty(RIVER_ACTIVE, "visibility", showRivers ? "visible" : "none");
    }
    if (this.map.getLayer(PLUME_HEAT)) {
      this.map.setLayoutProperty(PLUME_HEAT, "visibility", showPlumes ? "visible" : "none");
    }
    if (this.map.getLayer(PLUME_PUFFS)) {
      this.map.setLayoutProperty(
        PLUME_PUFFS,
        "visibility",
        showPlumes && showPuffRings ? "visible" : "none"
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

    // Update coastal plume GeoJSON for active frame
    const pSrc = this.map.getSource(PLUME_SRC) as maplibregl.GeoJSONSource | undefined;
    if (pSrc && this.timelineData && showPlumes) {
      const pFrames = this.timelineData.puff_frames;
      const idx = Math.max(0, Math.min(pFrames.length - 1, frameIdx));
      const puffs = pFrames[idx] ?? [];
      const features: GeoJSON.Feature[] = [];
      for (const [lon, lat, _sigma, bact, pers, isRm] of puffs) {
        const w = tracerMode === "bacteria" ? bact : pers;
        if (w < 0.01) continue;
        features.push({
          type: "Feature",
          geometry: { type: "Point", coordinates: [lon, lat] },
          properties: { w, rm: isRm },
        });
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
    const seen = new Set<string>();
    let curLid: string | null | undefined = startLinkId;
    let steps = 0;

    while (curLid && !seen.has(curLid) && steps < 4000) {
      seen.add(curLid);
      steps++;
      const feat = this.riverByLid.get(curLid);
      if (!feat) break;
      const pts = feat.geometry.coordinates;
      for (let i = 0; i < pts.length; i++) {
        if (coords.length > 0 && i === 0) {
          const prev = coords[coords.length - 1];
          if (prev[0] === pts[0][0] && prev[1] === pts[0][1]) continue;
        }
        coords.push(pts[i]);
      }
      curLid = feat.properties.nxt;
    }

    const features: GeoJSON.Feature[] = [];
    if (coords.length >= 2) {
      features.push({
        type: "Feature",
        geometry: { type: "LineString", coordinates: coords },
        properties: {},
      });
      const mouth = coords[coords.length - 1];
      features.push({
        type: "Feature",
        geometry: { type: "Point", coordinates: mouth },
        properties: {},
      });
    }
    this.pathToSeaFC = { type: "FeatureCollection", features };
    const src = this.map.getSource(PATH_SRC) as maplibregl.GeoJSONSource | undefined;
    src?.setData(this.pathToSeaFC as unknown as GeoJSON.GeoJSON);

    if (fly && coords.length >= 2) {
      const bounds = new maplibregl.LngLatBounds();
      for (const pt of coords) bounds.extend(pt);
      this.map.fitBounds(bounds, { padding: 64, maxZoom: 11.5, duration: 650 });
    }
    return coords.length;
  }

  clearPathToSea(): void {
    this.pathToSeaFC = { type: "FeatureCollection", features: [] };
    const src = this.map.getSource(PATH_SRC) as maplibregl.GeoJSONSource | undefined;
    src?.setData(this.pathToSeaFC as unknown as GeoJSON.GeoJSON);
  }

  flyToPoint(lon: number, lat: number, zoom = 10.2): void {
    this.map.flyTo({ center: [lon, lat], zoom, duration: 600 });
  }

  focusOutfall(uid: string): OutfallFeature | null {
    const feat = this.byUid.get(uid) ?? null;
    if (!feat) return null;
    this.setSelection(feat);
    this.map.flyTo({
      center: feat.geometry.coordinates,
      zoom: Math.max(this.map.getZoom(), 11.5),
      duration: 650,
    });
    this.onSelect(feat.properties);
    return feat;
  }

  zoomToOutfall(uid: string): void {
    const feat = this.byUid.get(uid);
    if (!feat) return;
    this.map.flyTo({
      center: feat.geometry.coordinates,
      zoom: Math.max(this.map.getZoom(), 12.5),
      duration: 500,
    });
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
    if (!this.fullData) {
      return {
        total: 0,
        discharging: 0,
        recent_48h: 0,
        not_discharging: 0,
        offline: 0,
        directCoastal: 0,
        indirectCoastal: 0,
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
      if (!criteria.statuses.has(p.s)) return false;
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
      if (q) {
        const hay = `${p.id} ${p.n} ${p.w} ${p.p ?? ""} ${p.co ?? ""} ${p.bw ?? ""} ${p.dbw ?? ""} ${p.rn ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (isDirect) directCoastal++;
      else if (isIndirect) indirectCoastal++;
      return true;
    });

    this.lastFiltered = matched;
    this.syncRiverLayerFilter();

    if (this.map.getSource(CLUSTER_SRC)) {
      const { clustered, active } = this.splitFeatures(matched);
      (this.map.getSource(CLUSTER_SRC) as maplibregl.GeoJSONSource).setData(
        clustered as unknown as GeoJSON.GeoJSON
      );
      (this.map.getSource(ACTIVE_SRC) as maplibregl.GeoJSONSource).setData(
        active as unknown as GeoJSON.GeoJSON
      );
    }

    if (fitCompany) {
      if (criteria.company === "all") {
        this.resetView();
      } else if (matched.length > 0) {
        const bounds = new maplibregl.LngLatBounds();
        for (const f of matched) {
          bounds.extend(f.geometry.coordinates);
        }
        this.map.fitBounds(bounds, { padding: 48, maxZoom: 10, duration: 600 });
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
    };
  }
}
