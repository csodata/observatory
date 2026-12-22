// Revised times: discharge times a company feed changed after first reporting
// them. Rows come from timestamp_revisions.json, written by each build
// (src/csodata/export/timestamp_revisions.py). Serves T2.3, T3.4, T4.2 and S1.1.

import { COMPANY_LABELS, escapeHtml, formatUkDateTime } from "./format";
import { explainBtn } from "./popover";
import { renderSortableTable } from "./table";

export type RevisionEffect = "shorter" | "longer" | "moved" | "withdrawn";
export type RevisionPeriod = "7d" | "30d" | "all";

export interface TimestampRevision {
  revision_id: string;
  asset_uid: string;
  company: string;
  source_asset_id: string;
  site_name: string | null;
  lat: number | null;
  lon: number | null;
  kind: "start_changed" | "end_changed" | "both_changed" | "withdrawn";
  effect: RevisionEffect;
  old_start_utc: string;
  old_end_utc: string | null;
  new_start_utc: string;
  new_end_utc: string | null;
  duration_change_mins: number | null;
  previous_poll_utc: string;
  observed_at_utc: string;
  reversed_at_utc: string | null;
}

interface RevisionCompany {
  company: string;
  monitors: number;
  monitors_revised: number;
  shorter: number;
  longer: number;
  moved: number;
  withdrawn: number;
  rate_discharges: number;
  rate_revised: number;
  rate_per_1000: number | null;
}

export interface RevisionBundle {
  first_poll_utc: string | null;
  last_poll_utc: string | null;
  rate_first_poll_utc: string | null;
  rate_last_poll_utc: string | null;
  rate_polls: number;
  companies: RevisionCompany[];
  revisions: TimestampRevision[];
}

export const REVISION_EFFECTS: RevisionEffect[] = ["shorter", "longer", "moved", "withdrawn"];

export const REVISION_EFFECT_LABELS: Record<RevisionEffect, string> = {
  shorter: "Reported duration shorter",
  longer: "Reported duration longer",
  moved: "Times moved, same duration",
  withdrawn: "Discharge withdrawn",
};

const EFFECT_SHORT: Record<RevisionEffect, string> = {
  shorter: "Shorter",
  longer: "Longer",
  moved: "Same duration",
  withdrawn: "Withdrawn",
};

export const REVISION_EFFECT_COLORS: Record<RevisionEffect, string> = {
  shorter: "var(--rev-shorter)",
  longer: "var(--rev-longer)",
  moved: "var(--rev-moved)",
  withdrawn: "var(--rev-withdrawn)",
};

/** Drawn as rings, so the effect does not depend on colour alone. */
export const REVISION_RING_EFFECTS: RevisionEffect[] = ["shorter", "withdrawn"];

const PERIOD_DAYS: Record<RevisionPeriod, number | null> = { "7d": 7, "30d": 30, all: null };

let bundlePromise: Promise<RevisionBundle | null> | null = null;

export function loadRevisions(): Promise<RevisionBundle | null> {
  bundlePromise ??= fetch("./data/timestamp_revisions.json")
    .then((r) => (r.ok ? (r.json() as Promise<RevisionBundle>) : null))
    .catch(() => null)
    .then((b) => {
      if (!b) bundlePromise = null; // allow another try
      return b;
    });
  return bundlePromise;
}

function periodStart(b: RevisionBundle, period: RevisionPeriod): string | null {
  const days = PERIOD_DAYS[period];
  if (days === null || !b.last_poll_utc) return b.first_poll_utc;
  const from = new Date(new Date(b.last_poll_utc).getTime() - days * 86_400_000).toISOString();
  return b.first_poll_utc && new Date(b.first_poll_utc) > new Date(from) ? b.first_poll_utc : from;
}

/** Effect of the latest standing revision of each monitor in the period. */
export function latestEffects(b: RevisionBundle, period: RevisionPeriod): Map<string, RevisionEffect> {
  const from = periodStart(b, period);
  const fromMs = from ? new Date(from).getTime() : 0;
  const out = new Map<string, RevisionEffect>();
  for (const r of b.revisions) {
    // Rows are newest first.
    if (r.reversed_at_utc || out.has(r.asset_uid)) continue;
    if (new Date(r.observed_at_utc).getTime() >= fromMs) out.set(r.asset_uid, r.effect);
  }
  return out;
}

function periodText(b: RevisionBundle, period: RevisionPeriod): string {
  return `${escapeHtml(formatUkDateTime(periodStart(b, period)))} to ${escapeHtml(formatUkDateTime(b.last_poll_utc))}`;
}

