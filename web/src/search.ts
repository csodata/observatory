import { escapeHtml } from "./format";
import type { OutfallFeature } from "./types";

export interface SearchSuggestion {
  id: string;
  label: string;
  kind: "postcode" | "place";
  kindLabel: string;
  lat: number;
  lon: number;
}

export interface NearbySummary {
  label: string;
  lat: number;
  lon: number;
  total: number;
  discharging: number;
  recent48h: number;
  offline: number;
}

const UK_POSTCODE_RE = /^[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}$/i;
const UK_OUTCODE_RE = /^[A-Z]{1,2}\d[A-Z\d]?$/i;

export function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const r = 6371.0088;
  const toRad = Math.PI / 180;
  const dLat = (lat2 - lat1) * toRad;
  const dLon = (lon2 - lon1) * toRad;
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1 * toRad) * Math.cos(lat2 * toRad) * Math.sin(dLon / 2) ** 2;
  return 2 * r * Math.asin(Math.sqrt(a));
}

export function computeNearbySummary(
  lat: number,
  lon: number,
  label: string,
  features: OutfallFeature[],
  radiusKm = 3.0
): NearbySummary {
  let total = 0;
  let discharging = 0;
  let recent48h = 0;
  let offline = 0;
  for (const f of features) {
    const [fLon, fLat] = f.geometry.coordinates;
    if (Math.abs(fLat - lat) > 0.05 || Math.abs(fLon - lon) > 0.08) continue;
    if (haversineKm(lat, lon, fLat, fLon) <= radiusKm) {
      total += 1;
      if (f.properties.s === "discharging") discharging += 1;
      else if (f.properties.s === "recent_48h") recent48h += 1;
      else if (f.properties.s === "offline") offline += 1;
    }
  }
  return { label, lat, lon, total, discharging, recent48h, offline };
}

export class PlaceSearchIndex {
  private placeCache = new Map<string, SearchSuggestion[]>();

  async lookupExternal(query: string): Promise<SearchSuggestion[]> {
    const trimmed = query.trim();
    if (trimmed.length < 2) return [];
    const key = trimmed.toLowerCase();
    const cached = this.placeCache.get(key);
    if (cached) return cached;

    const results: SearchSuggestion[] = [];
    try {
      if (UK_POSTCODE_RE.test(trimmed)) {
        const pc = encodeURIComponent(trimmed.replace(/\s+/g, ""));
        const resp = await fetch(`https://api.postcodes.io/postcodes/${pc}`);
        if (resp.ok) {
          const json = await resp.json();
          const r = json?.result;
          if (r && typeof r.latitude === "number" && typeof r.longitude === "number") {
            results.push({
              id: `pc:${r.postcode}`,
              label: `${r.postcode}${r.admin_district ? ` — ${r.admin_district}` : ""}`,
              kind: "postcode",
              kindLabel: "Postcode",
              lat: r.latitude,
              lon: r.longitude,
            });
          }
        }
      } else if (UK_OUTCODE_RE.test(trimmed)) {
        const oc = encodeURIComponent(trimmed.replace(/\s+/g, ""));
        const resp = await fetch(`https://api.postcodes.io/outcodes/${oc}`);
        if (resp.ok) {
          const json = await resp.json();
          const r = json?.result;
          if (r && typeof r.latitude === "number" && typeof r.longitude === "number") {
            results.push({
              id: `oc:${r.outcode}`,
              label: `${r.outcode} (postcode area)`,
              kind: "postcode",
              kindLabel: "Postcode area",
              lat: r.latitude,
              lon: r.longitude,
            });
          }
        }
      } else if (trimmed.length >= 3) {
        const resp = await fetch(
          `https://api.postcodes.io/places?q=${encodeURIComponent(trimmed)}&limit=5`
        );
        if (resp.ok) {
          const json = await resp.json();
          const list = Array.isArray(json?.result) ? json.result : [];
          for (const p of list) {
            if (typeof p.latitude === "number" && typeof p.longitude === "number") {
              results.push({
                id: `place:${p.code ?? p.name_1}`,
                label: `${p.name_1}${p.county_unitary ? `, ${p.county_unitary}` : ""}`,
                kind: "place",
                kindLabel: "Place",
                lat: p.latitude,
                lon: p.longitude,
              });
            }
          }
        }
      }
    } catch {
      // Graceful offline fallback: ignore network errors
    }

    this.placeCache.set(key, results);
    return results;
  }
}

export function formatNearbyHtml(summary: NearbySummary): string {
  return `
    <div class="nearby-counts">
      <strong>${escapeHtml(summary.label)}</strong> &middot; within 3.0 km:
      <strong>${summary.total.toLocaleString()}</strong> monitors
      (${summary.discharging.toLocaleString()} discharging,
      ${summary.recent48h.toLocaleString()} recent &le;48 h,
      ${summary.offline.toLocaleString()} offline)
    </div>
  `;
}
