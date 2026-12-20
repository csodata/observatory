import "./style.css";
import {
  renderBarChartSvg,
  renderDiurnalChartSvg,
  renderDiurnalComparisonSvg,
  renderTimeSeriesSvg,
  wireChartInteractivity,
} from "./charts";
import {
  COMPANY_LABELS,
  RECEPTOR_COLORS,
  RECEPTOR_LABELS,
  SECTOR_LABELS,
  STATUS_META,
  WEATHER_LABELS,
  companyRegulator,
  escapeHtml,
  formatCompact,
  formatElapsedBetween,
  formatRelativeAge,
  formatUkDateTime,
} from "./format";
import { ObservatoryMap, type FilterResult } from "./map";
import { closePopover, explainBtn, initPopovers, openCustomPopover } from "./popover";
import { renderSortableTable } from "./table";
import { initTheme, onThemeChange } from "./theme";
import type {
  AnomalyReport,
  CoastalScopeConfig,
  CoastalScopeMode,
  CoastalStudy,
  CompanySummary,
  DisplayState,
  EATrends,
  ForensicAuditSummary,
  HydroReceptorsSummary,
  LegacyReaudit,
  OutfallGeoJSON,
  OutfallProps,
  RiverNetworkGeoJSON,
  RiverReachProps,
  SummaryStats,
  TopBasinSummary,
  TracerMode,
  TransportTimeline,
} from "./types";

type TabId = "live" | "forensics" | "trends" | "reaudit" | "coastal" | "methods";
const VALID_TABS = new Set<TabId>(["live", "forensics", "trends", "reaudit", "coastal", "methods"]);

const ALL_STATUSES: DisplayState[] = [
  "discharging",
  "recent_48h",
  "not_discharging",
  "offline",
];

let activeTab: TabId = "live";
let mapInstance: ObservatoryMap | null = null;
let loadedRivers: RiverNetworkGeoJSON | null = null;
let loadedTimeline: TransportTimeline | null = null;
let currentFrameIdx = 0;
let currentTracerMode: TracerMode = "persistent";