/** Key rows for the "Revised times" colour mode. */
export function revisionLegendHtml(
  b: RevisionBundle | null | undefined,
  period: RevisionPeriod,
  shown: number,
  total: number
): string {
  if (b === undefined) return `<p class="legend-note">Loading revised times&hellip;</p>`;
  if (b === null) return `<p class="legend-note">The list of revised times could not be loaded.</p>`;
  const head = `
    <div class="legend-group-head">
      <span>Revised times (derived)</span>
      ${explainBtn("timestamp_revisions")}
    </div>`;
  if (shown === 0) {
    return `${head}<p class="legend-note">No revised times found for the monitors shown, ${periodText(b, period)}.</p>`;
  }
  return `
    ${head}
    ${REVISION_EFFECTS.map(
      (e) => `
      <div class="legend-row">
        <span class="legend-dot rev-dot rev-${e}"></span>
        <span>${REVISION_EFFECT_LABELS[e]}</span>
      </div>`
    ).join("")}
    <div class="legend-row">
      <span class="legend-dot rev-dot rev-none"></span>
      <span>None found</span>
    </div>
    <p class="legend-note">Latest change at ${shown.toLocaleString()} of ${total.toLocaleString()} monitors shown, seen ${periodText(b, period)}.</p>`;
}

function changeText(r: TimestampRevision): string {
  if (r.effect === "withdrawn") return "No longer reported";
  if (r.duration_change_mins === null) return "Longer: reported as still running";
  const m = r.duration_change_mins;
  if (r.effect === "moved") return "Same duration";
  const abs = Math.abs(m);
  const size =
    abs >= 60 ? `${Math.floor(abs / 60)} h ${Math.round(abs % 60)} min` : `${abs < 10 ? abs.toFixed(1) : Math.round(abs)} min`;
  return `${size} ${m < 0 ? "shorter" : "longer"}`;
}

function rangeText(start: string, end: string | null): string {
  return `${escapeHtml(formatUkDateTime(start))} to ${end ? escapeHtml(formatUkDateTime(end)) : "still running"}`;
}

/** Before and after bars on one time axis. The text beside them says the same. */
function beforeAfterSvg(r: TimestampRevision): string {
  const ms = (iso: string | null, fallback: string) => new Date(iso ?? fallback).getTime();
  const old = [ms(r.old_start_utc, r.old_start_utc), ms(r.old_end_utc, r.previous_poll_utc)];
  const now =
    r.effect === "withdrawn" ? null : [ms(r.new_start_utc, r.new_start_utc), ms(r.new_end_utc, r.observed_at_utc)];
  const lo = Math.min(old[0], now?.[0] ?? old[0]);
  const hi = Math.max(old[1], now?.[1] ?? old[1], lo + 60_000);
  const x = (t: number) => ((t - lo) / (hi - lo)) * 196 + 2;
  const bar = (span: number[], y: number, cls: string) =>
    `<rect class="${cls}" x="${x(span[0]).toFixed(1)}" y="${y}" width="${Math.max(2, x(span[1]) - x(span[0])).toFixed(1)}" height="7" rx="1.5"/>`;
  return `<svg class="rev-bars" viewBox="0 0 200 22" aria-hidden="true">${bar(old, 2, "rev-bar-old")}${
    now ? bar(now, 13, "rev-bar-new") : `<line class="rev-bar-none" x1="2" x2="198" y1="16.5" y2="16.5"/>`
  }</svg>`;
}

/** List of one monitor's revisions, for the map drawer and the monitor page. */
export function monitorRevisionsHtml(b: RevisionBundle | null, uid: string): string {
  if (!b) return `<p class="muted-inline">The list of revised times could not be loaded.</p>`;
  const rows = b.revisions.filter((r) => r.asset_uid === uid);
  const period = periodText(b, "all");
  if (!rows.length) return `<p class="muted-inline">None found in polls from ${period}.</p>`;
  return `
    <ul class="rev-items">
      ${rows
        .map(
          (r) => `<li>
            <div><strong>${changeText(r)}</strong> <span class="muted-inline">seen ${escapeHtml(formatUkDateTime(r.observed_at_utc))}${r.reversed_at_utc ? `; changed back by ${escapeHtml(formatUkDateTime(r.reversed_at_utc))}` : ""}</span></div>
            <div><span class="rev-label">Before</span> ${rangeText(r.old_start_utc, r.old_end_utc)}</div>
            <div><span class="rev-label">After</span> ${r.effect === "withdrawn" ? "Not reported; the feed went back to an older discharge" : rangeText(r.new_start_utc, r.new_end_utc)}</div>
            ${beforeAfterSvg(r)}
          </li>`
        )
        .join("")}
    </ul>
    <p class="footnote">Polls from ${period}. The feed shows that a time changed, not why.</p>`;
}

