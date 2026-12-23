// Monitor and Company profile pages (#monitor?id=…, #company?id=…).
//
// Both share one section order: Now, History, Reliability, Method and data
// (docs/design/ux-review-2026-12-21.md, finding 1). The status summary is
// shared with the map popup so the two never say different things.

import { countPhrase, workingPhrase } from "./annualCounts";
import { mountBarChart } from "./charts";
import { mountDayStrip } from "./dayStrip";
import { limitsCardHtml, rainNoteHtml, ukRainDiff } from "./context";
import { copyCitation, downloadCsv } from "./exportUtils";
import {
  COMPANY_LABELS,
  RECEPTOR_LABELS,
  SENSOR_TYPE_LABELS,
  STATUS_META,
  VINTAGE_COHORT_LABELS,
  WEATHER_LABELS,
  companyRegulator,
  escapeHtml,
  formatElapsedBetween,
  formatRelativeAge,
  formatUkDateTime,
  leadsToNote,
  ledgerCoverage,
  tierTag,
} from "./format";
import { explainBtn } from "./popover";
import { loadRevisions, monitorRevisionsHtml } from "./revisions";
import { renderSortableTable } from "./table";
import type {
  CompanyHistoryShard,
  DisplayState,
  EATrends,
  EntityKind,
  OutfallGeoJSON,
  OutfallHistoryEntry,
  OutfallProps,
  SummaryStats,
  UkAnnualRainfallYear,
} from "./types";
import {
  renderUpstreamTable,
  upstreamCardHtml,
  upstreamLineHtml,
  wireUpstreamLinks,
  type UpstreamRow,
} from "./upstream";

/** Polls run every 15 minutes; beyond an hour a "live" duration would mislead. */
export const STALE_OBSERVATION_MS = 60 * 60 * 1000;

export function isObservationStale(observedIso: string | null | undefined, now = Date.now()): boolean {
  if (!observedIso) return false;
  const t = new Date(observedIso).getTime();
  return !Number.isNaN(t) && now - t > STALE_OBSERVATION_MS;
}

/** Status of a monitor when its feed last listed it, as the end of a sentence. */
const LAST_KNOWN: Record<DisplayState, string> = {
  discharging: ", when it was discharging",
  recent_48h: ", when it was not discharging",
  not_discharging: ", when it was not discharging",
  offline: ", when it was offline",
};

/**
 * Plain status summary for one monitor. `durationHtml` is the running
 * duration (the map popup passes a span it updates every second).
 */
export function monitorNowHtml(
  props: OutfallProps,
  opts: { durationHtml: string; observedIso: string | null; stale: boolean }
): string {
  const { durationHtml, observedIso, stale } = opts;
  const staleNote =
    stale && observedIso
      ? ` <span class="drawer-stale-note">At the latest observation, ${escapeHtml(formatUkDateTime(observedIso))} (${escapeHtml(formatRelativeAge(observedIso))}). Newer data is not loaded.</span>`
      : "";
  const lastStop = props.le
    ? `Last discharge stopped ${escapeHtml(formatUkDateTime(props.le))} <span class="muted-inline">(${escapeHtml(formatRelativeAge(props.le))})</span>.`
    : "";
  if (props.s === "discharging") {
    return `<p class="drawer-now-lead">Discharging since ${escapeHtml(formatUkDateTime(props.ls ?? props.ss))}</p>
      <p class="drawer-now-sub">${stale ? "Had been running for" : "Ongoing for"} ${durationHtml}.${staleNote}</p>`;
  }
  if (props.lo) {
    return `<p class="drawer-now-lead">No data in the latest poll</p>
      <p class="drawer-now-sub">Whether it is discharging is unknown. The company feed last listed it on ${escapeHtml(formatUkDateTime(props.lo))} <span class="muted-inline">(${escapeHtml(formatRelativeAge(props.lo))})</span>${props.los ? LAST_KNOWN[props.los] : ""}. ${lastStop}${staleNote}</p>`;
  }
  if (props.s === "offline") {
    return `<p class="drawer-now-lead">Offline since ${escapeHtml(formatUkDateTime(props.ss))}</p>
      <p class="drawer-now-sub">No data for ${durationHtml}. The monitor's status is unknown. ${lastStop}${staleNote}</p>`;
  }
  const elapsed = formatElapsedBetween(props.ls, props.le);
  const lead = props.le ? `Last discharge stopped ${escapeHtml(formatRelativeAge(props.le))}` : "Not discharging";
  const sub = props.le
    ? `Stopped ${escapeHtml(formatUkDateTime(props.le))}${elapsed ? ` after ${escapeHtml(elapsed)}` : ""}.`
    : "The company feed gives no recent discharge end time.";
  return `<p class="drawer-now-lead">${lead}</p>
    <p class="drawer-now-sub">${sub} Not discharging does not mean the water is safe.${staleNote}</p>`;
}

