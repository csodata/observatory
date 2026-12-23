// Time and distance on river pages (T1.3): what was discharged into a river over the model's
// 72 hours, and how the load moved down it. Reads river_hours.json, written by
// src/csodata/export/river_hours.py.

import { CHART_DOWNLOAD_W, drawToFit } from "./charts";
import { downloadSvgChartAsPng } from "./exportUtils";
import { escapeHtml, formatDurationMs, formatUkDateTime, tierTag } from "./format";
import { explainBtn } from "./popover";
import { renderSortableTable } from "./table";
import type { OutfallProps } from "./types";

const HOUR_MS = 3_600_000;

interface RiverHoursFile {
  start_utc: string;
  hours: number;
  digits: string;
  first: number;
  ratio: number;
  rivers: Record<string, RiverEntry>;
}

interface RiverEntry {
  km: [number, number];
  tidal?: number;
  load: string[];
  spills: Array<[string, Array<[number, number | null]>]>;
  joins: Array<[number, string]>;
}

/** Load of one hour and stretch as the file writes it. A space is no load to draw. */
function decode(file: RiverHoursFile, char: string | undefined): number {
  const at = char ? file.digits.indexOf(char) : -1;
  return at < 0 ? 0 : file.first * file.ratio ** at;
}

let filePromise: Promise<RiverHoursFile | null> | null = null;

/** Resolves to null when the file cannot be loaded; a later call tries again. */
export function ensureRiverHours(): Promise<RiverHoursFile | null> {
  filePromise ??= fetch("./data/river_hours.json")
    .then((r) => (r.ok ? (r.json() as Promise<RiverHoursFile>) : Promise.reject(new Error(`HTTP ${r.status}`))))
    .catch((err) => {
      console.error("Failed to load river hours:", err);
      filePromise = null;
      return null;
    });
  return filePromise;
}

interface Spill {
  p: OutfallProps;
  km: number;
  /** Hours from the start of the window. Null is still running. */
  runs: Array<[number, number | null]>;
}

interface River {
  name: string;
  monitors: number;
  startMs: number;
  hours: number;
  low: number;
  high: number;
  tidal: number | null;
  /** Load by stretch, lowest first, then by hour. */
  load: number[][];
  spills: Spill[];
  joins: Array<[number, string]>;
}

function readRiver(file: RiverHoursFile, entry: RiverEntry, name: string, monitors: OutfallProps[]): River {
  const byId = new Map(monitors.map((p) => [p.u, p]));
  return {
    name,
    monitors: monitors.length,
    startMs: Date.parse(file.start_utc),
    hours: file.hours,
    low: entry.km[0],
    high: entry.km[1],
    tidal: entry.tidal ?? null,
    load: entry.load.map((row) => Array.from({ length: file.hours }, (_, h) => decode(file, row[h]))),
    spills: entry.spills.flatMap(([uid, runs]) => {
      const p = byId.get(uid);
      return p ? [{ p, km: p.rk ?? entry.km[0], runs }] : [];
    }),
    joins: entry.joins,
  };
}

const at = (r: River, hour: number) => formatUkDateTime(new Date(r.startMs + hour * HOUR_MS).toISOString());
const formatKm = (km: number) => (km < 10 ? km.toFixed(1) : String(Math.round(km)));
const formatLoad = (v: number) => (v < 1 ? v.toFixed(2) : v.toFixed(1));

/** Upper limits of the first four shades, midway between the stops the live map uses. */
const SHADE_LIMITS = [0.15, 0.45, 1.3, 2.4];
const SHADES = [
  { color: "var(--model-1-solid)", opacity: 0.3 },
  { color: "var(--model-1-solid)", opacity: 0.65 },
  { color: "var(--model-2-solid)", opacity: 0.75 },
  { color: "var(--model-3-solid)", opacity: 0.8 },
  { color: "var(--model-4-solid)", opacity: 0.85 },
];
/** -1 for water with no load to draw. */
function shadeOf(load: number): number {
  if (load <= 0) return -1;
  const i = SHADE_LIMITS.findIndex((limit) => load < limit);
  return i < 0 ? SHADES.length - 1 : i;
}

const ukHourFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", hour: "2-digit", hourCycle: "h23" });
const ukDayFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", day: "numeric", month: "short" });

interface Layout {
  width: number;
  height: number;
  left: number;
  right: number;
  top: number;
  bottom: number;
  hourW: number;
  rowH: number;
  y: (km: number) => number;
}

/** Room for the names of joining rivers, when there is space for them. */
const JOINS_W = 140;
const WIDE = 640;

function layoutFor(r: River, width: number): Layout {
  const rows = Math.max(1, r.load.length || 10);
  const rowH = Math.max(6, Math.min(14, Math.floor(300 / rows)));
  const left = 34;
  const right = width - (width >= WIDE && r.joins.length ? JOINS_W : 6);
  const top = 26;
  const bottom = top + rows * rowH;
  return {
    width,
    height: bottom + 24,
    left,
    right,
    top,
    bottom,
    hourW: (right - left) / r.hours,
    rowH,
    y: (km) => bottom - ((km - r.low) / (r.high - r.low)) * (bottom - top),
  };
}

const HALO = `stroke="var(--surface)" stroke-width="3" paint-order="stroke" stroke-linejoin="round"`;

function riverSvg(r: River, width: number): string {
  const l = layoutFor(r, width);
  const x = (hour: number) => l.left + Math.max(0, Math.min(r.hours, hour)) * l.hourW;

  // One rectangle for each run of hours with the same shade.
  const cells: string[] = [];
  r.load.forEach((row, i) => {
    const y = l.bottom - (i + 1) * l.rowH;
    for (let h = 0; h < r.hours; ) {
      const shade = shadeOf(row[h]);
      let end = h + 1;
      while (end < r.hours && shadeOf(row[end]) === shade) end++;
      if (shade >= 0) {
        cells.push(
          `<rect x="${x(h).toFixed(1)}" y="${y}" width="${((end - h) * l.hourW).toFixed(1)}" height="${l.rowH}" fill="${SHADES[shade].color}" fill-opacity="${SHADES[shade].opacity}" />`
        );
      }
      h = end;
    }
  });

  const span = r.high - r.low;
  const stepKm = [1, 2, 5, 10, 20, 50, 100].find((s) => span / s <= 6) ?? 100;
  const kmTicks: string[] = [];
  for (let km = Math.ceil(r.low / stepKm) * stepKm; km <= r.high; km += stepKm) {
    kmTicks.push(
      `<text x="${l.left - 6}" y="${(l.y(km) + 4).toFixed(1)}" fill="var(--muted)" font-size="11" text-anchor="end">${km === 0 ? "Sea" : km}</text>`
    );
  }

  const days: string[] = [];
  for (let h = 0; h < r.hours; h++) {
    const t = new Date(r.startMs + h * HOUR_MS);
    const midnight = ukHourFmt.format(t) === "00";
    if (h > 0 && !midnight) continue;
    if (midnight) {
      days.push(
        `<line x1="${x(h).toFixed(1)}" y1="${l.top}" x2="${x(h).toFixed(1)}" y2="${l.bottom + 5}" stroke="var(--border)" />`
      );
    }
    // The first day is only part of one, so it needs room before the next label.
    const nextMidnight = [...Array(24).keys()].find((k) => k > 0 && ukHourFmt.format(new Date(t.getTime() + k * HOUR_MS)) === "00");
    if (h > 0 || (nextMidnight ?? 24) * l.hourW > 44) {
      days.push(
        `<text x="${(x(h) + 3).toFixed(1)}" y="${l.bottom + 16}" fill="var(--muted)" font-size="11">${ukDayFmt.format(t)}</text>`
      );
    }
  }

  const barH = 5;
  const bars: string[] = [];
  const longest: Array<{ s: Spill; from: number; to: number }> = [];
  for (const s of r.spills) {
    for (const [start, end] of s.runs) {
      const from = x(start);
      const to = Math.max(from + 3, x(end ?? r.hours));
      bars.push(
        `<rect x="${from.toFixed(1)}" y="${(l.y(s.km) - barH / 2).toFixed(1)}" width="${(to - from).toFixed(1)}" height="${barH}" rx="1" fill="var(--text)" stroke="var(--surface)" stroke-width="1" paint-order="stroke" />`
      );
      longest.push({ s, from, to });
    }
  }

  // Name the longest few where the names fit without touching.
  const labels: string[] = [];
  const placed: Array<{ y: number; from: number; to: number }> = [];
  if (width >= WIDE) {
    longest.sort((a, b) => b.to - b.from - (a.to - a.from));
    for (const { s, from, to } of longest) {
      if (labels.length === 3 || to - from < 6 * l.hourW) break;
      const textW = s.p.n.length * 6.6;
      const start = Math.max(l.left + 2, Math.min(from, l.right - textW - 2));
      const free = (y: number) =>
        y > l.top + 10 &&
        y < l.bottom - 4 &&
        !placed.some((p) => Math.abs(p.y - y) < 16 && start < p.to && start + textW > p.from);
      // Above the bar, or else below it.
      const y = [l.y(s.km) - 7, l.y(s.km) + 15].find(free);
      if (y === undefined) continue;
      placed.push({ y, from: start, to: start + textW });
      labels.push(
        `<text x="${start.toFixed(1)}" y="${y.toFixed(1)}" fill="var(--text)" font-size="11" font-weight="600" ${HALO}>${escapeHtml(s.p.n)}</text>`
      );
    }
  }

  let joins = "";
  if (width >= WIDE && r.joins.length) {
    // From the top down, each name at least a line below the one before.
    let last = l.top - 2;
    joins =
      `<text x="${l.right + 14}" y="12" fill="var(--muted)" font-size="11">Joined by</text>` +
      [...r.joins]
        .sort((a, b) => b[0] - a[0])
        .map(([km, name]) => {
          const y = l.y(km);
          const ty = Math.max(y + 4, last + 13);
          last = ty;
          return `<path d="M${l.right},${y.toFixed(1)} h4 L${l.right + 11},${(ty - 4).toFixed(1)}" fill="none" stroke="var(--muted)" />
            <text x="${l.right + 14}" y="${ty.toFixed(1)}" fill="var(--text)" font-size="11">${escapeHtml(name)}</text>`;
        })
        .join("");
  }

  let tidal = "";
  if (r.tidal !== null && r.tidal > r.low) {
    const y = l.y(Math.min(r.tidal, r.high));
    const room = l.bottom - y;
    tidal = `
      <rect x="${l.left}" y="${y.toFixed(1)}" width="${(l.right - l.left).toFixed(1)}" height="${room.toFixed(1)}" fill="url(#river-hours-tidal)" />
      <line x1="${l.left}" y1="${y.toFixed(1)}" x2="${l.right}" y2="${y.toFixed(1)}" stroke="var(--text)" stroke-dasharray="4 3" />
      ${room > 16 ? `<text x="${l.left + 5}" y="${(l.bottom - 5).toFixed(1)}" fill="var(--text)" font-size="11" ${HALO}>Tidal: the model is weak here</text>` : ""}`;
  }

  return `
    <svg class="fitted-chart" viewBox="0 0 ${l.width} ${l.height}" width="${l.width}" role="img" aria-label="${escapeHtml(r.name)}: modelled load by hour and distance from the sea, with discharges">
      <defs>
        <pattern id="river-hours-tidal" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="7" stroke="var(--surface)" stroke-width="2.5" stroke-opacity="0.55" />
        </pattern>
      </defs>
      <text x="0" y="12" fill="var(--muted)" font-size="11">Distance from the sea (km)</text>
      <rect x="${l.left}" y="${l.top}" width="${(l.right - l.left).toFixed(1)}" height="${l.bottom - l.top}" fill="var(--surface-2)" fill-opacity="0.5" />
      <g shape-rendering="crispEdges">${cells.join("")}</g>
      ${days.join("")}
      <line x1="${l.left}" y1="${l.bottom}" x2="${l.right}" y2="${l.bottom}" stroke="var(--muted)" />
      ${tidal}
      ${kmTicks.join("")}
      ${bars.join("")}
      ${labels.join("")}
      ${joins}
      <g class="river-hours-cursor" visibility="hidden" stroke="var(--text)" stroke-dasharray="2 2" pointer-events="none">
        <line data-v y1="${l.top}" y2="${l.bottom}" /><line data-h x1="${l.left}" x2="${l.right}" />
      </g>
    </svg>`;
}

