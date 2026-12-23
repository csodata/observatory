// Day-by-hour strip on monitor pages (T2.3): one row per day, midnight to midnight UK time,
// so discharges at the same time of day line up and long ones run on from row to row.

import { drawToFit } from "./charts";
import { escapeHtml, formatDurationMs, formatUkDateTime, tierTag } from "./format";
import { explainBtn } from "./popover";
import type { CompanyHistoryShard, OutfallHistoryEntry } from "./types";

const DAY_MS = 86_400_000;
const DAY_MIN = 1440;
/** Fewer days than this say less than the table below. */
const MIN_EVENT_DAYS = 5;
const MAX_DAYS = 60;
/** The history file keeps this many of the latest events, so the oldest day may be incomplete. */
const EVENT_CAP = 200;

const ukPartsFmt = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/London",
  year: "numeric",
  month: "numeric",
  day: "numeric",
  hour: "numeric",
  minute: "numeric",
  hourCycle: "h23",
});

/** UK calendar day, as days since 1970, and minutes since that day's midnight. */
function ukDayMinute(ms: number): { day: number; min: number } {
  const p = Object.fromEntries(ukPartsFmt.formatToParts(ms).map((x) => [x.type, Number(x.value)]));
  return { day: Date.UTC(p.year, p.month - 1, p.day) / DAY_MS, min: p.hour * 60 + p.minute };
}

interface Piece {
  day: number;
  from: number;
  to: number;
}

/** Cuts a period at each UK midnight. */
export function piecesByDay(startMs: number, endMs: number): Piece[] {
  const a = ukDayMinute(startMs);
  const b = ukDayMinute(endMs);
  // On the night the clocks go back, a short event can end "before" it began.
  if (a.day === b.day) return [{ day: a.day, from: a.min, to: Math.max(a.min, b.min) }];
  const out: Piece[] = [{ day: a.day, from: a.min, to: DAY_MIN }];
  for (let day = a.day + 1; day < b.day; day++) out.push({ day, from: 0, to: DAY_MIN });
  if (b.min > 0) out.push({ day: b.day, from: 0, to: b.min });
  return out;
}

interface StripEvent {
  start: string;
  /** Null while it was still running at the latest poll. */
  end: string | null;
  startMs: number;
  endMs: number;
  pieces: Piece[];
}

export interface DayStrip {
  first: number;
  days: number;
  eventDays: number;
  /** Oldest first. */
  events: StripEvent[];
  /** Offline, or outside the record. */
  noData: Piece[];
}

/** Null when there is too little to draw. */
export function buildDayStrip(history: OutfallHistoryEntry | null, shard: CompanyHistoryShard | null): DayStrip | null {
  if (!history?.ev?.length || !shard?.ledger_start_utc || !shard.ledger_end_utc) return null;
  const pollsFrom = Date.parse(shard.ledger_start_utc);
  const latest = Date.parse(shard.ledger_end_utc);
  const all: StripEvent[] = history.ev
    .filter((r) => r[0])
    .map(([start, end]) => {
      const startMs = Date.parse(start!);
      const endMs = end ? Date.parse(end) : latest;
      return { start: start!, end, startMs, endMs, pieces: piecesByDay(startMs, Math.max(startMs, endMs)) };
    })
    // A discharge still running can be listed twice, from the polls and from the company's own history.
    .sort((a, b) => a.startMs - b.startMs || b.endMs - a.endMs)
    .filter((e, i, list) => i === 0 || e.startMs !== list[i - 1].startMs);

  // One company publishes its past events. For the rest, nothing is known before polling began.
  const recordFrom = shard.has_historical_api ? all[0].startMs : pollsFrom;
  const oldest = ukDayMinute(recordFrom).day + (shard.has_historical_api && history.ev.length >= EVENT_CAP ? 1 : 0);
  const last = ukDayMinute(latest).day;
  const first = Math.max(oldest, last - MAX_DAYS + 1);
  const inside = (p: Piece) => p.day >= first && p.day <= last;

  const events = all.filter((e) => e.pieces.some(inside));
  const eventDays = new Set(events.flatMap((e) => e.pieces.filter(inside).map((p) => p.day))).size;
  if (eventDays < MIN_EVENT_DAYS) return null;

  const noData: Piece[] = [];
  const now = ukDayMinute(latest);
  if (now.min < DAY_MIN) noData.push({ day: last, from: now.min, to: DAY_MIN });
  const began = ukDayMinute(pollsFrom);
  if (!shard.has_historical_api && began.min > 0) noData.push({ day: began.day, from: 0, to: began.min });
  for (const [start, end] of history.off ?? []) {
    if (start) noData.push(...piecesByDay(Date.parse(start), end ? Date.parse(end) : latest));
  }
  return { first, days: last - first + 1, eventDays, events, noData: noData.filter(inside) };
}

const dayFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short" });
const dayYearFmt = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });

interface Layout {
  width: number;
  height: number;
  left: number;
  right: number;
  top: number;
  rowH: number;
}

function layoutFor(s: DayStrip, width: number): Layout {
  const rowH = s.days <= 14 ? 16 : s.days <= 31 ? 11 : 8;
  const top = 20;
  return { width, height: top + s.days * rowH + 4, left: 46, right: width - 18, top, rowH };
}

function stripSvg(s: DayStrip, width: number, name: string): string {
  const l = layoutFor(s, width);
  const x = (min: number) => l.left + (min / DAY_MIN) * (l.right - l.left);
  const y = (day: number) => l.top + (day - s.first) * l.rowH;
  const barH = l.rowH - 2;
  const rect = (p: Piece, minW: number, attrs: string) =>
    `<rect x="${x(p.from).toFixed(1)}" y="${y(p.day)}" width="${Math.max(minW, x(p.to) - x(p.from)).toFixed(1)}" height="${barH}" ${attrs} />`;
  const shown = (p: Piece) => p.day >= s.first && p.day < s.first + s.days;

  const rows: string[] = [];
  let labelled = -99;
  for (let day = s.first; day < s.first + s.days; day++) {
    rows.push(rect({ day, from: 0, to: DAY_MIN }, 0, `fill="var(--surface-2)"`));
    // Mondays, or every day when the rows are tall enough. Day 0 was a Thursday.
    const monday = (day + 3) % 7 === 0;
    if ((l.rowH >= 14 || monday || day === s.first) && y(day) - labelled >= 13) {
      labelled = y(day);
      rows.push(
        `<text x="${l.left - 6}" y="${y(day) + barH / 2 + 4}" fill="var(--muted)" font-size="11" text-anchor="end">${dayFmt.format(day * DAY_MS)}</text>`
      );
    }
  }
  const hours = [0, 6, 12, 18, 24].map(
    (h) => `
      <line x1="${x(h * 60).toFixed(1)}" y1="${l.top - 4}" x2="${x(h * 60).toFixed(1)}" y2="${l.top + s.days * l.rowH - 2}" stroke="var(--border)" />
      <text x="${x(h * 60).toFixed(1)}" y="11" fill="var(--muted)" font-size="11" text-anchor="middle">${String(h).padStart(2, "0")}:00</text>`
  );
  return `
    <svg class="fitted-chart" viewBox="0 0 ${l.width} ${l.height}" width="${l.width}" role="img" aria-label="${escapeHtml(name)}: discharges by day and time of day">
      <defs>
        <pattern id="day-strip-none" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <rect width="5" height="5" fill="var(--surface)" /><line x1="0" y1="0" x2="0" y2="5" stroke="var(--muted)" stroke-width="1.6" />
        </pattern>
      </defs>
      ${rows.join("")}
      ${s.noData.map((p) => rect(p, 1, `fill="url(#day-strip-none)"`)).join("")}
      ${hours.join("")}
      ${s.events.map((e, i) => `<g data-event="${i}">${e.pieces.filter(shown).map((p) => rect(p, 2, `fill="var(--accent)"`)).join("")}</g>`).join("")}
    </svg>`;
}

const PROMPT = "Point at or tap a bar for its times";