/** Duration for a monitor's current state, stopping at the latest observation when stale. */
export function monitorDurationText(props: OutfallProps, observedIso: string | null): string {
  const anchor = props.s === "discharging" ? props.ls ?? props.ss : props.s === "offline" ? props.ss : null;
  if (!anchor) return "";
  const end = isObservationStale(observedIso) ? observedIso : null;
  return formatElapsedBetween(anchor, end);
}

/** Match the annual-return company name ("Dwr Cymru Welsh Water") to a feed slug ("welsh_water"). */
export function eaCompanyNameFor(slug: string, names: Iterable<string>): string | null {
  const flat = (s: string) => s.toLowerCase().replace(/[^a-z]/g, "");
  const target = flat(slug);
  const label = COMPANY_LABELS[slug];
  let partial: string | null = null;
  for (const n of names) {
    if (label && n.toLowerCase() === label.toLowerCase()) return n;
    if (!partial && flat(n).includes(target)) partial = n;
  }
  return partial;
}

/** Some records list several waters in one field ("A; B; C"): one link each. Names can hold commas. */
function placeLinks(kind: EntityKind, names: string): string {
  return names
    .split(/;\s*/)
    .map((n) => n.trim())
    .filter(Boolean)
    .map((n) => placeLink(kind, n))
    .join("; ");
}

function placeLink(kind: EntityKind, name: string): string {
  return `<button type="button" class="popover-link profile-place-link" data-ekind="${kind}" data-ename="${escapeHtml(name)}">${escapeHtml(name)}</button>`;
}

function hours(h: number | null | undefined): string {
  return h === null || h === undefined ? "&mdash;" : `${h.toLocaleString(undefined, { maximumFractionDigits: 1 })} h`;
}

function minutesAsHours(mins: number | null | undefined): string {
  return mins === null || mins === undefined ? "&mdash;" : `${(mins / 60).toFixed(1)} h`;
}

/** The table equivalent of the chart's rainfall strip. */
function rainPct(rows: UkAnnualRainfallYear[] | undefined, year: number): string {
  const diff = ukRainDiff(rows, year);
  return diff === null ? "&mdash;" : (100 + diff).toFixed(1);
}

export interface ProfileCallbacks {
  onShowMonitorOnMap: (uid: string) => void;
  onShowCompanyOnMap: (company: string) => void;
  onOpenCompany: (company: string) => void;
  onOpenMonitor: (uid: string) => void;
  onOpenPlace: (kind: EntityKind, name: string) => void;
  onCopyLink: (btn: HTMLButtonElement) => void;
}

function wirePlaceLinks(root: HTMLElement, cb: ProfileCallbacks): void {
  root.querySelectorAll<HTMLButtonElement>(".profile-place-link").forEach((b) => {
    b.addEventListener("click", () => {
      const kind = b.dataset.ekind as EntityKind | undefined;
      const name = b.dataset.ename;
      if (kind && name) cb.onOpenPlace(kind, name);
    });
  });
  root.querySelectorAll<HTMLButtonElement>(".profile-company-link").forEach((b) => {
    b.addEventListener("click", () => {
      if (b.dataset.company) cb.onOpenCompany(b.dataset.company);
    });
  });
}

// ─── Monitor ────────────────────────────────────────────────────────────────