/** The stretch and hour with the most load. Null when nothing reached the river. */
function peakOf(r: River): { row: number; hour: number; load: number } | null {
  let best: { row: number; hour: number; load: number } | null = null;
  r.load.forEach((hours, row) =>
    hours.forEach((load, hour) => {
      if (load > (best?.load ?? 0)) best = { row, hour, load };
    })
  );
  return best;
}

const PROMPT = "Point at or tap the chart to read a time and place";

/** Reads out the hour and stretch under the pointer, or chosen with the arrow keys. */
function wireCursor(plot: HTMLElement, readout: HTMLElement, r: River): void {
  const text = document.createElement("span");
  text.textContent = PROMPT;
  readout.replaceChildren(text);
  const rowKm = (r.high - r.low) / r.load.length;
  const peak = peakOf(r);
  let hour = peak?.hour ?? 0;
  let row = peak?.row ?? 0;

  const place = () => {
    const svg = plot.querySelector("svg");
    const group = svg?.querySelector<SVGGElement>(".river-hours-cursor");
    if (!svg || !group) return null;
    return { svg, group, l: layoutFor(r, svg.viewBox.baseVal.width) };
  };
  const show = () => {
    const p = place();
    if (!p) return;
    const cx = String(p.l.left + (hour + 0.5) * p.l.hourW);
    const cy = String(p.l.bottom - (row + 0.5) * p.l.rowH);
    const v = p.group.querySelector("[data-v]")!;
    v.setAttribute("x1", cx);
    v.setAttribute("x2", cx);
    const h = p.group.querySelector("[data-h]")!;
    h.setAttribute("y1", cy);
    h.setAttribute("y2", cy);
    p.group.setAttribute("visibility", "visible");

    const km = r.low + (row + 0.5) * rowKm;
    const load = r.load[row][hour];
    const running = r.spills
      .filter((s) => Math.abs(s.km - km) <= rowKm * 1.5)
      .filter((s) => s.runs.some(([a, b]) => a < hour + 1 && (b ?? r.hours) > hour))
      .map((s) => s.p.n);
    const spilling = running.length
      ? ` · discharging here: ${running.slice(0, 2).join(", ")}${running.length > 2 ? ` and ${running.length - 2} more` : ""}`
      : "";
    text.textContent = `${at(r, hour)}, ${formatKm(km)} km from the sea · ${load > 0 ? `load about ${formatLoad(load)}` : "too little load to draw"}${spilling}`;
    readout.classList.add("active");
  };
  const hide = () => {
    place()?.group.setAttribute("visibility", "hidden");
    text.textContent = PROMPT;
    readout.classList.remove("active");
  };

  const follow = (e: PointerEvent) => {
    const p = place();
    if (!p) return;
    const box = p.svg.getBoundingClientRect();
    const scale = p.l.width / box.width;
    const px = (e.clientX - box.left) * scale;
    const py = (e.clientY - box.top) * scale;
    if (px < p.l.left || px > p.l.right || py < p.l.top || py > p.l.bottom) return hide();
    hour = Math.min(r.hours - 1, Math.floor((px - p.l.left) / p.l.hourW));
    row = Math.min(r.load.length - 1, Math.floor((p.l.bottom - py) / p.l.rowH));
    show();
  };
  plot.addEventListener("pointermove", follow);
  plot.addEventListener("pointerdown", follow);
  plot.addEventListener("pointerleave", (e) => {
    // A finger leaves as it lifts. Keep what it chose on screen.
    if (e.pointerType === "mouse") hide();
  });
  plot.addEventListener("focus", () => {
    if (plot.matches(":focus-visible")) show();
  });
  plot.addEventListener("blur", hide);
  plot.addEventListener("keydown", (e) => {
    const moves: Record<string, [number, number]> = {
      ArrowLeft: [-1, 0],
      ArrowRight: [1, 0],
      ArrowUp: [0, 1],
      ArrowDown: [0, -1],
    };
    const move = moves[e.key];
    if (e.key === "Escape") return hide();
    if (!move) return;
    e.preventDefault();
    hour = Math.max(0, Math.min(r.hours - 1, hour + move[0]));
    row = Math.max(0, Math.min(r.load.length - 1, row + move[1]));
    show();
  });
}

