// What is discharging upstream of a monitor, a river or a designated water (T1.3).
// Reads river_paths.json, written by src/csodata/export/river_paths.py.

import { STATUS_META, escapeHtml, tierTag } from "./format";
import { explainBtn } from "./popover";
import { haversineKm } from "./search";
import { renderSortableTable } from "./table";
import type { DisplayState, OutfallFeature, OutfallGeoJSON, OutfallProps } from "./types";

/** Rivers that reach the sea this close to a designated water count as leading to it. */
export const WATER_MOUTH_KM = 5;
const LIST_ROWS = 10;

interface RiverPaths {
  monitors: string[];
  next: number[];
  river: number[];
  mouth: number[];
  names: string[];
  rivers: Array<[number, number]>;
  mouths: Array<[number, number]>;
}

export interface UpstreamIndex {
  paths: RiverPaths;
  at: Map<string, number>;
  /** Monitors upstream of each monitor, plus itself. They follow it as one run. */
  run: Int32Array;
}

export interface UpstreamRow {
  p: OutfallProps;
  /** Distance along the river, km. */
  km: number;
}

export type UpstreamKind = "monitor" | "river" | "water";

export function indexRiverPaths(paths: RiverPaths): UpstreamIndex {
  const n = paths.monitors.length;
  const run = new Int32Array(n).fill(1);
  for (let i = n - 1; i >= 0; i--) {
    if (paths.next[i] >= 0) run[paths.next[i]] += run[i];
  }
  return { paths, at: new Map(paths.monitors.map((u, i) => [u, i])), run };
}

let indexPromise: Promise<UpstreamIndex | null> | null = null;

/** Resolves to null when the file cannot be loaded; a later call tries again. */
export function ensureUpstreamIndex(): Promise<UpstreamIndex | null> {
  indexPromise ??= fetch("./data/river_paths.json")
    .then((r) => (r.ok ? (r.json() as Promise<RiverPaths>) : Promise.reject(new Error(`HTTP ${r.status}`))))
    .then(indexRiverPaths)
    .catch((err) => {
      console.error("Failed to load river paths:", err);
      indexPromise = null;
      return null;
    });
  return indexPromise;
}

const STATUS_ORDER: Record<DisplayState, number> = {
  discharging: 0,
  recent_48h: 1,
  offline: 2,
  not_discharging: 3,
};

function toRows(km: Map<string, number>, outfalls: OutfallGeoJSON): UpstreamRow[] {
  const rows: UpstreamRow[] = [];
  for (const f of outfalls.features) {
    const d = km.get(f.properties.u);
    if (d !== undefined) rows.push({ p: f.properties, km: Math.max(0, d) });
  }
  return rows.sort((a, b) => STATUS_ORDER[a.p.s] - STATUS_ORDER[b.p.s] || a.km - b.km);
}

function upstreamIds(ix: UpstreamIndex, i: number): string[] {
  return ix.paths.monitors.slice(i + 1, i + ix.run[i]);
}

/** Null when the monitor is not placed on the river network. */
export function upstreamOfMonitor(
  ix: UpstreamIndex,
  outfalls: OutfallGeoJSON,
  self: OutfallProps
): UpstreamRow[] | null {
  const i = ix.at.get(self.u);
  if (i === undefined) return null;
  const here = self.rk ?? 0;
  const rk = new Map(outfalls.features.map((f) => [f.properties.u, f.properties.rk ?? 0]));
  return toRows(new Map(upstreamIds(ix, i).map((u) => [u, (rk.get(u) ?? 0) - here])), outfalls);
}

/** Overflows on rivers that flow into the named river, leaving out those on it. */
export function upstreamOfRiver(ix: UpstreamIndex, outfalls: OutfallGeoJSON, name: string): UpstreamRow[] {
  const target = name.trim().toLowerCase();
  const { names, rivers, river, monitors } = ix.paths;
  // Each river is listed after the one it flows into, so one pass settles them all.
  const joins: boolean[] = [];
  for (const [nameAt, into] of rivers) {
    joins.push(names[nameAt].toLowerCase() === target || (into >= 0 && joins[into]));
  }
  const reaching = new Set(monitors.filter((_, i) => river[i] >= 0 && joins[river[i]]));
  const km = new Map<string, number>();
  for (const { properties: p } of outfalls.features) {
    if (reaching.has(p.u) && (p.rn ?? "").trim().toLowerCase() !== target) km.set(p.u, p.rk ?? 0);
  }
  return toRows(km, outfalls);
}

/**
 * Overflows upstream of one recorded against the water, and all those on rivers that
 * reach the sea within WATER_MOUTH_KM of one. `direct` are the overflows recorded against it.
 */
export function upstreamOfWater(
  ix: UpstreamIndex,
  outfalls: OutfallGeoJSON,
  direct: OutfallFeature[]
): UpstreamRow[] {
  const { monitors, mouth, mouths } = ix.paths;
  const own = new Set(direct.map((f) => f.properties.u));
  const rk = new Map(outfalls.features.map((f) => [f.properties.u, f.properties.rk ?? 0]));
  const km = new Map<string, number>();
  const add = (u: string, d: number) => {
    if (!own.has(u)) km.set(u, Math.min(d, km.get(u) ?? Infinity));
  };
  const near = new Set<number>();
  for (const f of direct) {
    const [lon, lat] = f.geometry.coordinates;
    mouths.forEach(([mLon, mLat], m) => {
      if (haversineKm(lat, lon, mLat, mLon) <= WATER_MOUTH_KM) near.add(m);
    });
    const i = ix.at.get(f.properties.u);
    if (i === undefined) continue;
    for (const u of upstreamIds(ix, i)) add(u, (rk.get(u) ?? 0) - (f.properties.rk ?? 0));
  }
  monitors.forEach((u, i) => {
    if (near.has(mouth[i])) add(u, rk.get(u) ?? 0);
  });
  return toRows(km, outfalls);
}