export function renderMonitorProfile(opts: {
  root: HTMLElement;
  props: OutfallProps | null;
  uid: string;
  history: OutfallHistoryEntry | null;
  shard: CompanyHistoryShard | null;
  stats: SummaryStats | null;
  observedIso: string | null;
  buildIso: string | null;
  /** Overflows upstream; null when not on the river network, undefined when the file failed to load. */
  upstream?: UpstreamRow[] | null;
  rainfall?: UkAnnualRainfallYear[];
  callbacks: ProfileCallbacks;
}): void {
  const { root, props, uid, history, shard, stats, observedIso, buildIso, upstream, rainfall, callbacks: cb } = opts;
  if (!props) {
    root.innerHTML = `<div class="info-card">No monitor with ID <code>${escapeHtml(uid)}</code> is in the current snapshot. It may have been removed from the company feed. <a href="#live">Open the live map</a>.</div>`;
    return;
  }

  const companyLabel = COMPANY_LABELS[props.c] ?? props.c;
  const reg = companyRegulator(props.c);
  const stale = isObservationStale(observedIso);
  const nowHtml = monitorNowHtml(props, {
    durationHtml: escapeHtml(monitorDurationText(props, observedIso)),
    observedIso,
    stale,
  });
  const receptorLabel = props.rc ? RECEPTOR_LABELS[props.rc] ?? props.rc : null;

  const whereRows = [
    `<tr><th>Receiving water</th><td>${escapeHtml(props.w)}${props.crw && props.crw.toLowerCase() !== props.w.toLowerCase() ? ` <span class="muted-inline">(permit: ${escapeHtml(props.crw)})</span>` : ""}</td></tr>`,
    receptorLabel ? `<tr><th>Water type ${explainBtn("hydro_receptors")}</th><td>${escapeHtml(receptorLabel)}</td></tr>` : "",
    props.bw ? `<tr><th>Bathing water</th><td>${placeLinks("beach", props.bw)}</td></tr>` : "",
    props.sf ? `<tr><th>Shellfish water</th><td>${placeLinks("shellfish", props.sf)}</td></tr>` : "",
    !props.bw && !props.sf && props.dbw
      ? `<tr><th>Leads to bathing or shellfish water ${explainBtn("leads_to_water")}</th><td>${escapeHtml(props.dbw)}${leadsToNote(props.dmk) ? ` <span class="muted-inline">(${leadsToNote(props.dmk)})</span>` : ""}</td></tr>`
      : "",
    props.rn
      ? `<tr><th>River routing ${explainBtn("river_transport_model")}</th><td>${placeLink("river", props.rn)}${props.rk !== null && props.rk !== undefined ? ` <span class="muted-inline">(${props.rk.toFixed(1)} km${props.th !== null && props.th !== undefined ? `, about ${props.th.toFixed(1)} h` : ""} to sea)</span>` : ""}</td></tr>`
      : "",
    props.co ? `<tr><th>Constituency</th><td>${placeLink("constituency", props.co)}</td></tr>` : "",
    props.ao?.length ? `<tr><th>AONB / landscape</th><td>${props.ao.map((a) => placeLink("aonb", a)).join(", ")}</td></tr>` : "",
  ].join("");

  // Annual returns: [year, spills, hours, edm_pct], then [events, days with data] for Scottish Water
  const ea = [...(history?.ea ?? [])].sort((a, b) => a[0] - b[0]);
  const latestEa = ea[ea.length - 1];
  const historyTitle = latestEa
    ? `${escapeHtml(props.n)} discharged for ${hours(latestEa[2])} in ${latestEa[0]}`
    : "Annual returns";

  const reportsEvents = ea.some((r) => r[4] !== undefined);
  const workingKnown = ea.some((r) => r[3] !== null);
  const lowUptimeYears = ea.filter(([, , , pct]) => pct !== null && pct < 90).map(([y]) => y);
  const sensorLabel = props.st ? SENSOR_TYPE_LABELS[props.st] ?? props.st : null;
  const offlinePeriods = history?.off ?? [];
  const ledger = ledgerCoverage(stats);

  root.innerHTML = `
    <div class="table-card profile-card">
      <div class="card-head">
        <div>
          <button type="button" class="btn-ghost btn-xs profile-company-link" data-company="${escapeHtml(props.c)}">&larr; ${escapeHtml(companyLabel)}</button>
          <h2 class="profile-title">${escapeHtml(props.n)}</h2>
          <p class="footnote profile-sub">Storm overflow monitor &middot; ${escapeHtml(companyLabel)} &middot; Feed ID <code>${escapeHtml(props.id)}</code> &middot; <span class="badge ${escapeHtml(props.s)}">${escapeHtml(STATUS_META[props.s].label)}</span></p>
        </div>
        <div class="trends-controls">
          <button type="button" class="btn-primary btn-sm" id="profile-show-map">Show on live map</button>
          <button type="button" class="btn-ghost btn-sm" id="profile-copy-link">Copy link</button>
          <button type="button" class="btn-ghost btn-sm" id="profile-copy-cite">Copy citation</button>
        </div>
      </div>

      <section class="drawer-now drawer-now-${escapeHtml(props.s)} place-now" aria-label="Right now">${nowHtml}
        <p class="drawer-now-sub upstream-line">${upstream === undefined ? "Upstream could not be loaded. Refresh to try again." : upstreamLineHtml("monitor", upstream)}</p>
      </section>

      <h3 class="profile-section-head">Where it discharges</h3>
      <table class="drawer-table profile-table">${whereRows}</table>
    </div>

    ${upstream?.length ? upstreamCardHtml("monitor", "Upstream overflows", upstream.length, "profile-upstream-table") : ""}

    ${limitsCardHtml()}

    <div class="chart-card">
      <div class="card-head">
        <div>
          <h2 class="profile-h2">${historyTitle}</h2>
          <p class="footnote">Discharge hours by year, ${escapeHtml(reg)} annual returns ${explainBtn(reportsEvents ? "scottish_events" : "spills_12_24h")}. ${tierTag("Reported")}</p>
        </div>
      </div>
      <div id="profile-annual-chart">${ea.length ? "" : `<p class="muted-inline">No annual returns are matched to this monitor.</p>`}</div>
      ${rainNoteHtml(rainfall, ea.map(([y]) => y))}
      <div id="profile-annual-table"></div>
    </div>

    <div class="table-card">
      <div class="card-head">
        <h2 class="profile-h2">Recorded events in the polling history</h2>
        <span class="card-hint">${tierTag("Derived")} Reconstructed from 15-minute polls</span>
      </div>
      <div id="profile-day-strip"></div>
      <div id="profile-events-table"></div>
      <h3 class="profile-section-head">Revised times ${explainBtn("timestamp_revisions")} ${tierTag("Derived")}</h3>
      <div id="profile-revisions"><p class="muted-inline">Loading revised times&hellip;</p></div>
    </div>

    <div class="table-card">
      <div class="card-head">
        <h2 class="profile-h2">Reliability</h2>
      </div>
      <table class="drawer-table profile-table">
        <tr><th>Years with monitor working under 90% ${explainBtn("edm_fault_reason")}</th><td>${lowUptimeYears.length ? lowUptimeYears.join(", ") : workingKnown ? "None" : "&mdash;"}${reportsEvents ? ` <span class="muted-inline">Scottish Water reports days with data instead</span>` : ""}${props.frt ? ` <span class="muted-inline">(latest reason: ${escapeHtml(props.frt)})</span>` : ""}</td></tr>
        <tr><th>Offline periods recorded ${explainBtn("potential_pollution_hours")}</th><td>${offlinePeriods.length.toLocaleString()}${offlinePeriods.length ? ` <span class="muted-inline">(${offlinePeriods.filter((o) => o[3] === 1).length} straight after a discharge)</span>` : ""}${!ledger.sufficient ? ` <span class="muted-inline">${escapeHtml(ledger.reason)}</span>` : ""}</td></tr>
        <tr><th>Monitor installed ${explainBtn("edm_vintage")}</th><td>${props.cl ? `${escapeHtml(props.cl)}${props.cc && VINTAGE_COHORT_LABELS[props.cc] ? ` <span class="muted-inline">(${escapeHtml(VINTAGE_COHORT_LABELS[props.cc])})</span>` : ""}` : "&mdash;"}</td></tr>
        <tr><th>Sensor hardware ${explainBtn("sensor_hardware_eir")}</th><td>${sensorLabel ? escapeHtml(sensorLabel) : `<span class="muted-inline">Undisclosed (EIR required)</span>`}</td></tr>
      </table>
      <div id="profile-offline-table"></div>
    </div>

    <div class="table-card">
      <div class="card-head"><h2 class="profile-h2">Method and data</h2></div>
      <table class="drawer-table profile-table">
        <tr><th>Permit ${explainBtn("dwf_consent")}</th><td>${escapeHtml(props.p ?? "Not matched")}${props.dwf ? ` ${tierTag("Reported")} <span class="muted-inline">DWF ${props.dwf.toLocaleString()} m&sup3;/d</span>` : ""}</td></tr>
        ${props.at ? `<tr><th>Asset type</th><td>${escapeHtml(props.at)}</td></tr>` : ""}
        ${props.cdm !== undefined && props.cdm !== null && props.cdm > 500 ? `<tr><th>Distance from permit location ${explainBtn("consent_coord_discrepancy")}</th><td>${tierTag("Derived")} ${Math.round(props.cdm).toLocaleString()} m from permit grid reference</td></tr>` : ""}
        <tr><th>Status since</th><td>${escapeHtml(formatUkDateTime(props.ss))}</td></tr>
        <tr><th>Polling history</th><td>${shard?.ledger_start_utc ? `${escapeHtml(formatUkDateTime(shard.ledger_start_utc))} to ${escapeHtml(formatUkDateTime(shard.ledger_end_utc))}` : "&mdash;"}</td></tr>
      </table>
      <div class="chart-actions">
        <span class="muted-inline">How this was made: <a href="#methods">Methods and data</a></span>
        ${history?.ev?.length ? `<button type="button" class="btn-ghost btn-xs" id="profile-events-csv">Download events (CSV)</button>` : ""}
        <a class="btn-ghost btn-xs" href="./data/history/${encodeURIComponent(props.c)}.json" download>Download ${escapeHtml(companyLabel)} history (JSON)</a>
      </div>
    </div>
  `;

  const upstreamTable = document.getElementById("profile-upstream-table");
  if (upstreamTable && upstream) renderUpstreamTable(upstreamTable, "monitor", upstream, cb.onOpenMonitor);
  wireUpstreamLinks(root, cb.onOpenMonitor);

  const chartEl = document.getElementById("profile-annual-chart");
  if (chartEl && ea.length) {
    mountBarChart(chartEl, {
      data: ea.map(([y, sp, hr, pct, events, days]) => ({
        label: String(y),
        value: hr ?? 0,
        readout: `${y} · ${hours(hr).replace("&mdash;", "no data")}, ${countPhrase(sp, events)}, ${workingPhrase(pct, days)}`,
      })),
      color: "var(--accent)",
      label: `${props.n}: discharge hours by year`,
      yUnit: "Hours",
      rainDiffs: ea.map(([y]) => ukRainDiff(rainfall, y)),
    });
  }

  const annualTable = document.getElementById("profile-annual-table");
  if (annualTable && ea.length) {
    renderSortableTable(annualTable, {
      rows: ea,
      initialSort: { key: "year", dir: "desc" },
      columns: [
        { key: "year", label: "Year", sortValue: (r) => r[0], render: (r) => String(r[0]) },
        { key: "spills", label: reportsEvents ? "Reported events" : "Counted spills", align: "right", explainKey: reportsEvents ? "scottish_events" : "spills_12_24h", sortValue: (r) => (reportsEvents ? r[4] : r[1]) ?? -1, render: (r) => ((reportsEvents ? r[4] : r[1]) ?? "&mdash;").toLocaleString() },
        { key: "hours", label: "Hours", align: "right", sortValue: (r) => r[2] ?? -1, render: (r) => hours(r[2]) },
        { key: "edm", label: reportsEvents ? "Days with data" : "Monitor working (%)", align: "right", sortValue: (r) => (reportsEvents ? r[5] : r[3]) ?? -1, render: (r) => (reportsEvents ? `${r[5] ?? "&mdash;"}` : r[3] === null ? "&mdash;" : `${r[3]}%`) },
        { key: "rain", label: "UK rainfall (% of average)", align: "right", sortValue: (r) => ukRainDiff(rainfall, r[0]) ?? -100, render: (r) => rainPct(rainfall, r[0]) },
      ],
    });
  }

  const dayStrip = document.getElementById("profile-day-strip");
  if (dayStrip) mountDayStrip(dayStrip, props.n, history, shard);

  const eventsTable = document.getElementById("profile-events-table");
  if (eventsTable) {
    renderSortableTable(eventsTable, {
      rows: history?.ev ?? [],
      initialSort: { key: "start", dir: "desc" },
      emptyMessage: "No discharge events in the polling history for this monitor.",
      limit: 10,
      limitNoun: "discharges",
      columns: [
        { key: "start", label: "Started (UK)", sortValue: (r) => r[0] ?? "", render: (r) => escapeHtml(formatUkDateTime(r[0])) },
        { key: "end", label: "Stopped (UK)", sortValue: (r) => r[1] ?? "", render: (r) => (r[1] ? escapeHtml(formatUkDateTime(r[1])) : props.lo ? "Ongoing when last listed" : "Ongoing at latest poll") },
        { key: "dur", label: "Duration", align: "right", sortValue: (r) => r[2] ?? -1, render: (r) => minutesAsHours(r[2]) },
        { key: "wc", label: "Weather", explainKey: "weather_attribution", sortValue: (r) => r[3] ?? "", render: (r) => (r[3] ? escapeHtml(WEATHER_LABELS[r[3]] ?? r[3]) : "&mdash;") },
      ],
    });
  }

  const revisionsEl = document.getElementById("profile-revisions");
  if (revisionsEl) {
    void loadRevisions().then((b) => {
      revisionsEl.innerHTML = monitorRevisionsHtml(b, uid);
    });
  }

  const offlineTable = document.getElementById("profile-offline-table");
  if (offlineTable && offlinePeriods.length) {
    renderSortableTable(offlineTable, {
      rows: offlinePeriods,
      initialSort: { key: "start", dir: "desc" },
      columns: [
        { key: "start", label: "Offline from (UK)", sortValue: (r) => r[0] ?? "", render: (r) => escapeHtml(formatUkDateTime(r[0])) },
        { key: "dur", label: "Duration", align: "right", sortValue: (r) => r[2], render: (r) => (r[1] ? minutesAsHours(r[2]) : "Ongoing at latest poll") },
        { key: "ctx", label: "Before going offline", sortValue: (r) => r[3], render: (r) => (r[3] ? "Discharging" : "Not discharging") },
      ],
    });
  }

  wirePlaceLinks(root, cb);
  document.getElementById("profile-events-csv")?.addEventListener("click", () => {
    downloadCsv(
      `${props.id}-events.csv`,
      ["started_utc", "stopped_utc", "duration_minutes", "weather_class", "interrupted_by_offline"],
      (history?.ev ?? []).map((r) => [r[0], r[1], r[2], r[3], r[4]])
    );
  });
  document.getElementById("profile-show-map")?.addEventListener("click", () => cb.onShowMonitorOnMap(uid));
  const linkBtn = document.getElementById("profile-copy-link") as HTMLButtonElement | null;
  linkBtn?.addEventListener("click", () => cb.onCopyLink(linkBtn));
  const citeBtn = document.getElementById("profile-copy-cite") as HTMLButtonElement | null;
  citeBtn?.addEventListener("click", () => {
    void copyCitation(
      {
        title: `${props.n} (${companyLabel}, ${props.id}): monitor profile`,
        source: `${companyLabel} storm overflow feed and ${reg} annual returns`,
        tier: "Observed",
        buildDateIso: buildIso,
      },
      citeBtn
    );
  });
}

