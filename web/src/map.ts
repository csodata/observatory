import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type { DisplayState, OutfallFeature, OutfallGeoJSON, OutfallProps } from "./types";

const CLUSTER_SRC = "outfalls-clustered";
const ACTIVE_SRC = "outfalls-active";
const CLUSTER_CIRCLES = "clusters";
const CLUSTER_COUNT = "cluster-count";
const UNCLUSTERED_POINTS = "unclustered-point";
const ACTIVE_POINTS = "active-discharging";

export interface FilterCriteria {
  company: string;
  status: DisplayState | "all";
  query: string;
  dryDayOnly: boolean;
  coastalProtectedOnly: boolean;
  highSpillerOnly: boolean;
}

export class ObservatoryMap {
  private map: maplibregl.Map;
  private fullData: OutfallGeoJSON | null = null;
  private onSelect: (props: OutfallProps) => void;

  private hasGlyphs: boolean;

  constructor(containerId: string, onSelect: (props: OutfallProps) => void) {
    this.onSelect = onSelect;
    const cartoKey = (import.meta.env.VITE_CARTO_API_KEY ?? "").trim();
    this.hasGlyphs = cartoKey.length > 0;
    const style: string | maplibregl.StyleSpecification = cartoKey
      ? `https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json?key=${encodeURIComponent(cartoKey)}`
      : {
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

    this.map = new maplibregl.Map({
      container: containerId,
      style,
      center: [-2.2, 53.8],
      zoom: 5.3,
    });
    this.map.addControl(new maplibregl.NavigationControl(), "top-left");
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

  setData(geojson: OutfallGeoJSON): void {
    this.fullData = geojson;
    const { clustered, active } = this.splitFeatures(geojson.features);

    const init = () => {
      if (this.map.getSource(CLUSTER_SRC)) {
        (this.map.getSource(CLUSTER_SRC) as maplibregl.GeoJSONSource).setData(
          clustered as unknown as GeoJSON.GeoJSON
        );
        (this.map.getSource(ACTIVE_SRC) as maplibregl.GeoJSONSource).setData(
          active as unknown as GeoJSON.GeoJSON
        );
        return;
      }

      this.map.addSource(CLUSTER_SRC, {
        type: "geojson",
        data: clustered as unknown as GeoJSON.GeoJSON,
        cluster: true,
        clusterMaxZoom: 9,
        clusterRadius: 42,
      });

      this.map.addSource(ACTIVE_SRC, {
        type: "geojson",
        data: active as unknown as GeoJSON.GeoJSON,
      });

      this.map.addLayer({
        id: CLUSTER_CIRCLES,
        type: "circle",
        source: CLUSTER_SRC,
        filter: ["has", "point_count"],
        paint: {
          "circle-color": "#1e3a5f",
          "circle-stroke-color": "#38bdf8",
          "circle-stroke-width": 1.2,
          "circle-radius": ["step", ["get", "point_count"], 13, 50, 17, 250, 22],
          "circle-opacity": 0.85,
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
            "text-font": ["Open Sans Bold"],
            "text-size": 11,
          },
          paint: {
            "text-color": "#e6edf7",
          },
        });
      }

      this.map.addLayer({
        id: UNCLUSTERED_POINTS,
        type: "circle",
        source: CLUSTER_SRC,
        filter: ["!", ["has", "point_count"]],
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 2.5, 11, 5.5],
          "circle-color": [
            "match",
            ["get", "s"],
            "recent_48h",
            "#f59e0b",
            "offline",
            "#a855f7",
            "#14b8a6",
          ],
          "circle-opacity": 0.85,
          "circle-stroke-width": 0.5,
          "circle-stroke-color": "#0b1220",
        },
      });

      // Active discharges are never hidden inside clusters
      this.map.addLayer({
        id: ACTIVE_POINTS,
        type: "circle",
        source: ACTIVE_SRC,
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 5, 4.5, 11, 8.5],
          "circle-color": "#ef4444",
          "circle-opacity": 0.92,
          "circle-stroke-width": 1.5,
          "circle-stroke-color": "#fee2e2",
        },
      });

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

      for (const layerId of [UNCLUSTERED_POINTS, ACTIVE_POINTS]) {
        this.map.on("click", layerId, (e) => {
          const feat = e.features?.[0];
          if (feat?.properties) {
            this.onSelect(feat.properties as unknown as OutfallProps);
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
    };

    if (this.map.isStyleLoaded()) {
      init();
    } else {
      this.map.once("load", init);
    }
  }

  applyFilters(criteria: FilterCriteria, fitCompany: boolean = false): number {
    if (!this.fullData || !this.map.getSource(CLUSTER_SRC)) return 0;
    const q = criteria.query.trim().toLowerCase();

    const matched = this.fullData.features.filter((f) => {
      const p = f.properties;
      if (criteria.company !== "all" && p.c !== criteria.company) return false;
      if (criteria.status !== "all" && p.s !== criteria.status) return false;
      if (criteria.dryDayOnly && p.wc !== "dry_day") return false;
      if (criteria.coastalProtectedOnly && !p.bw && !p.sf) return false;
      if (criteria.highSpillerOnly && (p.es ?? 0) < 40) return false;
      if (q) {
        const hay = `${p.id} ${p.n} ${p.w} ${p.p ?? ""} ${p.co ?? ""} ${p.bw ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const { clustered, active } = this.splitFeatures(matched);
    (this.map.getSource(CLUSTER_SRC) as maplibregl.GeoJSONSource).setData(
      clustered as unknown as GeoJSON.GeoJSON
    );
    (this.map.getSource(ACTIVE_SRC) as maplibregl.GeoJSONSource).setData(
      active as unknown as GeoJSON.GeoJSON
    );

    if (fitCompany) {
      if (criteria.company === "all") {
        this.map.flyTo({ center: [-2.2, 53.8], zoom: 5.3, duration: 600 });
      } else if (matched.length > 0) {
        const bounds = new maplibregl.LngLatBounds();
        for (const f of matched) {
          bounds.extend(f.geometry.coordinates);
        }
        this.map.fitBounds(bounds, { padding: 48, maxZoom: 10, duration: 600 });
      }
    }
    return matched.length;
  }
}