function formatRiverKm(km: number): string {
  if (km < 0.1) return "under 0.1 km";
  return km < 10 ? `${km.toFixed(1)} km` : `${Math.round(km).toLocaleString()} km`;
}

/** One plain sentence for the "Right now" block. `rows` is null when it cannot be worked out. */
export function upstreamLineHtml(kind: UpstreamKind, rows: UpstreamRow[] | null): string {
  const tail = ` ${explainBtn("upstream_overflows")} ${tierTag("Derived")}`;
  if (rows === null) {
    return `Upstream: not worked out. This monitor is not placed on the river network.${tail}`;
  }
  const lead = kind === "river" ? "On rivers that flow into this one" : "Upstream";
  const scope =
    kind === "water"
      ? ` Counts rivers that pass this water or reach the sea within ${WATER_MOUTH_KM} km of it.`
      : "";
  const n = rows.length;
  if (n === 0) return `${lead}: no other monitored overflow found.${scope}${tail}`;

  const active = rows.filter((r) => r.p.s === "discharging");
  const nearest = active[0];
  const nearestText =
    nearest && kind !== "river"
      ? ` Nearest discharging: <button type="button" class="popover-link" data-upstream-uid="${escapeHtml(nearest.p.u)}">${escapeHtml(nearest.p.n)}</button>, ${formatRiverKm(nearest.km)} up the river.`
      : "";
  if (n === 1) {
    return `${lead}: the 1 monitored overflow ${ONE_STATUS[rows[0].p.s]}.${nearestText}${scope}${tail}`;
  }
  const recent = rows.filter((r) => r.p.s === "recent_48h").length;
  const offline = rows.filter((r) => r.p.s === "offline").length;
  // "None" covers only the overflows that gave a status.
  const known = n - offline;
  if (known === 0) return `${lead}: no data from any of ${n.toLocaleString()} monitored overflows.${scope}${tail}`;
  const count = active.length
    ? `${active.length.toLocaleString()} of ${n.toLocaleString()} monitored overflows ${active.length === 1 ? "is" : "are"} discharging`
    : known === n
      ? `none of ${n.toLocaleString()} monitored overflows are discharging`
      : known === 1
        ? "the 1 monitored overflow with data is not discharging"
        : `none of the ${known.toLocaleString()} monitored overflows with data are discharging`;
  const also = [
    recent ? `; ${recent.toLocaleString()} stopped in the last 48 h` : "",
    offline ? `; ${offline.toLocaleString()} offline / no data, status unknown` : "",
  ].join("");
  return `${lead}: ${count}${also}.${nearestText}${scope}${tail}`;
}

const ONE_STATUS: Record<DisplayState, string> = {
  discharging: "is discharging",
  recent_48h: "stopped discharging in the last 48 h",
  offline: "is offline / no data, status unknown",
  not_discharging: "is not discharging",
};

export function upstreamCardHtml(kind: UpstreamKind, title: string, count: number, tableId: string): string {
  return `
    <div class="table-card">
      <div class="card-head">
        <h2 class="profile-h2">${escapeHtml(title)} (${count.toLocaleString()})</h2>
        <span class="card-hint">${tierTag("Derived")} Discharging first, then ${kind === "river" ? "nearest to the sea" : "nearest"}. Distances are along the river.</span>
      </div>
      <div id="${tableId}" class="upstream-table"></div>
    </div>`;
}

/** The nearest discharging overflow is named as a link in the "Right now" line. */
export function wireUpstreamLinks(root: HTMLElement, onOpenMonitor: (uid: string) => void): void {
  root.querySelectorAll<HTMLButtonElement>("[data-upstream-uid]").forEach((b) => {
    b.addEventListener("click", () => {
      if (b.dataset.upstreamUid) onOpenMonitor(b.dataset.upstreamUid);
    });
  });
}

/** Discharging first, then by river distance. Long lists open at ten rows. */
export function renderUpstreamTable(
  root: HTMLElement,
  kind: UpstreamKind,
  rows: UpstreamRow[],
  onOpenMonitor: (uid: string) => void
): void {
  renderSortableTable(root, {
    rows,
    limit: LIST_ROWS,
    limitNoun: "overflows",
    onRowClick: (r) => onOpenMonitor(r.p.u),
    rowTitle: (r) => `Open the ${r.p.n} monitor page`,
    columns: [
      {
        key: "name",
        label: "Overflow",
        sortValue: (r) => r.p.n,
        render: (r) =>
          `<span class="row-link">${escapeHtml(r.p.n)}</span>${r.p.rn ? `<span class="narrow-only muted-inline">${escapeHtml(r.p.rn)}</span>` : ""}`,
      },
      {
        key: "status",
        label: "Live status",
        sortValue: (r) => STATUS_ORDER[r.p.s],
        render: (r) =>
          `<span class="badge ${escapeHtml(r.p.s)}">${escapeHtml(STATUS_META[r.p.s].label)}</span>`,
      },
      {
        key: "km",
        label: kind === "river" ? "To the sea (km)" : "Distance (km)",
        align: "right",
        sortValue: (r) => r.km,
        render: (r) => r.km.toFixed(1),
      },
      {
        key: "river",
        label: "River",
        cls: "wide-only",
        sortValue: (r) => r.p.rn ?? "",
        render: (r) => (r.p.rn ? escapeHtml(r.p.rn) : "&mdash;"),
      },
    ],
  });
}