// ─── Company ────────────────────────────────────────────────────────────────

export function renderCompanyProfile(opts: {
  root: HTMLElement;
  company: string;
  stats: SummaryStats | null;
  trends: EATrends | null;
  outfalls: OutfallGeoJSON | null;
  buildIso: string | null;
  callbacks: ProfileCallbacks;
}): void {
  const { root, company, stats, trends, outfalls, buildIso, callbacks: cb } = opts;
  const row = stats?.companies.find((c) => c.company === company) ?? null;
  const label = COMPANY_LABELS[company] ?? company;
  if (!row) {
    root.innerHTML = `<div class="info-card">No water company with ID <code>${escapeHtml(company)}</code> is in the current snapshot. <a href="#overview">Back to overview</a>.</div>`;
    return;
  }
  const reg = companyRegulator(company);
  const observedIso = stats?.observed_at_utc ?? stats?.generated_at_utc ?? null;
  const ledger = ledgerCoverage(stats);

  const eaNames = new Set((trends?.by_company_year ?? []).map((r) => r.company));
  const eaName = eaCompanyNameFor(company, eaNames);
  const years = (trends?.by_company_year ?? [])
    .filter((r) => r.company === eaName)
    .sort((a, b) => a.year - b.year);
  const latest = years[years.length - 1];
  const perMon = (r: { total_hours: number; assets: number }) => (r.assets > 0 ? r.total_hours / r.assets : 0);

  const topPlaces = (eaName && trends?.top_constituencies_by_company_2025?.[eaName]) || [];
  const topOutfalls = (eaName && trends?.top_outfalls_by_company_2025?.[eaName]) || [];
  // Link annual-return rows to live monitors by exact ID, else by permit when
  // exactly one live monitor of this company holds it. Never by look-alike IDs:
  // Welsh Water's "DCWW_777" and "DCWW777" are different monitors.
  const byId = new Map<string, string>();
  const byPermit = new Map<string, string[]>();
  for (const f of outfalls?.features ?? []) {
    if (f.properties.c !== company) continue;
    byId.set(f.properties.id, f.properties.u);
    const permit = f.properties.p?.trim();
    if (permit) byPermit.set(permit, [...(byPermit.get(permit) ?? []), f.properties.u]);
  }
  const uidFor = (r: { unique_id: string; permit_ref?: string | null }): string | undefined => {
    const exact = byId.get(r.unique_id);
    if (exact) return exact;
    const permit = r.permit_ref?.trim();
    if (!permit || permit.toLowerCase().startsWith("unpermitted")) return undefined;
    const hits = byPermit.get(permit);
    return hits && hits.length === 1 ? hits[0] : undefined;
  };

  const noData = row.offline === row.total;
  const missing = row.not_in_latest_poll ?? 0;
  const tone = row.discharging > 0 ? "discharging" : row.recent_48h > 0 ? "recent_48h" : noData ? "offline" : "not_discharging";
  const nowParts = [
    row.recent_48h > 0 ? `${row.recent_48h.toLocaleString()} more stopped in the last 48 h.` : "",
    row.offline > 0 ? `${row.offline.toLocaleString()} offline / no data (${((row.offline / row.total) * 100).toFixed(1)}%), status unknown.` : "",
    missing > 0 ? `${missing.toLocaleString()} of these ${missing === 1 ? "was" : "were"} missing from the latest poll.` : "",
    "Not discharging does not mean the water is safe.",
  ].filter(Boolean);

  const histTitle = latest
    ? `${escapeHtml(label)} monitors discharged for ${perMon(latest).toFixed(1)} h each on average in ${latest.year}`
    : "Annual returns";

  root.innerHTML = `
    <div class="table-card profile-card">
      <div class="card-head">
        <div>
          <a class="btn-ghost btn-xs" href="#overview">&larr; All water companies</a>
          <h2 class="profile-title">${escapeHtml(label)}</h2>
          <p class="footnote profile-sub">Water company &middot; regulator ${escapeHtml(reg)} &middot; ${row.total.toLocaleString()} monitored storm overflows</p>
        </div>
        <div class="trends-controls">
          <button type="button" class="btn-primary btn-sm" id="company-show-map">Show on live map</button>
          <button type="button" class="btn-ghost btn-sm" id="company-copy-link">Copy link</button>
          <button type="button" class="btn-ghost btn-sm" id="company-copy-cite">Copy citation</button>
        </div>
      </div>
      <section class="drawer-now drawer-now-${tone} place-now" aria-label="Right now">
        <p class="drawer-now-lead">${noData ? `No data from any of its ${row.total.toLocaleString()} monitors` : `${row.discharging.toLocaleString()} of ${row.total.toLocaleString()} monitors discharging`}</p>
        <p class="drawer-now-sub">${escapeHtml(nowParts.join(" "))}
          ${observedIso ? `<span class="place-now-when">${tierTag("Observed")} At the latest observation, ${escapeHtml(formatUkDateTime(observedIso))} (${escapeHtml(formatRelativeAge(observedIso))}).</span>` : ""}
        </p>
      </section>
    </div>

    <div class="chart-card">
      <div class="card-head">
        <div>
          <h2 class="profile-h2">${histTitle}</h2>
          <p class="footnote">Spill hours per monitor, ${escapeHtml(reg)} annual returns. Per monitor because the number of monitors changes between years. ${tierTag("Reported")}</p>
        </div>
      </div>
      <div id="profile-company-chart">${years.length ? "" : `<p class="muted-inline">No annual returns are matched to this company.</p>`}</div>
      ${rainNoteHtml(trends?.uk_rainfall_by_year, years.map((r) => r.year))}
      <div id="profile-company-years"></div>
    </div>

    <div class="table-card">
      <div class="card-head">
        <h2 class="profile-h2">Where it discharges most, ${latest?.year ?? 2025}</h2>
      </div>
      <h3 class="profile-section-head">Constituencies by total spill hours</h3>
      <div id="profile-company-places"></div>
      <h3 class="profile-section-head">Monitors by spill hours</h3>
      <div id="profile-company-outfalls"></div>
    </div>

    <div class="table-card">
      <div class="card-head"><h2 class="profile-h2">Reliability</h2></div>
      <table class="drawer-table profile-table">
        <tr><th>Offline / no data now ${explainBtn("status_offline")}</th><td>${row.offline.toLocaleString()} of ${row.total.toLocaleString()} monitors${missing > 0 ? ` <span class="muted-inline">(${missing.toLocaleString()} missing from the latest poll)</span>` : ""}</td></tr>
        <tr><th>Offline after a spill ${explainBtn("potential_pollution_hours")}</th><td>${ledger.sufficient ? hours(row.potential_pollution_hours ?? 0) : `<span class="muted-inline">Not enough data yet. ${escapeHtml(ledger.reason)}</span>`}</td></tr>
        <tr><th>${latest?.event_assets ? "Average days with data" : "Average time monitors were working"}, ${latest?.year ?? "latest year"} ${explainBtn(latest?.event_assets ? "scottish_events" : "edm_uptime")}</th><td>${latest?.event_assets ? latest.mean_data_days ?? "&mdash;" : latest?.mean_edm_pct !== null && latest?.mean_edm_pct !== undefined ? `${latest.mean_edm_pct}%` : "&mdash;"} ${tierTag("Reported")}</td></tr>
        <tr><th>Latest observation</th><td>${escapeHtml(formatUkDateTime(row.last_observed_utc))}</td></tr>
      </table>
    </div>

    <div class="chart-actions">
      <span class="muted-inline">How this was made: <a href="#methods">Methods and data</a></span>
      <a class="btn-ghost btn-xs" href="./data/summary_stats.json" download>Download summary_stats.json</a>
      <a class="btn-ghost btn-xs" href="./data/ea_trends.json" download>Download ea_trends.json</a>
    </div>
  `;

  const chartEl = document.getElementById("profile-company-chart");
  if (chartEl && years.length) {
    mountBarChart(chartEl, {
      data: years.map((r) => ({
        label: String(r.year),
        value: Math.round(perMon(r) * 10) / 10,
        readout: `${r.year} · ${perMon(r).toFixed(1)} h per monitor across ${r.assets.toLocaleString()} monitors (${r.total_hours.toLocaleString()} h in total)`,
      })),
      color: "var(--accent)",
      label: `${label}: spill hours per monitor by year`,
      yUnit: "Hours / monitor",
      rainDiffs: years.map((r) => ukRainDiff(trends?.uk_rainfall_by_year, r.year)),
    });
  }

  const yearsEl = document.getElementById("profile-company-years");
  if (yearsEl && years.length) {
    renderSortableTable(yearsEl, {
      rows: years,
      initialSort: { key: "year", dir: "desc" },
      columns: [
        { key: "year", label: "Year", sortValue: (r) => r.year, render: (r) => String(r.year) },
        { key: "assets", label: "Monitors", align: "right", sortValue: (r) => r.assets, render: (r) => r.assets.toLocaleString() },
        { key: "per", label: "Hours / monitor", align: "right", sortValue: (r) => perMon(r), render: (r) => perMon(r).toFixed(1) },
        { key: "hours", label: "Total hours", align: "right", sortValue: (r) => r.total_hours, render: (r) => r.total_hours.toLocaleString() },
        { key: "edm", label: latest?.event_assets ? "Average days with data" : "Monitor working (%)", align: "right", sortValue: (r) => (latest?.event_assets ? r.mean_data_days : r.mean_edm_pct) ?? -1, render: (r) => (latest?.event_assets ? `${r.mean_data_days ?? "&mdash;"}` : r.mean_edm_pct === null ? "&mdash;" : `${r.mean_edm_pct}%`) },
        { key: "rain", label: "UK rainfall (% of average)", align: "right", sortValue: (r) => ukRainDiff(trends?.uk_rainfall_by_year, r.year) ?? -100, render: (r) => rainPct(trends?.uk_rainfall_by_year, r.year) },
      ],
    });
  }

  const placesEl = document.getElementById("profile-company-places");
  if (placesEl) {
    renderSortableTable(placesEl, {
      rows: topPlaces,
      initialSort: { key: "hours", dir: "desc" },
      emptyMessage: "No constituency totals for this company.",
      onRowClick: (r) => cb.onOpenPlace("constituency", r.constituency),
      rowTitle: (r) => `Open ${r.constituency}`,
      columns: [
        { key: "name", label: "Constituency", sortValue: (r) => r.constituency, render: (r) => `<span class="row-link">${escapeHtml(r.constituency)}</span>` },
        { key: "assets", label: "Monitors", align: "right", sortValue: (r) => r.assets, render: (r) => r.assets.toLocaleString() },
        { key: "per", label: "Hours / monitor", align: "right", sortValue: (r) => (r.assets ? r.total_hours / r.assets : 0), render: (r) => (r.assets ? (r.total_hours / r.assets).toFixed(1) : "&mdash;") },
        { key: "hours", label: "Total hours", align: "right", sortValue: (r) => r.total_hours, render: (r) => r.total_hours.toLocaleString() },
      ],
    });
  }

  const outfallsEl = document.getElementById("profile-company-outfalls");
  if (outfallsEl) {
    renderSortableTable(outfallsEl, {
      rows: topOutfalls,
      initialSort: { key: "hours", dir: "desc" },
      emptyMessage: "No monitor totals for this company.",
      onRowClick: (r) => {
        const uid = uidFor(r);
        if (uid) cb.onOpenMonitor(uid);
      },
      rowTitle: (r) => (uidFor(r) ? `Open ${r.site_name}` : `${r.site_name} is not matched to a monitor in the live feed`),
      columns: [
        { key: "name", label: "Monitor", sortValue: (r) => r.site_name, render: (r) => (uidFor(r) ? `<span class="row-link">${escapeHtml(r.site_name)}</span>` : `${escapeHtml(r.site_name)} <span class="muted-inline">(not in live feed)</span>`) },
        { key: "place", label: "Constituency", sortValue: (r) => r.constituency ?? "", render: (r) => escapeHtml(r.constituency ?? "—") },
        { key: "spills", label: latest?.event_assets ? "Reported events" : "Counted spills", align: "right", sortValue: (r) => r.spills ?? r.events ?? -1, render: (r) => (r.spills ?? r.events ?? "&mdash;").toLocaleString() },
        { key: "hours", label: "Hours", align: "right", sortValue: (r) => r.hours, render: (r) => hours(r.hours) },
      ],
    });
  }

  wirePlaceLinks(root, cb);
  document.getElementById("company-show-map")?.addEventListener("click", () => cb.onShowCompanyOnMap(company));
  const linkBtn = document.getElementById("company-copy-link") as HTMLButtonElement | null;
  linkBtn?.addEventListener("click", () => cb.onCopyLink(linkBtn));
  const citeBtn = document.getElementById("company-copy-cite") as HTMLButtonElement | null;
  citeBtn?.addEventListener("click", () => {
    void copyCitation(
      {
        title: `${label}: water company profile`,
        source: `${label} storm overflow feed and ${reg} annual returns`,
        tier: "Observed",
        buildDateIso: buildIso,
      },
      citeBtn
    );
  });
}