function parseRoute(): { tab: TabId; company?: string; outfall?: string } {
  const raw = window.location.hash.replace(/^#/, "");
  const [tabPart, queryPart] = raw.split("?");
  const tab = VALID_TABS.has(tabPart as TabId) ? (tabPart as TabId) : "live";
  const params = new URLSearchParams(queryPart ?? "");
  return {
    tab,
    company: params.get("company") ?? undefined,
    outfall: params.get("outfall") ?? undefined,
  };
}

function updateHash(tab: TabId, params?: Record<string, string | undefined>): void {
  const qs = new URLSearchParams();
  if (params) {
    for (const [k, v] of Object.entries(params)) {
      if (v && v !== "all") qs.set(k, v);
    }
  }
  const str = qs.toString();
  const nextHash = `#${tab}${str ? `?${str}` : ""}`;
  if (window.location.hash !== nextHash) {
    history.replaceState(null, "", nextHash);
  }
}

function activateTab(tab: TabId, syncHash = true): void {
  activeTab = tab;
  closePopover(false);
  document.querySelectorAll<HTMLButtonElement>(".tab").forEach((btn) => {
    const isTarget = btn.dataset.tab === tab;
    btn.classList.toggle("active", isTarget);
    btn.setAttribute("aria-selected", String(isTarget));
  });
  document.querySelectorAll<HTMLElement>(".panel").forEach((panel) => {
    const isTarget = panel.id === `tab-${tab}`;
    panel.classList.toggle("active", isTarget);
    panel.hidden = !isTarget;
  });
  if (tab === "live") {
    requestAnimationFrame(() => mapInstance?.resize());
  } else {
    mapInstance?.setHoveredBasin(null);
  }
  if (syncHash) {
    updateHash(tab);
  }
}

function jumpToMethod(anchorId: string): void {
  activateTab("methods", true);
  requestAnimationFrame(() => {
    const target = document.getElementById(anchorId);
    if (!target) return;
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    target.classList.remove("highlight-pulse");
    void target.offsetWidth;
    target.classList.add("highlight-pulse");
  });
}

function closeDrawer(): void {
  const drawer = document.getElementById("drawer");
  if (!drawer) return;
  drawer.classList.add("hidden");
  mapInstance?.clearSelection();
}

function renderDrawer(props: OutfallProps): void {
  const drawer = document.getElementById("drawer")!;
  drawer.classList.remove("hidden");

  const statusInfo = STATUS_META[props.s];
  const reg = companyRegulator(props.c);
  const eaBlock =
    props.ey !== undefined && props.ey !== null
      ? `<tr>
          <th>${reg} ${escapeHtml(props.ey)} Return ${explainBtn("spills_12_24h")}</th>
          <td>${props.es !== null && props.es !== undefined ? escapeHtml(props.es.toLocaleString()) : "&mdash;"} spills (${props.eh ?? "&mdash;"} hrs, ${props.eu ?? "&mdash;"}% uptime)</td>
        </tr>`
      : "";

  const weatherLabel = props.wc ? WEATHER_LABELS[props.wc] ?? props.wc : null;
  const elapsed =
    props.s === "discharging"
      ? formatElapsedBetween(props.ls)
      : formatElapsedBetween(props.ls, props.le);

  const receptorLabel = props.rc ? RECEPTOR_LABELS[props.rc] ?? props.rc : null;
  const receptorRows = [
    receptorLabel
      ? `<tr><th>Receptor ${explainBtn("hydro_receptors")}</th><td>${escapeHtml(receptorLabel)}</td></tr>`
      : "",
    props.rn
      ? `<tr><th>Snapped River ${explainBtn("river_transport_model")}</th><td>${escapeHtml(props.rn)}${props.rk !== null && props.rk !== undefined ? ` <span class="muted-inline">(${props.rk.toFixed(1)} km${props.th !== null && props.th !== undefined ? `, ~${props.th.toFixed(1)}h` : ""} to sea)</span>` : ""}</td></tr>`
      : "",
    !props.bw && !props.sf && props.dbw
      ? `<tr><th>Feeds Bathing/Shellfish ${explainBtn("coastal_upstream_range")}</th><td>${escapeHtml(props.dbw)}${props.dmk !== null && props.dmk !== undefined ? ` <span class="muted-inline">(mouth ${props.dmk.toFixed(1)} km)</span>` : ""}</td></tr>`
      : "",
    props.bw ? `<tr><th>Bathing Water</th><td>${escapeHtml(props.bw)}</td></tr>` : "",
    props.sf ? `<tr><th>Shellfish Water</th><td>${escapeHtml(props.sf)}</td></tr>` : "",
    weatherLabel
      ? `<tr><th>Weather Class ${explainBtn("weather_attribution")}</th><td><span class="weather-pill weather-${escapeHtml(props.wc)}">${escapeHtml(weatherLabel)}</span></td></tr>`
      : "",
    props.tc !== undefined && props.tc !== null
      ? `<tr><th>M2 Tidal Cycles ${explainBtn("m2_tidal_cycle")}</th><td>${escapeHtml(props.tc)} cycles (~12.42h ea)</td></tr>`
      : "",
  ].join("");

  const startTxt = props.ls
    ? `${escapeHtml(formatUkDateTime(props.ls))}${props.s === "discharging" && elapsed ? ` <span class="muted-inline">(ongoing ${escapeHtml(elapsed)})</span>` : ""}`
    : "&mdash;";
  const stopTxt = props.le
    ? `${escapeHtml(formatUkDateTime(props.le))}${props.s !== "discharging" && elapsed ? ` <span class="muted-inline">(${escapeHtml(elapsed)} duration)</span>` : ""}`
    : "&mdash;";

  drawer.innerHTML = `
    <div class="drawer-head">
      <span class="badge ${escapeHtml(props.s)}">${escapeHtml(statusInfo.label)}</span>
      <button type="button" class="drawer-close" id="drawer-close" aria-label="Close outfall details">&times;</button>
    </div>
    <h3 class="drawer-title">${escapeHtml(props.n)}</h3>
    <p class="drawer-sub">
      ${escapeHtml(COMPANY_LABELS[props.c] ?? props.c)} &middot; ID: <code>${escapeHtml(props.id)}</code>
    </p>
    <div class="drawer-actions">
      <button type="button" class="btn-ghost btn-sm" id="drawer-zoom">Zoom in</button>
      ${props.lk ? `<button type="button" class="btn-ghost btn-sm" id="drawer-trace">Trace to sea</button>` : ""}
      <button type="button" class="btn-ghost btn-sm" id="drawer-copy-link">Copy link</button>
    </div>
    <table class="drawer-table">
      <tr><th>Receiving Water</th><td>${escapeHtml(props.w)}</td></tr>
      <tr><th>Permit</th><td>${escapeHtml(props.p ?? "Not matched")}</td></tr>
      ${props.at ? `<tr><th>Asset Type</th><td>${escapeHtml(props.at)}</td></tr>` : ""}
      ${props.co ? `<tr><th>Constituency</th><td>${escapeHtml(props.co)}</td></tr>` : ""}
      ${eaBlock}
      ${receptorRows}
      <tr><th>Latest Start</th><td>${startTxt}</td></tr>
      <tr><th>Latest Stop</th><td>${stopTxt}</td></tr>
      <tr><th>Status Since</th><td>${escapeHtml(formatUkDateTime(props.ss))}</td></tr>
    </table>
  `;

  document.getElementById("drawer-close")?.addEventListener("click", closeDrawer);
  document.getElementById("drawer-zoom")?.addEventListener("click", () => {
    mapInstance?.zoomToOutfall(props.u);
  });
  document.getElementById("drawer-trace")?.addEventListener("click", () => {
    if (props.lk) mapInstance?.traceOutfallToSea(props.lk, true);
  });
  if (props.lk) {
    mapInstance?.traceOutfallToSea(props.lk, false);
  } else {
    mapInstance?.clearPathToSea();
  }
  document.getElementById("drawer-copy-link")?.addEventListener("click", (e) => {
    const btn = e.currentTarget as HTMLButtonElement;
    const url = new URL(window.location.href);
    url.hash = `#live?outfall=${encodeURIComponent(props.u)}`;
    navigator.clipboard?.writeText(url.toString()).catch(() => {});
    btn.textContent = "Link copied";
    setTimeout(() => {
      btn.textContent = "Copy link";
    }, 1500);
  });
}

function renderReachDrawer(props: RiverReachProps): void {
  const drawer = document.getElementById("drawer")!;
  drawer.classList.remove("hidden");
  mapInstance?.traceOutfallToSea(props.lid, false);

  const tl = loadedTimeline;
  const feat = loadedRivers?.features.find((f) => f.properties.lid === props.lid);
  const fid = feat?.id;
  let seriesHtml = `<p class="muted-inline" style="margin:0.4rem 0">No active 72h spills passed this reach.</p>`;

  if (tl && fid !== undefined) {
    const nFrames = tl.timestamps.length;
    const vals = new Array<number>(nFrames).fill(0);
    for (let t = 0; t < nFrames; t++) {
      const hit = tl.reach_frames[t]?.find((r) => r[0] === fid);
      if (hit) {
        vals[t] =
          currentTracerMode === "bacteria"
            ? hit[1]
            : currentTracerMode === "spill_count"
              ? hit[3]
              : hit[2];
      }
    }
    const maxV = Math.max(...vals);
    if (maxV > 0) {
      const unitLbl =
        currentTracerMode === "spill_count"
          ? "CSOs"
          : currentTracerMode === "bacteria"
            ? "E. coli idx"
            : "Load idx";
      seriesHtml = renderTimeSeriesSvg({
        timestamps: tl.timestamps,
        values: vals,
        activeIdx: currentFrameIdx,
        color: currentTracerMode === "bacteria" ? "var(--amber)" : "var(--red)",
        title: "Aggregate Upstream Pollution Over Time",
        yUnit: unitLbl,
      });
    }
  }

  const contribs = tl?.reach_contributors?.[props.lid] ?? [];
  const contribRows = contribs.length
    ? contribs
        .map(
          (c) => `
          <tr>
            <td><button type="button" class="popover-link reach-cso-link" data-uid="${escapeHtml(c.asset_uid)}">${escapeHtml(c.site_name)}</button></td>
            <td class="num">${c.lag_h.toFixed(1)}h</td>
            <td class="num">${c.share_pct.toFixed(0)}%</td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="3" class="muted-inline">No active upstream CSOs in 72h window.</td></tr>`;

  drawer.innerHTML = `
    <div class="drawer-head">
      <span class="badge recent_48h">River Reach &middot; Order ${escapeHtml(props.ord)}</span>
      <button type="button" class="drawer-close" id="drawer-close" aria-label="Close reach details">&times;</button>
    </div>
    <h3 class="drawer-title">${escapeHtml(props.n)}</h3>
    <p class="drawer-sub">Basin: ${escapeHtml(props.bn)} &middot; ${props.dk.toFixed(1)} km${props.th !== null && props.th !== undefined ? ` (~${props.th.toFixed(1)}h)` : ""} to sea</p>
    <table class="drawer-table">
      ${props.dbw ? `<tr><th>Feeds Bathing/Shellfish ${explainBtn("coastal_upstream_range")}</th><td>${escapeHtml(props.dbw)}${props.dmk !== null && props.dmk !== undefined ? ` <span class="muted-inline">(mouth ${props.dmk.toFixed(1)} km)</span>` : ""}</td></tr>` : ""}
      <tr><th>2025 Upstream Spills</th><td>${escapeHtml((props.as ?? 0).toLocaleString())} (${escapeHtml((props.ah ?? 0).toLocaleString())} hrs)</td></tr>
      <tr><th>Upstream Outfalls</th><td>${escapeHtml((props.ao ?? 0).toLocaleString())}</td></tr>
      <tr><th>72h Peak Load</th><td>${props.pkp.toFixed(2)} (max ${props.ms} concurrent CSOs)</td></tr>
    </table>
    <div style="margin:0.65rem 0">${seriesHtml}</div>
    <div class="table-scroll" style="max-height:170px;overflow-y:auto">
      <table class="mini-table">
        <thead><tr><th>Upstream CSO</th><th class="num">Lag</th><th class="num">Share</th></tr></thead>
        <tbody>${contribRows}</tbody>
      </table>
    </div>
  `;

  document.getElementById("drawer-close")?.addEventListener("click", closeDrawer);
  drawer.querySelectorAll<HTMLButtonElement>(".reach-cso-link").forEach((btn) => {
    btn.addEventListener("click", () => {
      const uid = btn.dataset.uid;
      if (uid) mapInstance?.focusOutfall(uid);
    });
  });
}

function renderReceptorCard(
  data: HydroReceptorsSummary,
  activeReceptor: string,
  onSelectReceptor: (rc: string) => void
): void {
  const card = document.getElementById("receptor-card");
  const root = document.getElementById("receptor-breakdown");
  if (!card || !root) return;
  card.hidden = false;

  const sub = document.getElementById("receptor-card-sub");
  if (sub) {
    sub.textContent = `${data.non_river_inland_assets.toLocaleString()} non-river inland outfalls excluded from river routing`;
  }

  const barSegs = data.breakdown
    .map((b) => {
      const color = RECEPTOR_COLORS[b.receptor_class] ?? "#64748b";
      const label = RECEPTOR_LABELS[b.receptor_class] ?? b.receptor_class;
      return `<span style="width:${b.pct}%;background:${color}" title="${escapeHtml(label)}: ${b.assets.toLocaleString()} (${b.pct}%)"></span>`;
    })
    .join("");

  const rowsHtml = data.breakdown
    .map((b) => {
      const color = RECEPTOR_COLORS[b.receptor_class] ?? "#64748b";
      const label = RECEPTOR_LABELS[b.receptor_class] ?? b.receptor_class;
      const active = activeReceptor === b.receptor_class ? " active" : "";
      return `
        <button type="button" class="receptor-row${active}" data-rc="${escapeHtml(b.receptor_class)}">
          <span class="receptor-row-left">
            <i class="legend-swatch" style="background:${color}"></i>
            <span>${escapeHtml(label)}</span>
          </span>
          <span class="receptor-row-right">${b.assets.toLocaleString()} (${b.pct}%) &middot; ${formatCompact(b.hours_2025)}h</span>
        </button>`;
    })
    .join("");

  root.innerHTML = `
    <div class="stacked-bar" role="img" aria-label="UK CSO breakdown by hydrological receptor">${barSegs}</div>
    <div class="receptor-list">${rowsHtml}</div>
  `;

  root.querySelectorAll<HTMLButtonElement>(".receptor-row").forEach((btn) => {
    btn.addEventListener("click", () => {
      const rc = btn.dataset.rc ?? "all";
      onSelectReceptor(activeReceptor === rc ? "all" : rc);
    });
  });
}

function renderBasinsCard(
  timeline: TransportTimeline,
  onFlyTo: (lon: number, lat: number) => void,
  onHover?: (basin: TopBasinSummary | null) => void
): void {
  const card = document.getElementById("basins-card");
  const root = document.getElementById("basins-table");
  if (!card || !root || !timeline.top_basins.length) return;
  card.hidden = false;

  renderSortableTable<TopBasinSummary>(root, {
    rows: timeline.top_basins.slice(0, 15),
    initialSort: { key: "active_72h_dose", dir: "desc" },
    onRowHover: onHover,
    onRowClick: (b) => {
      if (b.outlet_lon !== null && b.outlet_lat !== null) {
        onFlyTo(b.outlet_lon, b.outlet_lat);
      }
    },
    columns: [
      {
        key: "basin_name",
        label: "River Basin",
        sortValue: (b) => b.basin_name,
        render: (b) => `<span class="row-link">${escapeHtml(b.basin_name)}</span>`,
      },
      {
        key: "max_concurrent_spillers",
        label: "Max CSOs",
        align: "right",
        sortValue: (b) => b.max_concurrent_spillers,
        render: (b) => String(b.max_concurrent_spillers),
      },
      {
        key: "active_72h_dose",
        label: "72h Dose",
        align: "right",
        sortValue: (b) => b.active_72h_dose,
        render: (b) => b.active_72h_dose.toFixed(1),
      },
      {
        key: "annual_2025_hours",
        label: "2025 Hrs",
        align: "right",
        sortValue: (b) => b.annual_2025_hours,
        render: (b) => formatCompact(b.annual_2025_hours),
      },
    ],
  });
}

function renderFreshnessPill(stats: SummaryStats): void {
  const btn = document.getElementById("freshness-btn");
  if (!btn) return;
  const age = formatRelativeAge(stats.generated_at_utc);
  btn.innerHTML = `Snapshot: ${escapeHtml(formatUkDateTime(stats.generated_at_utc))}${age ? ` <span class="muted-inline">(${escapeHtml(age)})</span>` : ""}`;

  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const rows = stats.companies
      .map(
        (c) =>
          `<tr><td>${escapeHtml(COMPANY_LABELS[c.company] ?? c.company)}</td><td>${escapeHtml(
            formatUkDateTime(c.last_observed_utc)
          )}</td></tr>`
      )
      .join("");
    openCustomPopover(
      btn,
      "Snapshot & Poll Freshness",
      `<p class="popover-summary">Static build generated <strong>${escapeHtml(
        formatUkDateTime(stats.generated_at_utc)
      )}</strong>. Scheduled rebuilds run every 6 hours from 15-minute poll archives.</p>
      <div class="table-scroll" style="max-height:220px;overflow-y:auto">
        <table class="mini-table">
          <thead><tr><th>Company</th><th>Latest Observation</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`
    );
  });
}

function renderLiveKpis(stats: SummaryStats, filtered?: FilterResult, isFiltered = false): void {
  const kpi = document.getElementById("kpi-strip")!;
  const total = filtered ? filtered.total : stats.total_monitors;
  const discharging = filtered ? filtered.discharging : stats.total_discharging;
  const recent = filtered ? filtered.recent_48h : stats.total_recent_48h;
  const offline = filtered ? filtered.offline : stats.total_offline;
  const sub = (ukVal: number) =>
    isFiltered ? `<div class="kpi-sub">of ${ukVal.toLocaleString()} UK</div>` : "";

  kpi.innerHTML = `
    <div class="kpi">
      <div class="kpi-label">${isFiltered ? "Matching Monitors" : "UK Monitors"}</div>
      <div class="kpi-value">${total.toLocaleString()}</div>
      ${sub(stats.total_monitors)}
    </div>
    <div class="kpi">
      <div class="kpi-label">Active Discharges ${explainBtn("status_discharging")}</div>
      <div class="kpi-value" style="color:var(--red)">${discharging.toLocaleString()}</div>
      ${sub(stats.total_discharging)}
    </div>
    <div class="kpi">
      <div class="kpi-label">Recent &le;48h ${explainBtn("status_recent_48h")}</div>
      <div class="kpi-value" style="color:var(--amber)">${recent.toLocaleString()}</div>
      ${sub(stats.total_recent_48h)}
    </div>
    <div class="kpi">
      <div class="kpi-label">Offline / No Data ${explainBtn("status_offline")}</div>
      <div class="kpi-value" style="color:var(--purple)">${offline.toLocaleString()}</div>
      ${sub(stats.total_offline)}
    </div>
    <div class="kpi">
      <div class="kpi-label">Companies Reporting ${explainBtn("data_freshness")}</div>
      <div class="kpi-value">${stats.companies.length} / 11</div>
    </div>
  `;
}