/** The most load each stretch carried, in at most ten stretches. */
function loadByStretch(r: River): Array<{ from: number; to: number; load: number; hour: number }> {
  const rowKm = (r.high - r.low) / r.load.length;
  const size = Math.ceil(r.load.length / 10);
  const out = [];
  for (let i = 0; i < r.load.length; i += size) {
    const rows = r.load.slice(i, i + size);
    let load = 0;
    let hour = 0;
    for (const hours of rows) {
      hours.forEach((v, h) => {
        if (v > load) [load, hour] = [v, h];
      });
    }
    out.push({ from: r.low + i * rowKm, to: r.low + (i + rows.length) * rowKm, load, hour });
  }
  return out;
}

/** Hours of the discharge that fall inside the window. */
function hoursInWindow(s: Spill, hours: number): number {
  return s.runs.reduce((sum, [a, b]) => sum + Math.max(0, Math.min(b ?? hours, hours) - Math.max(a, 0)), 0);
}

export interface RiverHoursOptions {
  slug: string;
  name: string;
  /** Monitors on this river. */
  monitors: OutfallProps[];
  buildIso: string;
  onOpenMonitor: (uid: string) => void;
}

/** Fills the card and shows it. Leaves it hidden for a river that is too short, or is really several. */
export function mountRiverHours(card: HTMLElement, file: RiverHoursFile, opts: RiverHoursOptions): void {
  const entry = file.rivers[opts.slug];
  if (!entry) return;
  const r = readRiver(file, entry, opts.name, opts.monitors);
  const name = escapeHtml(r.name);
  const span = `${escapeHtml(at(r, 0))} to ${escapeHtml(at(r, r.hours - 1))}`;
  const peak = peakOf(r);
  const title = r.spills.length
    ? `${r.spills.length.toLocaleString()} of ${r.monitors.toLocaleString()} overflows on ${name} discharged in 72 hours`
    : `No overflow on ${name} discharged in 72 hours${peak ? ", but load came from rivers that join it" : ""}`;
  card.hidden = false;

  if (!peak) {
    card.innerHTML = `
      <h2 class="profile-h2">${title}</h2>
      <p class="footnote">${span}. In the model, too little load reached this river to draw a chart. That does not mean the water is clean. ${explainBtn("river_hours")} ${tierTag("Modelled")}</p>`;
    return;
  }

  const rowKm = (r.high - r.low) / r.load.length;
  const bottom = r.low < 0.5 ? "the sea is at the bottom" : "the river's lower end is at the bottom";
  card.innerHTML = `
    <div class="card-head">
      <div>
        <h2 class="profile-h2">${title}</h2>
        <p class="footnote">${span}. Time runs from left to right and ${bottom}, so load moving downstream slopes down to the right. ${explainBtn("river_hours")}</p>
      </div>
    </div>
    <div class="chart-legend-inline river-hours-legend">
      <span><i class="river-hours-key-spill"></i>Overflow discharging ${tierTag("Derived")}</span>
      <span><i class="river-hours-key-load"></i>Load in the water, low to high ${tierTag("Modelled")}</span>
    </div>
    <div class="chart-readout" aria-live="polite"></div>
    <div class="river-hours-plot" tabindex="0" role="application" aria-label="Chart of ${name} by hour and distance from the sea. Use the arrow keys to read a time and place, or choose Show data for tables."></div>
    <p class="footnote">In the model, load was highest at ${escapeHtml(at(r, peak.hour))}, ${formatKm(r.low + (peak.row + 0.5) * rowKm)} km from the sea: about ${formatLoad(peak.load)} on a relative index with no physical unit. Discharges from before the window are not counted, so the left edge starts low.</p>
    <div class="chart-actions">
      <span class="muted-inline">Source: company feeds and river model, built ${escapeHtml(formatUkDateTime(opts.buildIso))}</span>
      <div class="chart-actions-btns">
        <button type="button" class="btn-ghost btn-xs chart-data-toggle" aria-expanded="false" aria-controls="river-hours-data">Show data</button>
        <button type="button" class="btn-ghost btn-xs" id="river-hours-png">Download PNG</button>
      </div>
    </div>
    <div id="river-hours-data" class="chart-data-panel hidden">
      ${r.spills.length ? `<h3 class="profile-section-head">Overflows that discharged</h3><div id="river-hours-spills"></div>` : ""}
      <h3 class="profile-section-head">Highest load on each stretch ${tierTag("Modelled")}</h3>
      <div id="river-hours-load"></div>
    </div>`;

  const plot = card.querySelector<HTMLElement>(".river-hours-plot")!;
  drawToFit(plot, (width) => {
    plot.innerHTML = riverSvg(r, width);
  });
  wireCursor(plot, card.querySelector<HTMLElement>(".chart-readout")!, r);

  card.querySelector("#river-hours-png")?.addEventListener("click", () => {
    const copy = document.createElement("div");
    copy.innerHTML = riverSvg(r, CHART_DOWNLOAD_W);
    void downloadSvgChartAsPng(copy, {
      title: `${r.name}: discharges and modelled load, 72 hours to ${at(r, r.hours - 1)}`,
      subtitle: "Dark bars: overflow discharging. Shading: load in the water, model estimate, relative index",
      source: "Company feeds and river model",
      tier: "Model estimate",
      buildDateIso: opts.buildIso,
      filename: `river-${opts.slug}-72-hours`,
    });
  });

  const spillsEl = card.querySelector<HTMLElement>("#river-hours-spills");
  if (spillsEl) {
    renderSortableTable(spillsEl, {
      rows: r.spills,
      initialSort: { key: "hours", dir: "desc" },
      onRowClick: (s) => opts.onOpenMonitor(s.p.u),
      rowTitle: (s) => `Open the ${s.p.n} monitor page`,
      columns: [
        { key: "name", label: "Overflow", sortValue: (s) => s.p.n, render: (s) => `<span class="row-link">${escapeHtml(s.p.n)}</span>` },
        { key: "km", label: "To the sea (km)", align: "right", sortValue: (s) => s.km, render: (s) => s.km.toFixed(1) },
        { key: "hours", label: "Time discharging", align: "right", sortValue: (s) => hoursInWindow(s, r.hours), render: (s) => escapeHtml(formatDurationMs(hoursInWindow(s, r.hours) * HOUR_MS)) },
        { key: "last", label: "Last stopped (UK)", sortValue: (s) => s.runs[s.runs.length - 1][1] ?? Infinity, render: (s) => { const end = s.runs[s.runs.length - 1][1]; return end === null ? "Still running at the end" : escapeHtml(at(r, end)); } },
      ],
    });
  }
  renderSortableTable(card.querySelector<HTMLElement>("#river-hours-load")!, {
    rows: loadByStretch(r),
    initialSort: { key: "km", dir: "desc" },
    columns: [
      { key: "km", label: "Distance from the sea (km)", sortValue: (s) => s.from, render: (s) => `${formatKm(s.from)} to ${formatKm(s.to)}` },
      { key: "load", label: "Highest load (relative index)", align: "right", sortValue: (s) => s.load, render: (s) => (s.load > 0 ? formatLoad(s.load) : "&mdash;") },
      { key: "when", label: "When (UK)", sortValue: (s) => s.hour, render: (s) => (s.load > 0 ? escapeHtml(at(r, s.hour)) : "&mdash;") },
    ],
  });
}