/** Company comparison and full list on "Can the data be trusted?". */
export function renderRevisionsPanel(
  root: HTMLElement,
  b: RevisionBundle | null,
  cb: { onInspect: (uid: string) => void; onShowMap: () => void }
): void {
  if (!b) {
    root.innerHTML = `<div class="table-card"><h2 class="profile-h2">Revised times</h2><p class="muted-inline">The list of revised times could not be loaded.</p></div>`;
    return;
  }
  const standing = b.revisions.filter((r) => !r.reversed_at_utc);
  const changed = standing.filter((r) => r.effect !== "withdrawn").length;
  const withdrawn = standing.length - changed;
  const reversed = b.revisions.length - standing.length;
  const monitors = new Set(standing.map((r) => r.asset_uid)).size;
  const total = b.companies.reduce((s, c) => s + c.monitors, 0);

  root.innerHTML = `
    <div class="table-card" id="revised-times">
      <div class="card-head">
        <div>
          <h2 class="profile-h2">Revised times ${explainBtn("timestamp_revisions")} <span class="tier-tag">Derived</span></h2>
          <p class="footnote">Discharge times that a company feed changed after first reporting them. ${changed.toLocaleString()} changed and ${withdrawn.toLocaleString()} withdrawn at ${monitors.toLocaleString()} of ${total.toLocaleString()} monitors, in polls from ${periodText(b, "all")}.${reversed ? ` A further ${reversed.toLocaleString()} were changed back.` : ""} The feeds do not say why a time changed.</p>
        </div>
        <div class="chart-actions">
          <button type="button" class="btn-ghost btn-sm" id="revisions-show-map">Show on the map</button>
          <a class="btn-ghost btn-sm" href="./data/timestamp_revisions.csv" download>Download all (CSV)</a>
        </div>
      </div>
      <h3 class="profile-section-head">By company</h3>
      <p class="footnote">The rate counts discharges that began and were revised in polls from ${escapeHtml(formatUkDateTime(b.rate_first_poll_utc))} to ${escapeHtml(formatUkDateTime(b.rate_last_poll_utc))} (${b.rate_polls.toLocaleString()} polls). Withdrawn discharges are counted apart. The other columns cover the whole list. Feeds differ in how soon they publish a time, so these rates do not rank conduct.</p>
      <div id="revisions-company-table"></div>
      <h3 class="profile-section-head">Every revision</h3>
      <p class="footnote">Select a row to show the monitor on the map.</p>
      <div id="revisions-list-table" class="rev-list"></div>
    </div>`;

  const count = (key: RevisionEffect, label: string) => ({
    key,
    label,
    align: "right" as const,
    sortValue: (c: RevisionCompany) => c[key],
    render: (c: RevisionCompany) => c[key].toLocaleString(),
  });
  renderSortableTable(root.querySelector<HTMLElement>("#revisions-company-table")!, {
    rows: b.companies,
    initialSort: { key: "rate", dir: "desc" },
    columns: [
      { key: "company", label: "Company", sortValue: (c) => COMPANY_LABELS[c.company] ?? c.company, render: (c) => escapeHtml(COMPANY_LABELS[c.company] ?? c.company) },
      { key: "rate", label: "Revised per 1,000 discharges", align: "right", sortValue: (c) => c.rate_per_1000 ?? -1, render: (c) => (c.rate_per_1000 === null ? "&mdash;" : `${c.rate_per_1000.toFixed(1)} <span class="muted-inline">(${c.rate_revised.toLocaleString()} of ${c.rate_discharges.toLocaleString()})</span>`) },
      count("shorter", "Shorter"),
      count("longer", "Longer"),
      count("moved", "Same duration"),
      count("withdrawn", "Withdrawn"),
      { key: "monitors", label: "Monitors affected", align: "right", sortValue: (c) => c.monitors_revised, render: (c) => `${c.monitors_revised.toLocaleString()} of ${c.monitors.toLocaleString()}` },
    ],
  });
  renderSortableTable(root.querySelector<HTMLElement>("#revisions-list-table")!, {
    rows: b.revisions,
    initialSort: { key: "seen", dir: "desc" },
    emptyMessage: `No revised times found in polls from ${periodText(b, "all")}.`,
    onRowClick: (r) => cb.onInspect(r.asset_uid),
    rowTitle: (r) => `Show ${r.site_name ?? r.source_asset_id} on the map`,
    columns: [
      { key: "seen", label: "Change seen (UK)", sortValue: (r) => r.observed_at_utc, render: (r) => escapeHtml(formatUkDateTime(r.observed_at_utc)) },
      { key: "company", label: "Company", sortValue: (r) => COMPANY_LABELS[r.company] ?? r.company, render: (r) => escapeHtml(COMPANY_LABELS[r.company] ?? r.company) },
      { key: "site", label: "Monitor", sortValue: (r) => r.site_name ?? r.source_asset_id, render: (r) => escapeHtml(r.site_name ?? r.source_asset_id) },
      { key: "old", label: "Before (UK)", sortValue: (r) => r.old_start_utc, render: (r) => rangeText(r.old_start_utc, r.old_end_utc) },
      { key: "new", label: "After (UK)", render: (r) => (r.effect === "withdrawn" ? "Withdrawn" : rangeText(r.new_start_utc, r.new_end_utc)) },
      { key: "effect", label: "Effect", sortValue: (r) => EFFECT_SHORT[r.effect], render: (r) => `${changeText(r)}${r.reversed_at_utc ? " (changed back)" : ""}` },
    ],
  });
  root.querySelector("#revisions-show-map")?.addEventListener("click", cb.onShowMap);
}