function renderCompanyTable(
  stats: SummaryStats,
  activeCompany: string,
  onSelectCompany: (company: string) => void
): void {
  const tbl = document.getElementById("company-table")!;
  renderSortableTable<CompanySummary>(tbl, {
    rows: stats.companies,
    initialSort: { key: "total", dir: "desc" },
    isRowActive: (c) => activeCompany === c.company,
    rowTitle: (c) =>
      activeCompany === c.company
        ? "Click to clear company filter"
        : `Click to filter and zoom to ${COMPANY_LABELS[c.company] ?? c.company}`,
    onRowClick: (c) => {
      onSelectCompany(activeCompany === c.company ? "all" : c.company);
    },
    columns: [
      {
        key: "company",
        label: "Water Company",
        sortValue: (c) => COMPANY_LABELS[c.company] ?? c.company,
        render: (c) =>
          `<span class="row-link">${escapeHtml(COMPANY_LABELS[c.company] ?? c.company)}</span>`,
      },
      {
        key: "total",
        label: "Monitors",
        align: "right",
        sortValue: (c) => c.total,
        render: (c) => c.total.toLocaleString(),
      },
      {
        key: "discharging",
        label: "Discharging",
        align: "right",
        sortValue: (c) => c.discharging,
        render: (c) => `<span style="color:var(--red)">${c.discharging.toLocaleString()}</span>`,
      },
      {
        key: "active_pct",
        label: "Active %",
        align: "right",
        sortValue: (c) => (c.discharging / Math.max(1, c.total)) * 100,
        render: (c) => `${((c.discharging / Math.max(1, c.total)) * 100).toFixed(1)}%`,
      },
      {
        key: "recent_48h",
        label: "Recent ≤48h",
        align: "right",
        sortValue: (c) => c.recent_48h,
        render: (c) => `<span style="color:var(--amber)">${c.recent_48h.toLocaleString()}</span>`,
      },
      {
        key: "not_discharging",
        label: "Not Discharging",
        align: "right",
        sortValue: (c) => c.not_discharging,
        render: (c) => `<span style="color:var(--teal)">${c.not_discharging.toLocaleString()}</span>`,
      },
      {
        key: "offline",
        label: "Offline",
        align: "right",
        sortValue: (c) => c.offline,
        render: (c) => `<span style="color:var(--purple)">${c.offline.toLocaleString()}</span>`,
      },
      {
        key: "offline_pct",
        label: "Offline %",
        align: "right",
        sortValue: (c) => (c.offline / Math.max(1, c.total)) * 100,
        render: (c) => `${((c.offline / Math.max(1, c.total)) * 100).toFixed(1)}%`,
      },
    ],
  });
}

function renderForensicsTab(
  fa: ForensicAuditSummary | null,
  anomaly: AnomalyReport | null,
  onInspectOutfall: (uid: string) => void
): void {
  const root = document.getElementById("forensics-content")!;
  if (!fa && !anomaly) {
    root.innerHTML = `<div class="info-card">Forensic audit and ML anomaly bundles could not be loaded.</div>`;
    return;
  }

  let faHtml = "";
  if (fa) {
    const dry = fa.weather_breakdown["dry_day"] ?? 0;
    const storm = fa.weather_breakdown["storm"] ?? 0;
    const lowRain = fa.weather_breakdown["low_rain"] ?? 0;
    const infTail = fa.weather_breakdown["infiltration_tail"] ?? 0;
    const unknown = fa.weather_breakdown["unknown"] ?? 0;
    const totalEv = Math.max(1, fa.live_events_analyzed);
    const matched = totalEv - unknown;
    const matchedPct = ((matched / totalEv) * 100).toFixed(1);
    const unknownPct = ((unknown / totalEv) * 100).toFixed(1);

    const segPct = (n: number) => `${((n / totalEv) * 100).toFixed(2)}%`;

    faHtml = `
      <div class="table-card">
        <div class="card-head">
          <h2>Live Forensic Audit &amp; UK Annual Return Cross-Walk</h2>
          <span class="scope-badge">All 11 WaSCs &middot; ${fa.live_events_analyzed.toLocaleString()} reconstructed events</span>
        </div>
        <div class="kpi-strip">
          <div class="kpi">
            <div class="kpi-label">UK Cross-Walk Matched ${explainBtn("ea_crosswalk")}</div>
            <div class="kpi-value">${fa.ea_crosswalk_matched.toLocaleString()} (${fa.ea_crosswalk_pct}%)</div>
            <div class="kpi-sub">of ${fa.total_live_assets.toLocaleString()} live assets</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Weather Matched ${explainBtn("weather_attribution")}</div>
            <div class="kpi-value" style="color:var(--teal)">${matched.toLocaleString()} (${matchedPct}%)</div>
            <div class="kpi-sub">${unknown.toLocaleString()} unmatched (${unknownPct}%)</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Dry-Day Events ${explainBtn("flag_dry_day")}</div>
            <div class="kpi-value" style="color:var(--red)">${dry.toLocaleString()}</div>
            <div class="kpi-sub">${((dry / Math.max(1, matched)) * 100).toFixed(1)}% of weather-matched</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Storm / Low-Rain / Infil. ${explainBtn("weather_attribution")}</div>
            <div class="kpi-value" style="color:var(--accent)">${storm.toLocaleString()} / ${lowRain.toLocaleString()} / ${infTail.toLocaleString()}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Coastal &ge;1 Tidal Cycle ${explainBtn("m2_tidal_cycle")}</div>
            <div class="kpi-value" style="color:var(--amber)">${fa.coastal_events_spanning_full_tidal_cycle.toLocaleString()} / ${fa.coastal_events_analyzed.toLocaleString()}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Storm Blackouts (-1 in Rain) ${explainBtn("storm_blackout")}</div>
            <div class="kpi-value" style="color:var(--purple)">${fa.storm_blackouts_detected.toLocaleString()}</div>
          </div>
        </div>

        <div class="breakdown-wrap">
          <div class="breakdown-head">
            <span>Event Weather Denominator (${fa.live_events_analyzed.toLocaleString()} events)</span>
            <span>Unmatched share ${explainBtn("weather_unknown")}</span>
          </div>
          <div class="stacked-bar" role="img" aria-label="Weather breakdown: ${storm} storm, ${lowRain} low rain, ${dry} dry day, ${infTail} infiltration tail, ${unknown} unmatched">
            <span style="width:${segPct(storm)};background:var(--accent)" title="Storm: ${storm.toLocaleString()}"></span>
            <span style="width:${segPct(lowRain)};background:var(--amber)" title="Low Rain: ${lowRain.toLocaleString()}"></span>
            <span style="width:${segPct(dry)};background:var(--red)" title="Dry-Day: ${dry.toLocaleString()}"></span>
            <span style="width:${segPct(infTail)};background:var(--teal)" title="Infiltration Tail: ${infTail.toLocaleString()}"></span>
            <span style="width:${segPct(unknown)};background:var(--border)" title="Unmatched: ${unknown.toLocaleString()}"></span>
          </div>
          <div class="stacked-legend">
            <span><i class="legend-swatch" style="background:var(--accent)"></i>Storm (${storm.toLocaleString()})</span>
            <span><i class="legend-swatch" style="background:var(--amber)"></i>Low Rain (${lowRain.toLocaleString()})</span>
            <span><i class="legend-swatch" style="background:var(--red)"></i>Dry-Day (${dry.toLocaleString()})</span>
            <span><i class="legend-swatch" style="background:var(--teal)"></i>Infil. Tail (${infTail.toLocaleString()})</span>
            <span><i class="legend-swatch" style="background:var(--border)"></i>Unmatched (${unknown.toLocaleString()} &middot; ${unknownPct}%)</span>
          </div>
        </div>
      </div>
    `;
  }

  let mlHtml = "";
  if (anomaly) {
    const roc = anomaly.validation_metrics?.roc_auc;
    const brier = anomaly.validation_metrics?.brier;
    const titleCo = COMPANY_LABELS[anomaly.company] ?? anomaly.company;
    mlHtml = `
      <div class="table-card">
        <div class="card-head">
          <h2>ML Sensor-Health Scorecard (${escapeHtml(titleCo)})</h2>
          <span class="scope-badge">Pilot Scope: ${escapeHtml(titleCo)} &middot; ${anomaly.assets_modeled.toLocaleString()} assets &middot; ${anomaly.days}-day temporal split</span>
        </div>
        <div class="kpi-strip">
          <div class="kpi">
            <div class="kpi-label">Held-Out ROC-AUC ${explainBtn("ml_roc_auc")}</div>
            <div class="kpi-value" style="color:var(--teal)">${roc !== undefined ? roc.toFixed(4) : "&mdash;"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Brier Score ${explainBtn("ml_brier")}</div>
            <div class="kpi-value">${brier !== undefined ? brier.toFixed(4) : "&mdash;"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Assets Modeled</div>
            <div class="kpi-value">${anomaly.assets_modeled.toLocaleString()}</div>
            <div class="kpi-sub">${anomaly.panel_rows.toLocaleString()} hourly rows</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">False-Positive Hrs ${explainBtn("ml_false_positive")}</div>
            <div class="kpi-value" style="color:var(--amber)">${anomaly.suspected_false_positive_hours.toLocaleString()}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">False-Negative Hrs ${explainBtn("ml_false_negative")}</div>
            <div class="kpi-value" style="color:var(--red)">${anomaly.suspected_false_negative_hours.toLocaleString()}</div>
          </div>
        </div>
        <div class="card-grid" style="margin:0">
          <div class="info-card" style="margin-bottom:0">
            <h3 style="margin-top:0">Top Suspected False-Positive Outfalls ${explainBtn("ml_false_positive")}</h3>
            <div id="ml-fp-table"></div>
          </div>
          <div class="info-card" style="margin-bottom:0">
            <h3 style="margin-top:0">Top Suspected False-Negative Outfalls ${explainBtn("ml_false_negative")}</h3>
            <div id="ml-fn-table"></div>
          </div>
        </div>
      </div>
    `;
  }

  root.innerHTML = faHtml + mlHtml;

  if (anomaly) {
    const formatSite = (r: { asset_uid: string; site_name: string }) => {
      const clean = (r.site_name ?? "").trim();
      const shortId = r.asset_uid.split(":")[1] ?? r.asset_uid;
      if (!clean || clean.toUpperCase() === "N/A") {
        return `<span class="muted-inline">Unlabelled outfall</span> <code>${escapeHtml(shortId)}</code>`;
      }
      return `${escapeHtml(clean)} <span class="muted-inline">(${escapeHtml(shortId)})</span>`;
    };

    const renderMlTable = (
      elId: string,
      rows: Array<{ asset_uid: string; site_name: string; flagged_hours: number }>,
      emptyMsg: string
    ) => {
      renderSortableTable(document.getElementById(elId)!, {
        rows,
        initialSort: { key: "flagged_hours", dir: "desc" },
        emptyMessage: emptyMsg,
        columns: [
          {
            key: "site",
            label: "Outfall",
            sortValue: (r) => r.site_name || r.asset_uid,
            render: (r) => formatSite(r),
          },
          {
            key: "flagged_hours",
            label: "Flagged Hrs",
            align: "right",
            sortValue: (r) => r.flagged_hours,
            render: (r) => `${r.flagged_hours.toLocaleString()} h`,
          },
          {
            key: "action",
            label: "Map",
            align: "right",
            render: (r) =>
              `<button type="button" class="btn-ghost btn-xs inspect-outfall-btn" data-uid="${escapeHtml(r.asset_uid)}">Inspect &rarr;</button>`,
          },
        ],
      });
    };

    renderMlTable(
      "ml-fp-table",
      anomaly.top_suspected_false_positives,
      "No dry-weather false-positive hours flagged."
    );
    renderMlTable(
      "ml-fn-table",
      anomaly.top_suspected_false_negatives,
      "No storm false-negative hours flagged."
    );

    root.querySelectorAll<HTMLButtonElement>(".inspect-outfall-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const uid = btn.dataset.uid;
        if (uid) onInspectOutfall(uid);
      });
    });
  }
}