function describe(e: StripEvent): string {
  const [startDay] = formatUkDateTime(e.start).split(", ");
  const [endDay, endTime] = formatUkDateTime(e.end).split(", ");
  const end = !e.end ? "the latest poll, still discharging" : endDay === startDay ? endTime : `${endDay}, ${endTime}`;
  return `${formatUkDateTime(e.start)} to ${end} · ${formatDurationMs(e.endMs - e.startMs)}`;
}

function wire(plot: HTMLElement, readout: HTMLElement, s: DayStrip): void {
  const text = document.createElement("span");
  text.textContent = PROMPT;
  readout.replaceChildren(text);
  let chosen = s.events.length - 1;

  const mark = (i: number | null) => {
    plot.querySelectorAll("[data-event].is-chosen").forEach((g) => g.classList.remove("is-chosen"));
    if (i !== null) plot.querySelector(`[data-event="${i}"]`)?.classList.add("is-chosen");
    text.textContent = i === null ? PROMPT : describe(s.events[i]);
    readout.classList.toggle("active", i !== null);
  };
  const choose = (i: number) => {
    chosen = Math.max(0, Math.min(s.events.length - 1, i));
    mark(chosen);
  };

  const follow = (ev: PointerEvent) => {
    const svg = plot.querySelector("svg");
    if (!svg) return;
    const box = svg.getBoundingClientRect();
    const l = layoutFor(s, svg.viewBox.baseVal.width);
    const scale = l.width / box.width;
    const day = s.first + Math.floor(((ev.clientY - box.top) * scale - l.top) / l.rowH);
    const min = (((ev.clientX - box.left) * scale - l.left) / (l.right - l.left)) * DAY_MIN;
    // The nearest bar in that row, if it is close enough to have been meant.
    const reach = (12 / (l.right - l.left)) * DAY_MIN;
    let best = -1;
    let gap = reach;
    s.events.forEach((e, i) =>
      e.pieces.forEach((p) => {
        if (p.day !== day) return;
        const d = min < p.from ? p.from - min : min > p.to ? min - p.to : 0;
        if (d < gap) [best, gap] = [i, d];
      })
    );
    if (best < 0) mark(null);
    else choose(best);
  };
  plot.addEventListener("pointermove", follow);
  plot.addEventListener("pointerdown", follow);
  plot.addEventListener("pointerleave", (e) => {
    if (e.pointerType === "mouse") mark(null);
  });
  plot.addEventListener("focus", () => {
    if (plot.matches(":focus-visible")) choose(chosen);
  });
  plot.addEventListener("blur", () => mark(null));
  plot.addEventListener("keydown", (e) => {
    const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
    if (e.key === "Escape") mark(null);
    if (!step) return;
    e.preventDefault();
    choose(chosen + step);
  });
}

/** Fills the block above the event table, or leaves it empty when there is too little to draw. */
export function mountDayStrip(
  root: HTMLElement,
  name: string,
  history: OutfallHistoryEntry | null,
  shard: CompanyHistoryShard | null
): void {
  const s = buildDayStrip(history, shard);
  if (!s) return;
  const span = `${dayFmt.format(s.first * DAY_MS)} to ${dayYearFmt.format((s.first + s.days - 1) * DAY_MS)}`;
  root.innerHTML = `
    <h3 class="profile-section-head">Discharged on ${s.eventDays} of ${s.days} days, ${span} ${explainBtn("day_strip")} ${tierTag("Derived")}</h3>
    <div class="chart-legend-inline chart-legend-keys">
      <span><i class="day-strip-key-on"></i>Discharging</span>
      <span><i class="day-strip-key-none"></i>No data: offline, or not observed yet</span>
    </div>
    <div class="chart-readout" aria-live="polite"></div>
    <div class="chart-plot" tabindex="0" role="application" aria-label="Chart of discharges by day and UK time of day. Use the arrow keys to step through them, or read the table below."></div>
    <p class="footnote">One row is one day in UK time. A discharge that runs past midnight carries on at the left of the next row.</p>`;
  const plot = root.querySelector<HTMLElement>(".chart-plot")!;
  drawToFit(plot, (width) => {
    plot.innerHTML = stripSvg(s, width, name);
  });
  wire(plot, root.querySelector<HTMLElement>(".chart-readout")!, s);
}
