import { COMPANY_LABELS, escapeHtml } from "./format";
import type {
  EATrends,
  OutfallFeature,
  OutfallGeoJSON,
  ProtectedWatersGeoJSON,
  RiverNetworkGeoJSON,
} from "./types";

export interface SearchSuggestion {
  id: string;
  label: string;
  kind: "outfall" | "bathing" | "shellfish" | "constituency" | "river" | "company" | "postcode" | "place";
  kindLabel: string;
  lat?: number;
  lon?: number;
  outfallUid?: string;
  companySlug?: string;
  constituencyName?: string;
  protectedId?: string;
  searchTokens: string;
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
  private items: SearchSuggestion[] = [];
  private placeCache = new Map<string, SearchSuggestion[]>();

  build(
    outfalls: OutfallGeoJSON | null,
    protectedWaters: ProtectedWatersGeoJSON | null,
    rivers: RiverNetworkGeoJSON | null,
    _trends: EATrends | null
  ): void {
    const next: SearchSuggestion[] = [];

    // Water companies
    for (const [slug, label] of Object.entries(COMPANY_LABELS)) {
      next.push({
        id: `company:${slug}`,
        label,
        kind: "company",
        kindLabel: "Water company",
        companySlug: slug,
        searchTokens: `${label} ${slug}`.toLowerCase(),
      });
    }

    // Protected waters (bathing & shellfish)
    if (protectedWaters) {
      for (const f of protectedWaters.features) {
        const p = f.properties;
        const [lon, lat] = f.geometry.coordinates;
        next.push({
          id: `pw:${p.id}`,
          label: p.name,
          kind: p.kind,
          kindLabel: p.kind === "bathing" ? "Bathing water" : "Shellfish water",
          lat,
          lon,
          protectedId: p.id,
          searchTokens: `${p.name} ${p.country} ${p.classification}`.toLowerCase(),
        });
      }
    }

    // Constituencies (centroid from outfalls)
    if (outfalls) {
      const constAgg = new Map<string, { sumLat: number; sumLon: number; n: number }>();
      for (const f of outfalls.features) {
        const co = f.properties.co;
        if (co) {
          const cur = constAgg.get(co) ?? { sumLat: 0, sumLon: 0, n: 0 };
          cur.sumLat += f.geometry.coordinates[1];
          cur.sumLon += f.geometry.coordinates[0];
          cur.n += 1;
          constAgg.set(co, cur);
        }
      }
      for (const [co, agg] of constAgg.entries()) {
        next.push({
          id: `co:${co}`,
          label: co,
          kind: "constituency",
          kindLabel: "Constituency",
          lat: agg.sumLat / agg.n,
          lon: agg.sumLon / agg.n,
          constituencyName: co,
          searchTokens: co.toLowerCase(),
        });
      }

      // Outfalls
      for (const f of outfalls.features) {
        const p = f.properties;
        const [lon, lat] = f.geometry.coordinates;
        next.push({
          id: `outfall:${p.u}`,
          label: `${p.n} (${COMPANY_LABELS[p.c] ?? p.c})`,
          kind: "outfall",
          kindLabel: "Overflow",
          lat,
          lon,
          outfallUid: p.u,
          searchTokens: `${p.n} ${p.id} ${p.p ?? ""} ${p.w} ${p.co ?? ""} ${p.bw ?? ""} ${p.sf ?? ""}`.toLowerCase(),
        });
      }
    }

    // River basins / named rivers
    if (rivers) {
      const riverSeen = new Set<string>();
      for (const f of rivers.features) {
        const rname = f.properties.n;
        if (!rname || rname === "Unnamed watercourse" || riverSeen.has(rname.toLowerCase())) {
          continue;
        }
        riverSeen.add(rname.toLowerCase());
        const coords = f.geometry.coordinates;
        const mid = coords[Math.floor(coords.length / 2)] ?? coords[0];
        if (!mid) continue;
        next.push({
          id: `river:${rname}`,
          label: rname,
          kind: "river",
          kindLabel: "River",
          lat: mid[1],
          lon: mid[0],
          searchTokens: `${rname} ${f.properties.bn ?? ""}`.toLowerCase(),
        });
      }
    }

    this.items = next;
  }

  searchLocal(query: string, limit = 10): SearchSuggestion[] {
    const q = query.trim().toLowerCase();
    if (!q) return [];
    const kindWeight: Record<SearchSuggestion["kind"], number> = {
      postcode: 0,
      place: 1,
      bathing: 2,
      shellfish: 3,
      constituency: 4,
      river: 5,
      company: 6,
      outfall: 7,
    };

    const scored: Array<{ item: SearchSuggestion; score: number }> = [];
    for (const item of this.items) {
      const lbl = item.label.toLowerCase();
      let score = 999;
      if (lbl === q) score = 0;
      else if (lbl.startsWith(q)) score = 10 + kindWeight[item.kind];
      else if (lbl.includes(q)) score = 30 + kindWeight[item.kind];
      else if (item.searchTokens.includes(q)) score = 60 + kindWeight[item.kind];
      if (score < 999) scored.push({ item, score });
    }
    scored.sort((a, b) => a.score - b.score || a.item.label.localeCompare(b.item.label));
    return scored.slice(0, limit).map((s) => s.item);
  }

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
              searchTokens: r.postcode.toLowerCase(),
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
              searchTokens: String(r.outcode).toLowerCase(),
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
                searchTokens: String(p.name_1 ?? "").toLowerCase(),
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