function renderReaudit(data: LegacyReaudit): void {
  const root = document.getElementById("reaudit-content")!;
  let currentMode: "onset" | "active_under24" | "not_genuine" = "onset";

  root.innerHTML = `
    <div class="card-head" style="margin-bottom:0.75rem">
      <h2 style="margin:0">2020&ndash;2023 Southern Water Beachbuoy Forensic Re-Audit</h2>
      <span class="scope-badge">${data.unique_events.toLocaleString()} deduplicated events &middot; ${data.receptor_rows.toLocaleString()} receptor rows</span>
    </div>

    <div class="kpi-strip">
      <div class="kpi">
        <div class="kpi-label">Original CSO-all-meta.json</div>
        <div class="kpi-value">${data.original_cso_all_meta_minutes.toLocaleString()} min</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">True Genuine Outfall Mins</div>
        <div class="kpi-value" style="color:var(--teal)">${Math.round(data.corrected_genuine_outfall_minutes).toLocaleString()} min</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">historicSpillsList Inflation ${explainBtn("cso_meta_inflation")}</div>
        <div class="kpi-value" style="color:var(--amber)">+${data.historic_spills_inflation_pct}%</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">100% False-Alarm Outfalls ${explainBtn("false_alarm_outfalls")}</div>
        <div class="kpi-value" style="color:var(--red)">${data.hundred_pct_false_alarm_outfalls_count}</div>
      </div>
    </div>

    <div class="chart-card">
      <div class="card-head">
        <h2>Corrected BST/GMT-Safe Diurnal Profiles</h2>
        <div class="segmented" id="diurnal-mode" role="radiogroup" aria-label="Select diurnal profile">
          <button type="button" class="seg-btn active" role="radio" aria-checked="true" data-mode="onset">Genuine Onsets (&lt;24h)</button>
          <button type="button" class="seg-btn" role="radio" aria-checked="false" data-mode="active_under24">Genuine Active Mins (&lt;24h)</button>
          <button type="button" class="seg-btn" role="radio" aria-checked="false" data-mode="not_genuine">Not Genuine Onsets</button>
        </div>
      </div>
      <div id="diurnal-chart-box"></div>
    </div>

    <div class="table-card">
      <h2>Status Breakdown (Deduplicated ${data.unique_events.toLocaleString()} Events)</h2>
      <div id="reaudit-status-table"></div>
    </div>

    <div class="table-card">
      <div class="card-head">
        <h2>100% False-Alarm Outfalls (${data.hundred_pct_false_alarm_outfalls.length}) ${explainBtn("false_alarm_outfalls")}</h2>
        <span class="card-hint">Outfalls where 100% of reported events were reclassified Not Genuine</span>
      </div>
      <div id="reaudit-false-alarms-table"></div>
    </div>
  `;

  const drawChart = () => {
    const container = document.getElementById("diurnal-chart-box")!;
    if (currentMode === "onset") {
      container.innerHTML = renderDiurnalChartSvg({
        bins: data.diurnal["Genuine"]["under_24h"],
        metric: "onset_count",
        color: "var(--accent)",
        title: "Genuine Spills (<24h) — Onset Count by UK Local Hour (Europe/London)",
        yUnit: "Onsets",
      });
    } else if (currentMode === "active_under24") {
      container.innerHTML = renderDiurnalChartSvg({
        bins: data.diurnal["Genuine"]["under_24h"],
        metric: "active_minutes",
        color: "var(--teal)",
        title: "Genuine Spills (<24h) — Active Minutes by UK Local Hour (Europe/London)",
        yUnit: "Minutes",
      });
    } else {
      container.innerHTML = renderDiurnalChartSvg({
        bins: data.diurnal["Not Genuine"]["all_durations"],
        metric: "onset_count",
        color: "var(--red)",
        title: "Not Genuine (False Alarms) — Onset Count by UK Local Hour",
        yUnit: "Onsets",
      });
    }
    wireChartInteractivity(container);
  };

  drawChart();
  document.querySelectorAll<HTMLButtonElement>("#diurnal-mode .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      currentMode = btn.dataset.mode as typeof currentMode;
      document.querySelectorAll("#diurnal-mode .seg-btn").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("active", active);
        b.setAttribute("aria-checked", String(active));
      });
      drawChart();
    });
  });

  renderSortableTable(document.getElementById("reaudit-status-table")!, {
    rows: data.status_summary,
    initialSort: { key: "event_count", dir: "desc" },
    columns: [
      {
        key: "status_current",
        label: "Status",
        sortValue: (s) => s.status_current,
        render: (s) => escapeHtml(s.status_current),
      },
      {
        key: "event_count",
        label: "Events",
        align: "right",
        sortValue: (s) => s.event_count,
        render: (s) => s.event_count.toLocaleString(),
      },
      {
        key: "total_minutes",
        label: "Outfall Minutes",
        align: "right",
        sortValue: (s) => s.total_minutes,
        render: (s) => Math.round(s.total_minutes).toLocaleString(),
      },
      {
        key: "mean_minutes",
        label: "Mean (min)",
        align: "right",
        sortValue: (s) => s.mean_minutes,
        render: (s) => s.mean_minutes.toFixed(1),
      },
      {
        key: "max_minutes",
        label: "Max (min)",
        align: "right",
        sortValue: (s) => s.max_minutes,
        render: (s) => Math.round(s.max_minutes).toLocaleString(),
      },
      {
        key: "ongoing_truncated",
        label: "Ongoing Truncated",
        align: "right",
        explainKey: "ongoing_truncated",
        sortValue: (s) => s.ongoing_truncated,
        render: (s) => s.ongoing_truncated.toLocaleString(),
      },
      {
        key: "year_end_truncated",
        label: "Year-End Clipped",
        align: "right",
        explainKey: "year_end_clipped",
        sortValue: (s) => s.year_end_truncated,
        render: (s) => s.year_end_truncated.toLocaleString(),
      },
    ],
  });

  renderSortableTable(document.getElementById("reaudit-false-alarms-table")!, {
    rows: data.hundred_pct_false_alarm_outfalls,
    initialSort: { key: "not_genuine_minutes", dir: "desc" },
    columns: [
      {
        key: "outfall_name",
        label: "Outfall Name",
        sortValue: (r) => r.outfall_name,
        render: (r) => escapeHtml(r.outfall_name),
      },
      {
        key: "not_genuine_events",
        label: "False-Alarm Events",
        align: "right",
        sortValue: (r) => r.not_genuine_events,
        render: (r) => r.not_genuine_events.toLocaleString(),
      },
      {
        key: "not_genuine_minutes",
        label: "Reported Minutes (Reclassified)",
        align: "right",
        sortValue: (r) => r.not_genuine_minutes,
        render: (r) => `${Math.round(r.not_genuine_minutes).toLocaleString()} min`,
      },
    ],
  });
}

