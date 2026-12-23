// UK coastal and bathing waters view (#coast), built from data already
// exported: monitor status and water type, designated waters, annual returns
// and the UK tidal-persistence audit. No new modelling. The Solent study
// remains as a case study (#coastal).

import { countCell } from "./annualCounts";
import { type Finding, findingsBlockHtml } from "./findings";
import { COMPANY_LABELS, escapeHtml, formatRelativeAge, formatUkDateTime, tierTag } from "./format";
import { renderSortableTable } from "./table";
import type { EntityKind, ForensicAuditSummary, OutfallFeature, OutfallGeoJSON } from "./types";

const COASTAL_TYPES = new Set(["coastal_sea", "estuary_tidal"]);
const pct = (a: number, b: number) => (b > 0 ? `${((a / b) * 100).toFixed(1)}%` : "—");
const splitNames = (v?: string | null) =>
  (v ?? "")
    .split(";")
    .map((x) => x.trim())
    .filter(Boolean);

interface WaterRow {
  name: string;
  kind: EntityKind;
  monitors: number;
  discharging: number;
  recent: number;
  offline: number;
}

export function renderUkCoastView(opts: {
  root: HTMLElement;
  outfalls: OutfallGeoJSON;
  audit: ForensicAuditSummary | null;
  observedIso: string | null;
  onOpenMonitor: (uid: string) => void;
  onOpenPlace: (kind: EntityKind, name: string) => void;
  onOpenCompany: (company: string) => void;
  onOpenModelMap: () => void;
}): void {
  const { root, outfalls, audit } = opts;
  const all = outfalls.features;
  const coastal = all.filter((f) => COASTAL_TYPES.has(f.properties.rc ?? ""));
  const count = (fs: OutfallFeature[], s: string) => fs.filter((f) => f.properties.s === s).length;
  const latestYear = Math.max(0, ...coastal.map((f) => f.properties.ey ?? 0));
  const withReturn = coastal.filter((f) => f.properties.ey === latestYear && f.properties.eh !== null && f.properties.eh !== undefined);
  const meanHours = withReturn.length ? withReturn.reduce((a, f) => a + (f.properties.eh ?? 0), 0) / withReturn.length : 0;

  // Bathing and shellfish waters, from every monitor linked to one (coastal or not:
  // bathing waters are also fed by rivers).
  const waters = new Map<string, WaterRow>();
  for (const f of all) {
    const p = f.properties;
    for (const [kind, names] of [
      ["beach", splitNames(p.bw)],
      ["shellfish", splitNames(p.sf)],
    ] as Array<[EntityKind, string[]]>) {
      for (const name of names) {
        const key = `${kind}:${name.toLowerCase()}`;
        const row = waters.get(key) ?? { name, kind, monitors: 0, discharging: 0, recent: 0, offline: 0 };
        row.monitors += 1;
        if (p.s === "discharging") row.discharging += 1;
        else if (p.s === "recent_48h") row.recent += 1;
        else if (p.s === "offline") row.offline += 1;
        waters.set(key, row);
      }
    }
  }
  const waterRows = [...waters.values()];
  const active = waterRows.filter((w) => w.discharging > 0);
  const bathingActive = active.filter((w) => w.kind === "beach").length;
  const shellfishActive = active.filter((w) => w.kind === "shellfish").length;
  const bathingTotal = waterRows.filter((w) => w.kind === "beach").length;
  const shellfishTotal = waterRows.filter((w) => w.kind === "shellfish").length;

  const findings: Finding[] = [
    {
      text: `${coastal.length.toLocaleString()} of ${all.length.toLocaleString()} monitors (${pct(coastal.length, all.length)}) discharge to the sea, an estuary or a tidal harbour.`,
      tier: "Derived",
    },
    {
      text: `${count(coastal, "discharging").toLocaleString()} of them were discharging at the latest observation, and ${count(coastal, "recent_48h").toLocaleString()} more had stopped in the previous 48 h.`,
      tier: "Observed",
    },
    {
      text: `${bathingActive} of ${bathingTotal} bathing waters and ${shellfishActive} of ${shellfishTotal} shellfish waters had a directly linked monitor discharging at the latest observation.`,
      tier: "Observed",
    },
  ];
  if (audit && audit.coastal_events_analyzed > 0) {
    findings.push({
      text: `${audit.coastal_events_spanning_full_tidal_cycle.toLocaleString()} of ${audit.coastal_events_analyzed.toLocaleString()} coastal discharge events in the polling history (${pct(audit.coastal_events_spanning_full_tidal_cycle, audit.coastal_events_analyzed)}) lasted at least one full tidal cycle of about 12.4 h.`,
      tier: "Derived",
    });
  }
  if (withReturn.length) {
    findings.push({
      text: `In ${latestYear} these coastal and estuarine monitors discharged for ${meanHours.toFixed(1)} h each on average (${withReturn.length.toLocaleString()} monitors with an annual return).`,
      tier: "Reported",
    });
  }

  // Per company
  const byCompany = new Map<string, OutfallFeature[]>();
  for (const f of coastal) byCompany.set(f.properties.c, [...(byCompany.get(f.properties.c) ?? []), f]);
  const companyRows = [...byCompany.entries()].map(([c, fs]) => {
    const yr = fs.filter((f) => f.properties.ey === latestYear && f.properties.eh != null);
    return {
      company: c,
      monitors: fs.length,
      discharging: count(fs, "discharging"),
      recent: count(fs, "recent_48h"),
      offline: count(fs, "offline"),
      perMonitor: yr.length ? yr.reduce((a, f) => a + (f.properties.eh ?? 0), 0) / yr.length : null,
    };
  });

  const topMonitors = [...withReturn].sort((a, b) => (b.properties.eh ?? 0) - (a.properties.eh ?? 0)).slice(0, 15);
  const observed = opts.observedIso
    ? ` ${tierTag("Observed")} Status at the latest observation, ${escapeHtml(formatUkDateTime(opts.observedIso))} (${escapeHtml(formatRelativeAge(opts.observedIso))}).`
    : "";

  root.innerHTML = `
    <div class="card-head" style="margin-bottom:0.75rem">
      <h2 style="margin:0">UK coastal and bathing waters</h2>
      <span class="scope-badge">All UK water companies &middot; sea, estuaries and tidal harbours</span>
    </div>
    ${findingsBlockHtml({
      scope:
        "Every UK monitor whose receiving water is the sea, an estuary or a tidal harbour, and every bathing or shellfish water linked to a monitor. For the 2020–23 Southern Water deep dive see the Solent coastal case study.",
      findings,
    })}

    <div class="table-card">
      <div class="card-head">
        <div>
          <h2 class="profile-h2">Bathing and shellfish waters with a linked monitor discharging</h2>
          <p class="footnote">Counts monitors whose records name the water, and some within 2 km of a designated bathing water whose records name none. Monitors upstream on rivers are not included. Not discharging does not mean the water is safe.${observed}</p>
        </div>
        <button type="button" class="btn-ghost btn-sm" id="coast-model-map">See the spread estimate on the map</button>
      </div>
      <div id="coast-waters-table"></div>
    </div>

    <div class="table-card">
      <div class="card-head">
        <h2 class="profile-h2">Coastal and estuarine monitors by water company</h2>
        <span class="card-hint">Select a company for its profile</span>
      </div>
      <div id="coast-company-table"></div>
    </div>

    <div class="table-card">
      <div class="card-head">
        <h2 class="profile-h2">Coastal and estuarine monitors with the most spill hours, ${latestYear || "latest year"}</h2>
        <span class="card-hint">${tierTag("Reported")} Select a monitor for its page</span>
      </div>
      <div id="coast-top-table"></div>
    </div>
  `;

  renderSortableTable<WaterRow>(document.getElementById("coast-waters-table")!, {
    rows: active,
    initialSort: { key: "discharging", dir: "desc" },
    emptyMessage: "No bathing or shellfish water had a linked monitor discharging at the latest observation.",
    onRowClick: (w) => opts.onOpenPlace(w.kind, w.name),
    rowTitle: (w) => `Open ${w.name}`,
    columns: [
      { key: "name", label: "Water", sortValue: (w) => w.name, render: (w) => `<span class="row-link">${escapeHtml(w.name)}</span>` },
      { key: "kind", label: "Type", sortValue: (w) => w.kind, render: (w) => (w.kind === "beach" ? "Bathing water" : "Shellfish water") },
      { key: "monitors", label: "Monitors", align: "right", sortValue: (w) => w.monitors, render: (w) => w.monitors.toLocaleString() },
      { key: "discharging", label: "Discharging", align: "right", sortValue: (w) => w.discharging, render: (w) => `<span class="status-text-discharging">${w.discharging}</span>` },
      { key: "recent", label: "Recent ≤48 h", align: "right", sortValue: (w) => w.recent, render: (w) => `<span class="status-text-recent">${w.recent}</span>` },
      { key: "offline", label: "Offline", align: "right", sortValue: (w) => w.offline, render: (w) => `<span class="status-text-offline">${w.offline}</span>` },
    ],
  });

  renderSortableTable(document.getElementById("coast-company-table")!, {
    rows: companyRows,
    initialSort: { key: "discharging", dir: "desc" },
    onRowClick: (r) => opts.onOpenCompany(r.company),
    rowTitle: (r) => `Open the ${COMPANY_LABELS[r.company] ?? r.company} profile`,
    columns: [
      { key: "company", label: "Water company", sortValue: (r) => COMPANY_LABELS[r.company] ?? r.company, render: (r) => `<span class="row-link">${escapeHtml(COMPANY_LABELS[r.company] ?? r.company)}</span>` },
      { key: "monitors", label: "Monitors", align: "right", sortValue: (r) => r.monitors, render: (r) => r.monitors.toLocaleString() },
      { key: "discharging", label: "Discharging", align: "right", sortValue: (r) => r.discharging, render: (r) => `<span class="status-text-discharging">${r.discharging}</span>` },
      { key: "recent", label: "Recent ≤48 h", align: "right", sortValue: (r) => r.recent, render: (r) => `<span class="status-text-recent">${r.recent}</span>` },
      { key: "offline", label: "Offline", align: "right", sortValue: (r) => r.offline, render: (r) => `<span class="status-text-offline">${r.offline}</span>` },
      { key: "per", label: `Hours / monitor (${latestYear})`, align: "right", sortValue: (r) => r.perMonitor ?? -1, render: (r) => (r.perMonitor === null ? "&mdash;" : r.perMonitor.toFixed(1)) },
    ],
  });

  renderSortableTable<OutfallFeature>(document.getElementById("coast-top-table")!, {
    rows: topMonitors,
    initialSort: { key: "hours", dir: "desc" },
    onRowClick: (f) => opts.onOpenMonitor(f.properties.u),
    rowTitle: (f) => `Open ${f.properties.n}`,
    columns: [
      { key: "name", label: "Monitor", sortValue: (f) => f.properties.n, render: (f) => `<span class="row-link">${escapeHtml(f.properties.n)}</span>` },
      { key: "company", label: "Company", sortValue: (f) => f.properties.c, render: (f) => escapeHtml(COMPANY_LABELS[f.properties.c] ?? f.properties.c) },
      { key: "water", label: "Receiving water", sortValue: (f) => f.properties.w, render: (f) => escapeHtml(f.properties.w) },
      { key: "spills", label: "Counted spills", align: "right", sortValue: (f) => f.properties.es ?? -1, render: (f) => escapeHtml(countCell(f.properties.es, f.properties.ee)) },
      { key: "hours", label: "Hours", align: "right", sortValue: (f) => f.properties.eh ?? -1, render: (f) => (f.properties.eh ?? 0).toLocaleString() },
    ],
  });

  document.getElementById("coast-model-map")?.addEventListener("click", opts.onOpenModelMap);
}
