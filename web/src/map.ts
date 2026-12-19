import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type {
  DisplayState,
  OutfallFeature,
  OutfallGeoJSON,
  OutfallProps,
  ResolvedTheme,
} from "./types";

const CLUSTER_SRC = "outfalls-clustered";
const ACTIVE_SRC = "outfalls-active";
const SELECTED_SRC = "outfalls-selected";
const CLUSTER_CIRCLES = "clusters";
const CLUSTER_COUNT = "cluster-count";
const UNCLUSTERED_POINTS = "unclustered-point";
const OFFLINE_POINTS = "offline-point";
const ACTIVE_POINTS = "active-discharging";
const SELECTED_RING = "selected-outfall-ring";

export interface FilterCriteria {
  company: string;
  statuses: Set<DisplayState>;
  query: string;
  dryDayOnly: boolean;
  coastalProtectedOnly: boolean;
  highSpillerOnly: boolean;
}

export interface FilterResult {
  total: number;
  discharging: number;
  recent_48h: number;
  not_discharging: number;
  offline: number;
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
  private hasGlyphs = true;
  private listenersBound = false;
  private fallbackApplied = false;
  private clusterEnabled = true;
  private clusterRadius = 42;
  private clusterMaxZoom = 9;

  constructor(
    containerId: string,
    onSelect: (props: OutfallProps) => void,
    initialTheme: ResolvedTheme = "dark",
    initialCooperativeGestures = false
  ) {
    this.onSelect = onSelect;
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
      return { total: 0, discharging: 0, recent_48h: 0, not_discharging: 0, offline: 0 };
    }
    const q = criteria.query.trim().toLowerCase();

    const matched = this.fullData.features.filter((f) => {
      const p = f.properties;
      if (criteria.company !== "all" && p.c !== criteria.company) return false;
      if (!criteria.statuses.has(p.s)) return false;
      if (criteria.dryDayOnly && p.wc !== "dry_day") return false;
      if (criteria.coastalProtectedOnly && !p.bw && !p.sf) return false;
      if (criteria.highSpillerOnly && (p.es ?? 0) < 40) return false;
      if (q) {
        const hay = `${p.id} ${p.n} ${p.w} ${p.p ?? ""} ${p.co ?? ""} ${p.bw ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    this.lastFiltered = matched;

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
    };
  }
}