function renderCoastalStudy(data: CoastalStudy): void {
  const root = document.getElementById("coastal-content")!;
  let mode: "compare" | "dry" | "storm" = "compare";

  const bwq = data.solent_bwq_linkage;
  const hasBwq = bwq.total_samples_2021_2023 > 0;
  const ge2Sub =
    data.non_impacting_ge_2_cycle_hours !== null && data.non_impacting_ge_2_cycle_hours !== undefined
      ? `${Math.round(data.non_impacting_ge_2_cycle_hours).toLocaleString()} hrs total`
      : "Each &ge;24.8 hrs duration";

  const bwqValueHtml = hasBwq
    ? `<div class="kpi-value" style="color:var(--teal)">${bwq.post_spill_median_ecoli ?? "&mdash;"} vs ${bwq.baseline_median_ecoli ?? "&mdash;"} <span class="kpi-unit">cfu/100ml</span></div>
       <div class="kpi-sub">n = ${bwq.post_spill_48h_samples} post-spill / ${bwq.baseline_samples} baseline</div>`
    : `<div class="kpi-value kpi-muted">No EA samples cached</div>
       <div class="kpi-sub">n = 0 samples (2021&ndash;2023)</div>`;

  root.innerHTML = `
    <div class="card-head" style="margin-bottom:0.75rem">
      <h2 style="margin:0">Coastal &amp; Solent Deep-Dive (ERA5 Rainfall + M2 Tides)</h2>
      <span class="scope-badge">Southern Water Coastal Sectors &middot; 2020&ndash;2023 &middot; ${data.total_events_analyzed.toLocaleString()} events</span>
    </div>

    <div class="kpi-strip">
      <div class="kpi">
        <div class="kpi-label">Dry-Day Genuine Spills ${explainBtn("flag_dry_day")}</div>
        <div class="kpi-value" style="color:var(--red)">${data.genuine_dry_day_count.toLocaleString()} (${data.genuine_dry_day_pct}%)</div>
        <div class="kpi-sub">of ${data.genuine_events.toLocaleString()} genuine spills</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">&ldquo;Non-Impacting&rdquo; &ge;1 Tidal Cycle ${explainBtn("non_impacting_claim")}</div>
        <div class="kpi-value" style="color:var(--amber)">${data.non_impacting_ge_1_tidal_cycle.toLocaleString()} / ${data.non_impacting_total.toLocaleString()} (${data.non_impacting_ge_1_tidal_cycle_pct}%)</div>
        <div class="kpi-sub">${Math.round(data.non_impacting_ge_1_cycle_hours).toLocaleString()} hrs total (&ge;12.42h ea)</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">&ldquo;Non-Impacting&rdquo; &ge;2 Cycles ${explainBtn("m2_tidal_cycle")}</div>
        <div class="kpi-value">${data.non_impacting_ge_2_tidal_cycles.toLocaleString()} events</div>
        <div class="kpi-sub">${ge2Sub}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Solent E. coli (&le;48h vs Base) ${explainBtn("solent_bwq")}</div>
        ${bwqValueHtml}
      </div>
    </div>

    <div class="chart-card">
      <div class="card-head">
        <h2>Morning Behavioral Peak: Dry-Day vs. Storm Onsets ${explainBtn("morning_peak")}</h2>
        <div class="segmented" id="coastal-mode" role="radiogroup" aria-label="Coastal diurnal view">
          <button type="button" class="seg-btn active" role="radio" aria-checked="true" data-cmode="compare">Compare (% of day)</button>
          <button type="button" class="seg-btn" role="radio" aria-checked="false" data-cmode="dry">Dry-Day (count)</button>
          <button type="button" class="seg-btn" role="radio" aria-checked="false" data-cmode="storm">Storm (count)</button>
        </div>
      </div>
      <div id="coastal-diurnal-box"></div>
    </div>

    <div class="table-card">
      <h2>Southern Water Coastal Sectors (ERA5 Hourly Rainfall + M2 Tidal Persistence)</h2>
      <div id="coastal-sectors-table"></div>
    </div>
  `;

  const draw = () => {
    const box = document.getElementById("coastal-diurnal-box")!;
    if (mode === "compare") {
      box.innerHTML = renderDiurnalComparisonSvg({
        binsA: data.diurnal_dry_day_u24,
        labelA: `Dry-Day (n=${data.genuine_dry_day_count.toLocaleString()})`,
        colorA: "var(--red)",
        binsB: data.diurnal_storm_u24,
        labelB: "Storm (<24h)",
        colorB: "var(--accent)",
        title: `Dry-Day vs. Storm Onsets (% of daily total) — Both peak at ${data.dry_day_genuine_u24_peak_hour_uk.slice(0, 2)}:00 UK`,
      });
    } else if (mode === "dry") {
      box.innerHTML = renderDiurnalChartSvg({
        bins: data.diurnal_dry_day_u24,
        metric: "onset_count",
        color: "var(--red)",
        title: `Dry-Day Genuine Spills (<24h) — Onset Peak at ${data.dry_day_genuine_u24_peak_hour_uk.slice(0, 2)}:00 UK`,
        yUnit: "Onsets",
      });
    } else {
      box.innerHTML = renderDiurnalChartSvg({
        bins: data.diurnal_storm_u24,
        metric: "onset_count",
        color: "var(--accent)",
        title: `Storm Genuine Spills (<24h) — Onset Peak at ${data.storm_genuine_u24_peak_hour_uk.slice(0, 2)}:00 UK`,
        yUnit: "Onsets",
      });
    }
    wireChartInteractivity(box);
  };

  draw();
  document.querySelectorAll<HTMLButtonElement>("#coastal-mode .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      mode = btn.dataset.cmode as typeof mode;
      document.querySelectorAll("#coastal-mode .seg-btn").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("active", active);
        b.setAttribute("aria-checked", String(active));
      });
      draw();
    });
  });

  renderSortableTable(document.getElementById("coastal-sectors-table")!, {
    rows: data.sectors,
    initialSort: { key: "genuine_events", dir: "desc" },
    columns: [
      {
        key: "sector",
        label: "Coastal Sector",
        sortValue: (s) => SECTOR_LABELS[s.sector] ?? s.sector,
        render: (s) => escapeHtml(SECTOR_LABELS[s.sector] ?? s.sector),
      },
      {
        key: "genuine_events",
        label: "Genuine Events",
        align: "right",
        sortValue: (s) => s.genuine_events,
        render: (s) => s.genuine_events.toLocaleString(),
      },
      {
        key: "genuine_hours",
        label: "Genuine Hours",
        align: "right",
        sortValue: (s) => s.genuine_hours,
        render: (s) => s.genuine_hours.toLocaleString(),
      },
      {
        key: "dry_day_events",
        label: "Dry-Day",
        align: "right",
        sortValue: (s) => s.dry_day_events,
        render: (s) => `<span style="color:var(--red)">${s.dry_day_events.toLocaleString()}</span>`,
      },
      {
        key: "dry_pct",
        label: "Dry-Day %",
        align: "right",
        sortValue: (s) => (s.dry_day_events / Math.max(1, s.genuine_events)) * 100,
        render: (s) => `${((s.dry_day_events / Math.max(1, s.genuine_events)) * 100).toFixed(1)}%`,
      },
      {
        key: "storm_events",
        label: "Storm",
        align: "right",
        sortValue: (s) => s.storm_events,
        render: (s) => s.storm_events.toLocaleString(),
      },
      {
        key: "ge_1_tidal_cycle",
        label: "≥1 Tidal Cycle",
        align: "right",
        explainKey: "m2_tidal_cycle",
        sortValue: (s) => s.ge_1_tidal_cycle,
        render: (s) =>
          `<span style="color:var(--amber)">${s.ge_1_tidal_cycle.toLocaleString()}</span> <span class="muted-inline">(${((s.ge_1_tidal_cycle / Math.max(1, s.genuine_events)) * 100).toFixed(1)}%)</span>`,
      },
    ],
  });
}

function renderEATrends(data: EATrends): void {
  const root = document.getElementById("trends-content")!;
  const companies = Array.from(
    new Set((data.by_company_year ?? []).map((r) => r.company))
  ).sort((a, b) => a.localeCompare(b));

  let selectedCompany = "all";
  let selectedNorm: "totals" | "per_monitor" = "totals";
  let selectedMetric: "hours" | "spills" = "hours";

  root.innerHTML = `
    <div class="chart-card">
      <div class="card-head">
        <div>
          <h2 style="margin:0" id="trend-chart-heading">UK Annual Audited Storm Overflow Hours (2021&ndash;2025)</h2>
          <p class="footnote" style="margin:0.25rem 0 0">
            England EA (2021&ndash;2025), Scotland SEPA (2021&ndash;2025), Wales NRW (2023&ndash;2025).
            ${explainBtn("coverage_shift_2023")}
          </p>
        </div>
        <div class="trends-controls">
          <select id="trend-company-select" aria-label="Select water company for 5-year trend">
            <option value="all">All UK (England + Wales + Scotland)</option>
            ${companies.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("")}
          </select>
          <div class="segmented" id="trend-norm-pills" role="radiogroup" aria-label="Normalization mode">
            <button type="button" class="seg-btn active" role="radio" aria-checked="true" data-tnorm="totals">Totals</button>
            <button type="button" class="seg-btn" role="radio" aria-checked="false" data-tnorm="per_monitor">Per Monitor</button>
          </div>
          <div class="segmented" id="trend-metric-pills" role="radiogroup" aria-label="Metric">
            <button type="button" class="seg-btn active" role="radio" aria-checked="true" data-tmetric="hours">Spill Hours</button>
            <button type="button" class="seg-btn" role="radio" aria-checked="false" data-tmetric="spills">12/24h Spills</button>
          </div>
        </div>
      </div>
      <div id="trend-chart-box"></div>
    </div>

    <div class="table-card">
      <h2 id="trend-year-heading">Year-by-Year Breakdown &mdash; All UK</h2>
      <div id="trend-year-table"></div>
    </div>

    <div class="table-card">
      <div class="card-head">
        <h2 id="trend-const-heading">Top Westminster Constituencies by Audited Spill Hours (2025)</h2>
        <span id="trend-const-scope" class="scope-badge">National Top-20</span>
      </div>
      <div id="trend-const-table"></div>
    </div>

    <div class="table-card">
      <div class="card-head">
        <h2 id="trend-outfalls-heading">Top Highest-Spilling Outfalls (2025 Return)</h2>
        <span id="trend-outfalls-scope" class="scope-badge">National Top-20</span>
      </div>
      <div id="trend-outfalls-table"></div>
    </div>
  `;

  const redraw = () => {
    const scopeLabel =
      selectedCompany === "all" ? "All UK (England + Wales + Scotland)" : selectedCompany;
    const rows =
      selectedCompany === "all"
        ? [...data.by_year].sort((a, b) => a.year - b.year)
        : (data.by_company_year ?? [])
            .filter((r) => r.company === selectedCompany)
            .sort((a, b) => a.year - b.year);

    const isHours = selectedMetric === "hours";
    const isPerMon = selectedNorm === "per_monitor";
    const yUnit = isHours
      ? isPerMon
        ? "Hrs / Monitor"
        : "Total Hours"
      : isPerMon
        ? "Spills / Monitor"
        : "12/24h Spills";
    const metricLabel = isHours
      ? isPerMon
        ? "Hours per Monitor"
        : "Audited Spill Hours"
      : isPerMon
        ? "12/24h Spills per Monitor"
        : "Audited 12/24h Spills";
    const color = isHours ? "var(--amber)" : "var(--accent)";

    // Detect major (>25%) YoY reporting asset expansion
    let breakBeforeIndex: number | undefined;
    let breakLabel: string | undefined;
    for (let i = 1; i < rows.length; i++) {
      if (rows[i].assets > rows[i - 1].assets * 1.25) {
        breakBeforeIndex = i;
        breakLabel = `${rows[i].year} coverage expansion (+${Math.round(
          ((rows[i].assets - rows[i - 1].assets) / Math.max(1, rows[i - 1].assets)) * 100
        )}% assets)`;
        break;
      }
    }

    const chartData = rows.map((r) => {
      const raw = isHours ? r.total_hours : r.total_spills;
      const val = isPerMon ? Number((raw / Math.max(1, r.assets)).toFixed(1)) : raw;
      const perMon = (raw / Math.max(1, r.assets)).toFixed(1);
      const unitStr = isHours ? "hrs" : "spills";
      return {
        label: String(r.year),
        value: val,
        readout: `${r.year} · ${Math.round(raw).toLocaleString()} ${unitStr} across ${r.assets.toLocaleString()} monitors (${perMon} ${unitStr}/monitor)`,
      };
    });

    document.getElementById("trend-chart-heading")!.textContent = `${scopeLabel} — ${metricLabel}`;
    const chartBox = document.getElementById("trend-chart-box")!;
    chartBox.innerHTML = renderBarChartSvg({
      data: chartData,
      color,
      title: `${scopeLabel} (${metricLabel}, ${rows[0]?.year ?? 2021}–${rows[rows.length - 1]?.year ?? 2025})`,
      yUnit,
      breakBeforeIndex,
      breakLabel,
    });
    wireChartInteractivity(chartBox);

    document.getElementById("trend-year-heading")!.textContent = `Year-by-Year Breakdown — ${scopeLabel}`;
    renderSortableTable(document.getElementById("trend-year-table")!, {
      rows,
      initialSort: { key: "year", dir: "asc" },
      columns: [
        { key: "year", label: "Year", sortValue: (r) => r.year, render: (r) => String(r.year) },
        {
          key: "assets",
          label: "Assets",
          align: "right",
          sortValue: (r) => r.assets,
          render: (r) => r.assets.toLocaleString(),
        },
        {
          key: "total_spills",
          label: "12/24h Spills",
          align: "right",
          explainKey: "spills_12_24h",
          sortValue: (r) => r.total_spills,
          render: (r) => r.total_spills.toLocaleString(),
        },
        {
          key: "total_hours",
          label: "Total Hours",
          align: "right",
          sortValue: (r) => r.total_hours,
          render: (r) => r.total_hours.toLocaleString(),
        },
        {
          key: "spills_per_mon",
          label: "Spills / Monitor",
          align: "right",
          sortValue: (r) => r.total_spills / Math.max(1, r.assets),
          render: (r) => (r.total_spills / Math.max(1, r.assets)).toFixed(1),
        },
        {
          key: "hours_per_mon",
          label: "Hrs / Monitor",
          align: "right",
          sortValue: (r) => r.total_hours / Math.max(1, r.assets),
          render: (r) => (r.total_hours / Math.max(1, r.assets)).toFixed(1),
        },
        {
          key: "mean_edm_pct",
          label: "Mean EDM Uptime %",
          align: "right",
          explainKey: "edm_uptime",
          sortValue: (r) => r.mean_edm_pct ?? -1,
          render: (r) =>
            r.mean_edm_pct !== null && r.mean_edm_pct !== undefined
              ? `${r.mean_edm_pct}%`
              : "&mdash;",
        },
      ],
    });

    // Constituencies: use company-scoped map when available
    const scopedConst =
      selectedCompany !== "all" ? data.top_constituencies_by_company_2025?.[selectedCompany] : undefined;
    const constRows = scopedConst ?? data.top_constituencies_2025;
    document.getElementById("trend-const-heading")!.textContent =
      selectedCompany !== "all" && scopedConst
        ? `Top Constituencies in 2025 — ${selectedCompany}`
        : "Top 20 Westminster Constituencies by Audited Spill Hours (2025)";
    document.getElementById("trend-const-scope")!.textContent =
      selectedCompany !== "all" && scopedConst
        ? `${selectedCompany} Top-${constRows.length}`
        : "National Top-20 (unfiltered)";

    renderSortableTable(document.getElementById("trend-const-table")!, {
      rows: constRows,
      initialSort: { key: "total_hours", dir: "desc" },
      columns: [
        {
          key: "constituency",
          label: "Constituency",
          sortValue: (c) => c.constituency,
          render: (c) => escapeHtml(c.constituency),
        },
        {
          key: "assets",
          label: "Assets",
          align: "right",
          sortValue: (c) => c.assets,
          render: (c) => c.assets.toLocaleString(),
        },
        {
          key: "total_spills",
          label: "12/24h Spills",
          align: "right",
          sortValue: (c) => c.total_spills,
          render: (c) => c.total_spills.toLocaleString(),
        },
        {
          key: "total_hours",
          label: "Total Hours",
          align: "right",
          sortValue: (c) => c.total_hours,
          render: (c) => c.total_hours.toLocaleString(),
        },
      ],
    });

    // Outfalls: use company-scoped map when available
    const scopedOutfalls =
      selectedCompany !== "all" ? data.top_outfalls_by_company_2025?.[selectedCompany] : undefined;
    const outfallRows =
      selectedCompany === "all"
        ? data.top_outfalls_2025
        : scopedOutfalls ?? data.top_outfalls_2025.filter((o) => o.company === selectedCompany);

    document.getElementById("trend-outfalls-heading")!.textContent =
      selectedCompany === "all"
        ? "Top 20 Highest-Spilling Outfalls in UK (2025 Return)"
        : `Top Highest-Spilling Outfalls in 2025 — ${selectedCompany}`;
    document.getElementById("trend-outfalls-scope")!.textContent =
      selectedCompany === "all"
        ? "National Top-20"
        : scopedOutfalls
          ? `${selectedCompany} Top-${outfallRows.length}`
          : "Filtered from National Top-20";

    renderSortableTable(document.getElementById("trend-outfalls-table")!, {
      rows: outfallRows,
      initialSort: { key: "hours", dir: "desc" },
      emptyMessage: `No outfalls from ${selectedCompany} in the national top-20 list.`,
      columns: [
        {
          key: "site_name",
          label: "Outfall",
          sortValue: (o) => o.site_name,
          render: (o) => escapeHtml(o.site_name),
        },
        {
          key: "company",
          label: "Company",
          sortValue: (o) => o.company,
          render: (o) => escapeHtml(o.company),
        },
        {
          key: "constituency",
          label: "Constituency",
          sortValue: (o) => o.constituency ?? "",
          render: (o) => escapeHtml(o.constituency ?? "—"),
        },
        {
          key: "spills",
          label: "Spills",
          align: "right",
          sortValue: (o) => o.spills ?? -1,
          render: (o) => (o.spills !== null && o.spills !== undefined ? o.spills.toLocaleString() : "&mdash;"),
        },
        {
          key: "hours",
          label: "Hours",
          align: "right",
          sortValue: (o) => o.hours,
          render: (o) => formatCompact(o.hours),
        },
      ],
    });
  };

  redraw();

  document.getElementById("trend-company-select")?.addEventListener("change", (e) => {
    selectedCompany = (e.target as HTMLSelectElement).value;
    redraw();
  });
  document.querySelectorAll<HTMLButtonElement>("#trend-norm-pills .seg-btn").forEach((pill) => {
    pill.addEventListener("click", () => {
      selectedNorm = pill.dataset.tnorm as typeof selectedNorm;
      document.querySelectorAll("#trend-norm-pills .seg-btn").forEach((p) => {
        const active = p === pill;
        p.classList.toggle("active", active);
        p.setAttribute("aria-checked", String(active));
      });
      redraw();
    });
  });
  document.querySelectorAll<HTMLButtonElement>("#trend-metric-pills .seg-btn").forEach((pill) => {
    pill.addEventListener("click", () => {
      selectedMetric = pill.dataset.tmetric as typeof selectedMetric;
      document.querySelectorAll("#trend-metric-pills .seg-btn").forEach((p) => {
        const active = p === pill;
        p.classList.toggle("active", active);
        p.setAttribute("aria-checked", String(active));
      });
      redraw();
    });
  });
}

async function boot(): Promise<void> {
  const initialTheme = initTheme();
  initPopovers(jumpToMethod);

  document.querySelectorAll<HTMLButtonElement>(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab as TabId;
      if (target && VALID_TABS.has(target)) activateTab(target, true);
    });
  });

  const initialRoute = parseRoute();
  activateTab(initialRoute.tab, false);

  window.addEventListener("hashchange", () => {
    const nextRoute = parseRoute();
    if (nextRoute.tab !== activeTab) {
      activateTab(nextRoute.tab, false);
    }
    if (nextRoute.tab === "live" && nextRoute.outfall) {
      mapInstance?.focusOutfall(nextRoute.outfall);
    }
  });

  const widescreenMq = window.matchMedia("(min-width: 1080px)");
  const syncTopbarHeight = () => {
    const topbar = document.querySelector<HTMLElement>(".topbar");
    if (topbar) {
      document.documentElement.style.setProperty("--topbar-h", `${topbar.offsetHeight}px`);
    }
  };
  syncTopbarHeight();
  const topbarEl = document.querySelector<HTMLElement>(".topbar");
  if (topbarEl && typeof ResizeObserver !== "undefined") {
    new ResizeObserver(syncTopbarHeight).observe(topbarEl);
  }

  const map = new ObservatoryMap(
    "map",
    renderDrawer,
    initialTheme,
    !widescreenMq.matches,
    renderReachDrawer
  );
  mapInstance = map;
  onThemeChange((resolved) => map.setTheme(resolved));

  widescreenMq.addEventListener("change", (ev) => {
    map.setCooperativeGestures(!ev.matches);
    requestAnimationFrame(() => map.resize());
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeDrawer();
    }
  });

  let activeCompany = initialRoute.company ?? "all";
  let activeReceptor = "all";
  let activeStatuses = new Set<DisplayState>(ALL_STATUSES);
  let activeQuery = "";
  let dryDayOnly = false;
  let highSpillerOnly = false;
  const coastalScope: CoastalScopeConfig = {
    enabled: false,
    mode: "direct",
    maxHours: 12,
    maxKm: 15,
    mouthMaxKm: 5.0,
  };
  let showRivers = true;
  let showPlumes = true;
  let showPuffRings = false;
  let cumulativeMode = false;
  let hydroSummary: HydroReceptorsSummary | null = null;
  let resetAllFiltersFn: (() => void) | null = null;

  const loadingOverlay = document.getElementById("map-loading");
  const emptyOverlay = document.getElementById("map-empty");

  try {
    const [statsRes, geoRes] = await Promise.all([
      fetch("./data/summary_stats.json"),
      fetch("./data/uk_outfalls.geojson"),
    ]);
    if (!statsRes.ok || !geoRes.ok) {
      throw new Error(`HTTP ${statsRes.status} / ${geoRes.status}`);
    }
    const stats: SummaryStats = await statsRes.json();
    const geo: OutfallGeoJSON = await geoRes.json();

    renderFreshnessPill(stats);
    map.setData(geo);
    loadingOverlay?.classList.add("hidden");

    const select = document.getElementById("company-filter") as HTMLSelectElement;
    stats.companies.forEach((c) => {
      const opt = document.createElement("option");
      opt.value = c.company;
      opt.textContent = `${COMPANY_LABELS[c.company] ?? c.company} (${c.total.toLocaleString()})`;
      select.appendChild(opt);
    });
    if (activeCompany !== "all" && stats.companies.some((c) => c.company === activeCompany)) {
      select.value = activeCompany;
    } else {
      activeCompany = "all";
    }

    const filterCountEl = document.getElementById("filter-count")!;
    const resetBtn = document.getElementById("reset-filters")!;
    const searchInput = document.getElementById("search-box") as HTMLInputElement;
    const receptorSelect = document.getElementById("receptor-filter") as HTMLSelectElement;
    const scopePanel = document.getElementById("coastal-scope-panel");
    const scopeModeSel = document.getElementById("coastal-scope-mode") as HTMLSelectElement | null;
    const upSliderRow = document.getElementById("coastal-upstream-slider-row");
    const upLbl = document.getElementById("coastal-upstream-lbl");
    const upVal = document.getElementById("coastal-upstream-val");
    const upRange = document.getElementById("coastal-upstream-range") as HTMLInputElement | null;
    const mouthSliderRow = document.getElementById("coastal-mouth-slider-row");
    const mouthVal = document.getElementById("coastal-mouth-val");
    const mouthRange = document.getElementById("coastal-mouth-range") as HTMLInputElement | null;
    const scopeHint = document.getElementById("coastal-scope-hint");

    const syncScopePanelUi = () => {
      scopePanel?.classList.toggle("hidden", !coastalScope.enabled);
      if (scopeModeSel) scopeModeSel.value = coastalScope.mode;
      const isDirect = coastalScope.mode === "direct";
      const isHours = coastalScope.mode === "upstream_hours";
      const isKm = coastalScope.mode === "upstream_km";
      upSliderRow?.classList.toggle("hidden", !isHours && !isKm);
      mouthSliderRow?.classList.toggle("hidden", isDirect);
      if (upRange && upLbl && upVal) {
        if (isHours) {
          upRange.min = "1";
          upRange.max = "72";
          upRange.value = String(coastalScope.maxHours);
          upLbl.textContent = "Travel ≤";
          upVal.textContent = `${coastalScope.maxHours}h`;
        } else if (isKm) {
          upRange.min = "1";
          upRange.max = "150";
          upRange.value = String(coastalScope.maxKm);
          upLbl.textContent = "River ≤";
          upVal.textContent = `${coastalScope.maxKm} km`;
        }
      }
      if (mouthRange && mouthVal) {
        mouthRange.value = String(coastalScope.mouthMaxKm);
        mouthVal.textContent = `${coastalScope.mouthMaxKm.toFixed(1)} km`;
      }
    };

    const update = (fitCompany = false) => {
      const res = map.applyFilters(
        {
          company: activeCompany,
          receptorClass: activeReceptor,
          statuses: activeStatuses,
          query: activeQuery,
          dryDayOnly,
          coastalScope,
          highSpillerOnly,
        },
        fitCompany
      );
      const isFiltered =
        activeCompany !== "all" ||
        activeReceptor !== "all" ||
        activeStatuses.size !== ALL_STATUSES.length ||
        activeQuery.trim().length > 0 ||
        dryDayOnly ||
        coastalScope.enabled ||
        highSpillerOnly;

      renderLiveKpis(stats, res, isFiltered);
      filterCountEl.textContent = `Showing ${res.total.toLocaleString()} of ${stats.total_monitors.toLocaleString()} monitors`;
      if (scopeHint && coastalScope.enabled) {
        if (coastalScope.mode === "direct") {
          scopeHint.textContent = `Direct: ${res.directCoastal.toLocaleString()} outfalls (choose an upstream range above to include feeding rivers).`;
        } else {
          const limTxt =
            coastalScope.mode === "upstream_hours"
              ? `≤${coastalScope.maxHours}h travel`
              : coastalScope.mode === "upstream_km"
                ? `≤${coastalScope.maxKm} km river`
                : "full basin";
          scopeHint.textContent = `Direct: ${res.directCoastal.toLocaleString()} · River-fed: +${res.indirectCoastal.toLocaleString()} (${limTxt}, mouth ≤${coastalScope.mouthMaxKm.toFixed(1)} km)`;
        }
      }
      resetBtn.classList.toggle("hidden", !isFiltered);
      emptyOverlay?.classList.toggle("hidden", res.total > 0);
      renderCompanyTable(stats, activeCompany, setCompany);
      if (hydroSummary) {
        renderReceptorCard(hydroSummary, activeReceptor, setReceptor);
      }
    };

    const setReceptor = (rc: string) => {
      activeReceptor = rc;
      receptorSelect.value = rc;
      update(false);
    };

    const setCompany = (company: string) => {
      activeCompany = company;
      select.value = company;
      update(true);
      if (!widescreenMq.matches) {
        document.getElementById("map")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    };

    const syncStatusChips = () => {
      const allBtn = document.getElementById("status-all");
      if (allBtn) {
        const allOn = activeStatuses.size === ALL_STATUSES.length;
        const someOn = activeStatuses.size > 0 && !allOn;
        allBtn.classList.toggle("active", allOn);
        allBtn.classList.toggle("mixed", someOn);
        allBtn.setAttribute("aria-pressed", allOn ? "true" : someOn ? "mixed" : "false");
      }
      document.querySelectorAll<HTMLButtonElement>("#status-pills .chip[data-status]").forEach((p) => {
        const s = p.dataset.status;
        if (!s || s === "all") return;
        const on = activeStatuses.has(s as DisplayState);
        p.classList.toggle("active", on);
        p.setAttribute("aria-pressed", String(on));
      });
    };

    const resetAll = () => {
      activeCompany = "all";
      activeReceptor = "all";
      activeStatuses = new Set(ALL_STATUSES);
      activeQuery = "";
      dryDayOnly = false;
      coastalScope.enabled = false;
      coastalScope.mode = "direct";
      highSpillerOnly = false;
      select.value = "all";
      receptorSelect.value = "all";
      searchInput.value = "";
      syncStatusChips();
      syncScopePanelUi();
      ["toggle-dry-day", "toggle-coastal", "toggle-high-spiller"].forEach((id) => {
        const el = document.getElementById(id);
        el?.classList.remove("active");
        el?.setAttribute("aria-pressed", "false");
      });
      update(true);
    };
    resetAllFiltersFn = resetAll;

    select.addEventListener("change", () => {
      activeCompany = select.value;
      update(true);
    });
    receptorSelect.addEventListener("change", () => {
      activeReceptor = receptorSelect.value;
      update(false);
    });
    document.querySelectorAll<HTMLButtonElement>("#status-pills .chip[data-status]").forEach((pill) => {
      pill.addEventListener("click", () => {
        const s = pill.dataset.status;
        if (!s) return;
        if (s === "all") {
          if (activeStatuses.size === ALL_STATUSES.length) {
            activeStatuses.clear();
          } else {
            activeStatuses = new Set(ALL_STATUSES);
          }
        } else {
          const st = s as DisplayState;
          if (activeStatuses.has(st)) {
            activeStatuses.delete(st);
          } else {
            activeStatuses.add(st);
          }
        }
        syncStatusChips();
        update();
      });
    });

    const wireChip = (id: string, get: () => boolean, set: (v: boolean) => void) => {
      const btn = document.getElementById(id);
      btn?.addEventListener("click", () => {
        const next = !get();
        set(next);
        btn.classList.toggle("active", next);
        btn.setAttribute("aria-pressed", String(next));
        update();
      });
    };
    wireChip("toggle-dry-day", () => dryDayOnly, (v) => (dryDayOnly = v));
    wireChip(
      "toggle-coastal",
      () => coastalScope.enabled,
      (v) => {
        coastalScope.enabled = v;
        syncScopePanelUi();
      }
    );
    wireChip("toggle-high-spiller", () => highSpillerOnly, (v) => (highSpillerOnly = v));

    scopeModeSel?.addEventListener("change", () => {
      coastalScope.mode = scopeModeSel.value as CoastalScopeMode;
      syncScopePanelUi();
      update();
    });
    upRange?.addEventListener("input", () => {
      const v = Number(upRange.value);
      if (coastalScope.mode === "upstream_hours") {
        coastalScope.maxHours = v;
        if (upVal) upVal.textContent = `${v}h`;
      } else if (coastalScope.mode === "upstream_km") {
        coastalScope.maxKm = v;
        if (upVal) upVal.textContent = `${v} km`;
      }
      update();
    });
    mouthRange?.addEventListener("input", () => {
      coastalScope.mouthMaxKm = Number(mouthRange.value);
      if (mouthVal) mouthVal.textContent = `${coastalScope.mouthMaxKm.toFixed(1)} km`;
      update();
    });

    const syncTransport = () => {
      map.setTransportState({
        showRivers,
        showPlumes,
        showPuffRings,
        tracerMode: currentTracerMode,
        cumulative: cumulativeMode,
        frameIdx: currentFrameIdx,
      });
    };
    const wireLayerChip = (id: string, get: () => boolean, set: (v: boolean) => void) => {
      const btn = document.getElementById(id);
      btn?.addEventListener("click", () => {
        const next = !get();
        set(next);
        btn.classList.toggle("active", next);
        btn.setAttribute("aria-pressed", String(next));
        syncTransport();
      });
    };
    wireLayerChip("toggle-rivers", () => showRivers, (v) => (showRivers = v));
    wireLayerChip("toggle-plumes", () => showPlumes, (v) => (showPlumes = v));
    wireLayerChip("toggle-puff-rings", () => showPuffRings, (v) => (showPuffRings = v));

    searchInput.addEventListener("input", () => {
      activeQuery = searchInput.value;
      update();
    });
    resetBtn.addEventListener("click", resetAll);
    document.getElementById("map-empty-reset")?.addEventListener("click", resetAll);

    // Live clustering controls
    let clusterEnabled = true;
    const clusterToggleBtn = document.getElementById("toggle-cluster");
    const clusterToggleLabel = document.getElementById("toggle-cluster-label");
    const clusterControls = document.getElementById("cluster-controls");
    const clusterRadiusInput = document.getElementById("cluster-radius") as HTMLInputElement | null;
    const clusterRadiusVal = document.getElementById("cluster-radius-val");
    const clusterMaxZoomSelect = document.getElementById("cluster-max-zoom") as HTMLSelectElement | null;

    clusterToggleBtn?.addEventListener("click", () => {
      clusterEnabled = !clusterEnabled;
      clusterToggleBtn.classList.toggle("active", clusterEnabled);
      clusterToggleBtn.setAttribute("aria-pressed", String(clusterEnabled));
      if (clusterToggleLabel) clusterToggleLabel.textContent = clusterEnabled ? "On" : "Off";
      clusterControls?.classList.toggle("is-disabled", !clusterEnabled);
      if (clusterRadiusInput) clusterRadiusInput.disabled = !clusterEnabled;
      if (clusterMaxZoomSelect) clusterMaxZoomSelect.disabled = !clusterEnabled;
      map.setClusterConfig({ enabled: clusterEnabled });
    });

    clusterRadiusInput?.addEventListener("input", () => {
      const r = Number(clusterRadiusInput.value);
      if (clusterRadiusVal) clusterRadiusVal.textContent = `${r}px`;
      map.setClusterConfig({ radius: r });
    });

    clusterMaxZoomSelect?.addEventListener("change", () => {
      map.setClusterConfig({ maxZoom: Number(clusterMaxZoomSelect.value) });
    });

    update(activeCompany !== "all");

    if (initialRoute.outfall) {
      map.focusOutfall(initialRoute.outfall);
    }

    // Wire minimizable Key dock state
    const legendEl = document.getElementById("map-legend");
    const legendToggleBtn = document.getElementById("toggle-legend");
    const applyLegendMinimized = (min: boolean) => {
      legendEl?.classList.toggle("is-minimized", min);
      legendToggleBtn?.setAttribute("aria-expanded", String(!min));
      const caret = legendToggleBtn?.querySelector(".dock-caret");
      if (caret) caret.textContent = min ? "+" : "−";
      try {
        localStorage.setItem("csodata-legend-min", min ? "1" : "0");
      } catch {
        // ignore storage restrictions
      }
    };
    let legendMin = false;
    try {
      legendMin = localStorage.getItem("csodata-legend-min") === "1";
    } catch {
      legendMin = false;
    }
    applyLegendMinimized(legendMin);
    legendToggleBtn?.addEventListener("click", () => {
      legendMin = !legendMin;
      applyLegendMinimized(legendMin);
    });

    // Load hydrological receptor summary, river network, and transport timeline asynchronously
    Promise.all([
      fetch("./data/hydro_receptors.json").then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch("./data/river_network_impacted.geojson").then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch("./data/transport_timeline.json").then((r) => (r.ok ? r.json() : null)).catch(() => null),
    ]).then(([hydro, rivers, timeline]: [HydroReceptorsSummary | null, RiverNetworkGeoJSON | null, TransportTimeline | null]) => {
      if (hydro) {
        hydroSummary = hydro;
        renderReceptorCard(hydro, activeReceptor, setReceptor);
      }
      if (rivers && timeline) {
        loadedRivers = rivers;
        loadedTimeline = timeline;
        currentFrameIdx = Math.max(0, timeline.timestamps.length - 1);
        map.setTransportData(rivers, timeline);
        renderBasinsCard(
          timeline,
          (lon, lat) => map.flyToPoint(lon, lat, 10.2),
          (basin) =>
            map.setHoveredBasin(
              basin ? basin.basin_id : null,
              basin && basin.outlet_lon !== null && basin.outlet_lat !== null
                ? [basin.outlet_lon, basin.outlet_lat]
                : null
            )
        );

        const mapDock = document.getElementById("map-dock");
        const scrubber = document.getElementById("time-scrubber");
        const scrubberToggleBtn = document.getElementById("toggle-scrubber");
        const slider = document.getElementById("scrub-slider") as HTMLInputElement | null;
        const timeEl = document.getElementById("scrub-time");
        const timeMiniEl = document.getElementById("scrub-time-mini");
        const playBtn = document.getElementById("scrub-play");
        const speedSel = document.getElementById("scrub-speed") as HTMLSelectElement | null;
        let playTimer: number | null = null;

        if (scrubber && slider && timeEl) {
          scrubber.classList.remove("hidden");
          mapDock?.classList.add("has-scrubber");

          const applyScrubberMinimized = (min: boolean) => {
            scrubber.classList.toggle("is-minimized", min);
            scrubberToggleBtn?.setAttribute("aria-expanded", String(!min));
            const caret = scrubberToggleBtn?.querySelector(".dock-caret");
            if (caret) caret.textContent = min ? "+" : "−";
            try {
              localStorage.setItem("csodata-scrubber-min", min ? "1" : "0");
            } catch {
              // ignore storage restrictions
            }
          };
          let scrubberMin = false;
          try {
            scrubberMin = localStorage.getItem("csodata-scrubber-min") === "1";
          } catch {
            scrubberMin = false;
          }
          applyScrubberMinimized(scrubberMin);
          scrubberToggleBtn?.addEventListener("click", () => {
            scrubberMin = !scrubberMin;
            applyScrubberMinimized(scrubberMin);
          });

          slider.max = String(Math.max(0, timeline.timestamps.length - 1));
          slider.value = String(currentFrameIdx);

          const syncScrubber = () => {
            slider.value = String(currentFrameIdx);
            const tsText =
              currentTracerMode === "annual_2025"
                ? "2025 Full Year"
                : formatUkDateTime(timeline.timestamps[currentFrameIdx]);
            timeEl.textContent = tsText;
            if (timeMiniEl) timeMiniEl.textContent = tsText;
            map.setTransportState({
              showRivers,
              showPlumes,
              showPuffRings,
              tracerMode: currentTracerMode,
              cumulative: cumulativeMode,
              frameIdx: currentFrameIdx,
            });
          };

          const stopPlay = () => {
            if (playTimer !== null) {
              window.clearInterval(playTimer);
              playTimer = null;
            }
            if (playBtn) {
              playBtn.textContent = "Play";
              playBtn.setAttribute("aria-pressed", "false");
            }
          };

          playBtn?.addEventListener("click", () => {
            if (playTimer !== null) {
              stopPlay();
              return;
            }
            if (currentTracerMode === "annual_2025") {
              currentTracerMode = "persistent";
              document.querySelectorAll<HTMLButtonElement>("#tracer-mode-pills .seg-btn").forEach((b) => {
                const act = b.dataset.tracer === "persistent";
                b.classList.toggle("active", act);
                b.setAttribute("aria-checked", String(act));
              });
            }
            playBtn.textContent = "Pause";
            playBtn.setAttribute("aria-pressed", "true");
            const ms = Number(speedSel?.value ?? 180);
            playTimer = window.setInterval(() => {
              currentFrameIdx = (currentFrameIdx + 1) % timeline.timestamps.length;
              syncScrubber();
            }, ms);
          });

          speedSel?.addEventListener("change", () => {
            if (playTimer !== null) {
              stopPlay();
              playBtn?.click();
            }
          });

          slider.addEventListener("input", () => {
            stopPlay();
            currentFrameIdx = Number(slider.value);
            syncScrubber();
          });

          document.getElementById("scrub-prev")?.addEventListener("click", () => {
            stopPlay();
            currentFrameIdx = Math.max(0, currentFrameIdx - 1);
            syncScrubber();
          });
          document.getElementById("scrub-next")?.addEventListener("click", () => {
            stopPlay();
            currentFrameIdx = Math.min(timeline.timestamps.length - 1, currentFrameIdx + 1);
            syncScrubber();
          });

          document.querySelectorAll<HTMLButtonElement>("#tracer-mode-pills .seg-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
              currentTracerMode = btn.dataset.tracer as TracerMode;
              if (currentTracerMode === "annual_2025") stopPlay();
              document.querySelectorAll<HTMLButtonElement>("#tracer-mode-pills .seg-btn").forEach((b) => {
                const act = b === btn;
                b.classList.toggle("active", act);
                b.setAttribute("aria-checked", String(act));
              });
              syncScrubber();
            });
          });

          const cumBtn = document.getElementById("toggle-cumulative");
          cumBtn?.addEventListener("click", () => {
            cumulativeMode = !cumulativeMode;
            cumBtn.classList.toggle("active", cumulativeMode);
            cumBtn.setAttribute("aria-pressed", String(cumulativeMode));
            syncScrubber();
          });

          syncScrubber();
        }
      }
    });
  } catch (err) {
    console.error("Failed to load live bundles:", err);
    if (loadingOverlay) {
      loadingOverlay.innerHTML = `<div class="map-overlay-card">Unable to load live UK outfall telemetry. Please refresh or check <code>data/uk_outfalls.geojson</code>.</div>`;
    }
  }

  const inspectOutfall = (uid: string) => {
    activateTab("live", false);
    if (resetAllFiltersFn) resetAllFiltersFn();
    updateHash("live", { outfall: uid });
    requestAnimationFrame(() => {
      map.resize();
      map.focusOutfall(uid);
      document.getElementById("map")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  };

  let faData: ForensicAuditSummary | null = null;
  let anomalyData: AnomalyReport | null = null;
  await Promise.all([
    fetch("./data/forensic_audit.json")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => (faData = d))
      .catch(() => null),
    fetch("./data/anomaly_report.json")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => (anomalyData = d))
      .catch(() => null),
  ]);
  renderForensicsTab(faData, anomalyData, inspectOutfall);

  fetch("./data/legacy_reaudit.json")
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
    .then((reaudit: LegacyReaudit) => renderReaudit(reaudit))
    .catch((err) => {
      console.error("Failed to load legacy reaudit bundle:", err);
      document.getElementById("reaudit-content")!.innerHTML =
        `<div class="info-card">Failed to load 2020&ndash;2023 re-audit data.</div>`;
    });

  fetch("./data/coastal_study.json")
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
    .then((coastal: CoastalStudy) => renderCoastalStudy(coastal))
    .catch((err) => {
      console.error("Failed to load coastal study bundle:", err);
      document.getElementById("coastal-content")!.innerHTML =
        `<div class="info-card">Failed to load coastal &amp; Solent study data.</div>`;
    });

  fetch("./data/ea_trends.json")
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
    .then((trends: EATrends) => renderEATrends(trends))
    .catch((err) => {
      console.error("Failed to load EA trends bundle:", err);
      document.getElementById("trends-content")!.innerHTML =
        `<div class="info-card">Failed to load 5-year UK trends data.</div>`;
    });
}

boot();
