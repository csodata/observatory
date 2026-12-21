import { renderBarChartSvg, wireChartInteractivity } from "./charts";
import {
  COMPANY_LABELS,
  RECEPTOR_COLORS,
  RECEPTOR_LABELS,
  escapeHtml,
  formatHoursReadable,
  formatRelativeAge,
  formatUkDateTime,
  ledgerCoverage,
} from "./format";
import { explainBtn } from "./popover";
import { renderSortableTable } from "./table";
import type {
  CompanySummary,
  EATrends,
  EntityIndexBundle,
  EntityKind,
  ForensicAuditSummary,
  HydroReceptorsSummary,
  NotableEvent,
  NotableEventsBundle,
  SummaryStats,
} from "./types";
import type { TabId } from "./urlState";

export interface OverviewRenderOptions {
  root: HTMLElement;
  stats: SummaryStats | null;
  trends: EATrends | null;
  hydro: HydroReceptorsSummary | null;
  notable: NotableEventsBundle | null;
  forensicAudit: ForensicAuditSummary | null;
  getEntityIndex: () => EntityIndexBundle | null;
  ensureEntityIndex: () => Promise<EntityIndexBundle | null>;
  onOpenLive: (opts?: { company?: string; receptor?: string; query?: string; locate?: boolean }) => void;
  onPrefetchLive: () => void;
  onOpenTab: (tab: TabId) => void;
  onOpenEntity: (kind: EntityKind, slug: string) => void;
  onOpenCompany: (company: string) => void;
  onOpenNotableEvent: (ev: NotableEvent) => void;
}

const ENTITY_KIND_LABELS: Record<EntityKind, string> = {
  constituency: "Constituency",
  senedd: "Senedd",
  beach: "Bathing water",
  shellfish: "Shellfish water",
  river: "River",
  aonb: "National Landscape",
};

interface OverviewSuggestion {
  label: string;
  sub: string;
  kind: EntityKind;
  slug: string;
}

function searchEntityIndex(bundle: EntityIndexBundle, rawQuery: string): OverviewSuggestion[] {
  const q = rawQuery.trim().toLowerCase();
  if (!q) return [];
  const results: OverviewSuggestion[] = [];
  const kinds: EntityKind[] = ["beach", "constituency", "river", "shellfish", "aonb", "senedd"];
  for (const kind of kinds) {
    const rows = bundle.entities[kind] ?? [];
    for (const row of rows) {
      const nameLower = row.name.toLowerCase();
      if (!nameLower.includes(q)) continue;
      results.push({
        label: row.name,
        sub: `${ENTITY_KIND_LABELS[kind]} · ${row.assets.toLocaleString()} monitors`,
        kind,
        slug: row.slug,
      });
      if (results.length >= 12) return results;
    }
  }
  return results;
}

export function renderOverview(opts: OverviewRenderOptions): void {
  const {
    root,
    stats,
    trends,
    hydro,
    notable,
    forensicAudit,
    getEntityIndex,
    ensureEntityIndex,
    onOpenLive,
    onPrefetchLive,
    onOpenTab,
    onOpenEntity,
    onOpenNotableEvent,
  } = opts;

  const totalMonitors = stats?.total_monitors ?? 0;
  const discharging = stats?.total_discharging ?? 0;
  const recent = stats?.total_recent_48h ?? 0;
  const offline = stats?.total_offline ?? 0;
  const notDischarging = Math.max(0, totalMonitors - discharging - recent - offline);
  const pct = (n: number) =>
    totalMonitors > 0 ? `${((n / totalMonitors) * 100).toFixed(1)}%` : "—";

  const observedIso = stats?.observed_at_utc ?? stats?.generated_at_utc;
  const ledger = ledgerCoverage(stats);
  const snapshotLine = stats
    ? `Observed ${formatUkDateTime(observedIso)}${
        formatRelativeAge(observedIso) ? ` (${formatRelativeAge(observedIso)})` : ""
      } · ${totalMonitors.toLocaleString()} monitors across all ${stats.companies.length} UK water companies`
    : "Loading latest UK monitor snapshot…";

  const ctaMeta = stats
    ? `${discharging.toLocaleString()} discharging right now`
    : "Explore live & 72 h transport map";

  // 5-year per-monitor headline (Reported)
  let trendCardHtml = `<p class="muted-inline">Annual return trend data is not available for this build.</p>`;
  let trendHeading = "Five-year spill trend across UK monitors";
  let trendSub = "Spill hours per monitor, England, Wales and Scotland, 2021–2025 annual returns";
  if (trends && trends.by_year.length > 0) {
    const chartData = trends.by_year.map((y) => {
      const perMon = y.assets > 0 ? y.total_hours / y.assets : 0;
      return {
        label: String(y.year),
        value: Number(perMon.toFixed(1)),
        readout: `${y.year} · ${perMon.toFixed(1)} h/monitor (${Math.round(y.total_hours).toLocaleString()} h across ${y.assets.toLocaleString()} monitors)`,
      };
    });
    const last = chartData[chartData.length - 1];
    const prev = chartData.length >= 2 ? chartData[chartData.length - 2] : null;
    if (prev && last.value < prev.value) {
      trendHeading = `Spill hours per monitor fell to ${last.value.toFixed(1)} h in ${last.label}`;
    } else if (prev && last.value > prev.value) {
      trendHeading = `Spill hours per monitor rose to ${last.value.toFixed(1)} h in ${last.label}`;
    } else {
      trendHeading = `Spill hours per monitor averaged ${last.value.toFixed(1)} h in ${last.label}`;
    }
    const breakIdx = trends.by_year.findIndex((y) => y.year === 2023);
    const buildLabel = stats?.generated_at_utc
      ? `Built ${formatUkDateTime(stats.generated_at_utc)}.`
      : "";
    trendCardHtml = `
      ${renderBarChartSvg({
        data: chartData,
        color: "var(--accent)",
        title: "",
        yUnit: "Hours / monitor",
        breakBeforeIndex: breakIdx > 0 ? breakIdx : undefined,
        breakLabel: breakIdx > 0 ? "2023 coverage expansion" : undefined,
      })}
      <div class="chart-actions">
        <span class="muted-inline">Source: EA, NRW &amp; SEPA annual returns <span class="tier-tag tier-tag-reported">Reported</span> ${escapeHtml(buildLabel)}</span>
        <div class="chart-actions-btns">
          <button type="button" class="btn-ghost btn-xs" id="ov-open-trends">Open full trends</button>
        </div>
      </div>
    `;
    trendSub = `Spill hours per monitor, UK annual returns (${trends.by_year[0].year}–${last.label}). Normalised per monitor because coverage expanded in 2023.`;
  }

  // Receptor breakdown (static national context)
  let receptorHtml = `<p class="muted-inline">Receiving-water breakdown is not available for this build.</p>`;
  if (hydro && hydro.breakdown.length > 0) {
    const barSegs = hydro.breakdown
      .map((b) => {
        const color = RECEPTOR_COLORS[b.receptor_class] ?? "var(--cat-slate)";
        const label = RECEPTOR_LABELS[b.receptor_class] ?? b.receptor_class;
        return `<span style="width:${b.pct}%;background:${color}" title="${escapeHtml(label)}: ${b.assets.toLocaleString()} (${b.pct}%)"></span>`;
      })
      .join("");
    const rows = hydro.breakdown
      .map((b) => {
        const color = RECEPTOR_COLORS[b.receptor_class] ?? "var(--cat-slate)";
        const label = RECEPTOR_LABELS[b.receptor_class] ?? b.receptor_class;
        return `
          <button type="button" class="receptor-row" data-ov-receptor="${escapeHtml(b.receptor_class)}">
            <span class="receptor-row-left">
              <i class="legend-swatch" style="background:${color}"></i>
              <span>${escapeHtml(label)}</span>
            </span>
            <span class="receptor-row-right">${b.assets.toLocaleString()} (${b.pct}%) &middot; ${escapeHtml(formatHoursReadable(b.hours_2025))}</span>
          </button>`;
      })
      .join("");
    receptorHtml = `
      <div class="stacked-bar" role="img" aria-label="UK storm overflow breakdown by receiving water type">${barSegs}</div>
      <div class="receptor-list">${rows}</div>
      <p class="footnote">Annual hours from 2025 regulatory returns <span class="tier-tag tier-tag-reported">Reported</span>. Select any row to filter the live map.</p>
    `;
  }

  // Notable events strip
  const notableItems = notable?.events?.slice(0, 4) ?? [];
  const notableHtml = notableItems.length
    ? `
      <section class="overview-section" aria-labelledby="ov-notable-heading">
        <div class="overview-section-head">
          <div>
            <h2 id="ov-notable-heading">Notable recent events ${explainBtn("notable_forensic_events")}</h2>
            <p class="overview-section-sub">Flagged by deterministic rules on recent snapshots <span class="tier-tag tier-tag-derived">Derived</span>. Select an event to inspect it on the map.</p>
          </div>
        </div>
        <div class="overview-notable-grid">
          ${notableItems
            .map(
              (ev) => `
              <button type="button" class="notable-item" data-ov-ev-id="${escapeHtml(ev.id)}">
                <span class="notable-item-head">
                  <span>${escapeHtml(ev.title)}</span>
                </span>
                <span class="notable-item-meta">${escapeHtml(COMPANY_LABELS[ev.company] ?? ev.company)} &middot; ${escapeHtml(ev.summary)}</span>
              </button>`
            )
            .join("")}
        </div>
      </section>`
    : "";

  const dryDayCount = forensicAudit?.weather_breakdown?.dry_day ?? null;
  const matchedEvents = forensicAudit
    ? Math.max(
        0,
        forensicAudit.live_events_analyzed - (forensicAudit.weather_breakdown?.unknown ?? 0)
      )
    : null;
  const dataQualityCopy =
    dryDayCount !== null && matchedEvents !== null && matchedEvents > 0
      ? `${dryDayCount.toLocaleString()} dry-day events (${((dryDayCount / matchedEvents) * 100).toFixed(1)}% of ${matchedEvents.toLocaleString()} weather-matched events) plus offline and sensor checks.`
      : "Dry-weather discharges, offline gaps in rain, sensor faults and ML audit metrics.";

  root.innerHTML = `
    <div class="overview-shell">
      <section class="overview-hero" aria-labelledby="ov-title">
        <div class="overview-hero-main">
          <div class="overview-hero-copy">
            <h2 id="ov-title" class="overview-hero-title">Track storm overflows across the UK, check the record, and inspect the evidence.</h2>
            <p class="overview-hero-desc">
              Live discharges, 72-hour transport model estimates, and multi-year regulatory audits covering all 11 UK water companies. Every figure links to its rule and raw export.
            </p>
          </div>
          <div class="overview-hero-actions">
            <div class="place-search-wrap overview-search-wrap">
              <label class="sr-only" for="overview-search-box">Search beach, river, constituency or outfall</label>
              <div class="place-search-box">
                <input
                  id="overview-search-box"
                  type="search"
                  role="combobox"
                  aria-autocomplete="list"
                  aria-expanded="false"
                  aria-controls="overview-search-list"
                  placeholder="Beach, river, constituency or town..."
                />
                <ul id="overview-search-list" class="place-search-list hidden" role="listbox" aria-label="Matching places and areas"></ul>
              </div>
              <button type="button" id="overview-search-go" class="btn-ghost locate-btn">Find on map</button>
              <button type="button" id="overview-locate-btn" class="btn-ghost locate-btn" title="Open the live map near your current location">Locate me</button>
            </div>
            <div class="overview-cta-row">
              <button type="button" id="overview-open-map" class="btn-primary overview-cta-btn">
                <span>Open live map</span>
                <span class="overview-cta-meta">${escapeHtml(ctaMeta)}</span>
              </button>
              <button type="button" id="overview-open-places" class="btn-ghost overview-secondary-btn">Browse places &amp; areas</button>
            </div>
            <p class="overview-scope-line" aria-live="polite">${escapeHtml(snapshotLine)}</p>
          </div>
        </div>
        <figure class="overview-hero-map-card">
          <button
            type="button"
            id="overview-map-preview-btn"
            class="overview-map-preview-btn"
            aria-label="Open interactive live UK storm overflow map"
            title="Click to open interactive live map"
          >
            <img
              class="overview-map-img overview-map-img-dark"
              src="./data/live_map_dark.png"
              width="900"
              height="1020"
              alt="Unclustered snapshot of UK storm overflow monitors with modelled rivers and coastal plumes drawn underneath."
              decoding="async"
            />
            <img
              class="overview-map-img overview-map-img-light"
              src="./data/live_map_light.png"
              width="900"
              height="1020"
              alt="Unclustered snapshot of UK storm overflow monitors with modelled rivers and coastal plumes drawn underneath."
              decoding="async"
            />
            <span class="overview-map-preview-badge">Open live map &rarr;</span>
          </button>
          <figcaption class="overview-map-caption">
            Unclustered snapshot (observed monitors + 72 h model estimates beneath). Select to explore the live map.
          </figcaption>
        </figure>
      </section>

      <section class="overview-kpi-row" aria-label="Current UK monitor status counts">
        <div class="kpi">
          <div class="kpi-label">Discharging now ${explainBtn("status_discharging")}</div>
          <div class="kpi-value status-text-discharging">${stats ? discharging.toLocaleString() : "—"}</div>
          <div class="kpi-sub">${stats ? `${pct(discharging)} of ${totalMonitors.toLocaleString()} monitors` : "Loading snapshot"} &middot; Observed</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Recent (<span class="nowrap">&le;48 h</span>) ${explainBtn("status_recent_48h")}</div>
          <div class="kpi-value status-text-recent">${stats ? recent.toLocaleString() : "—"}</div>
          <div class="kpi-sub">${stats ? `${pct(recent)} of ${totalMonitors.toLocaleString()} monitors` : "Loading snapshot"} &middot; Observed</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Not discharging ${explainBtn("status_not_discharging")}</div>
          <div class="kpi-value">${stats ? notDischarging.toLocaleString() : "—"}</div>
          <div class="kpi-sub">${stats ? `${pct(notDischarging)} of ${totalMonitors.toLocaleString()} monitors` : "Loading snapshot"} &middot; Does not indicate water is safe</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Offline / no data ${explainBtn("status_offline")}</div>
          <div class="kpi-value status-text-offline">${stats ? offline.toLocaleString() : "—"}</div>
          <div class="kpi-sub">${stats ? `${pct(offline)} of ${totalMonitors.toLocaleString()} monitors` : "Loading snapshot"} &middot; Observed</div>
        </div>
      </section>

      <section class="table-card overview-section" aria-labelledby="ov-company-heading">
        <div class="card-head">
          <div>
            <h2 id="ov-company-heading">Live coverage across all 11 UK water companies</h2>
            <p class="overview-section-sub">Current monitor counts from the latest snapshot. Select a company for its profile, or Map to see it on the live map.</p>
          </div>
          <button type="button" class="btn-ghost btn-sm" id="ov-company-open-map">View all on map</button>
        </div>
        <div id="overview-company-table"></div>
      </section>

      <section class="overview-context-grid" aria-label="National trends and receiving waters">
        <div class="chart-card">
          <div class="card-head">
            <div>
              <h2>${escapeHtml(trendHeading)}</h2>
              <p class="overview-section-sub">${escapeHtml(trendSub)}</p>
            </div>
            ${explainBtn("coverage_shift_2023")}
          </div>
          <div id="overview-trend-chart">${trendCardHtml}</div>
        </div>
        <div class="table-card">
          <div class="card-head">
            <div>
              <h2>Where UK storm overflows discharge ${explainBtn("hydro_receptors")}</h2>
              <p class="overview-section-sub">Monitors grouped by receiving water type; non-river inland outfalls are excluded from river routing.</p>
            </div>
          </div>
          <div id="overview-receptor-breakdown">${receptorHtml}</div>
        </div>
      </section>

      ${notableHtml}

      <section class="overview-section" aria-labelledby="ov-explore-heading">
        <div class="overview-section-head">
          <div>
            <h2 id="ov-explore-heading">Explore evidence and methods</h2>
            <p class="overview-section-sub">Each analysis opens straight to its question, with downloadable tables and source rules.</p>
          </div>
        </div>
        <div class="overview-nav-grid">
          <button type="button" class="overview-nav-card" data-ov-tab="places">
            <h3>Places &amp; areas</h3>
            <p>Rankings and multi-year histories for constituencies, beaches, shellfish waters, rivers, AONBs and Senedd areas.</p>
          </button>
          <button type="button" class="overview-nav-card" data-ov-tab="trends">
            <h3>Trends 2021–25</h3>
            <p>Per-monitor and total annual returns across EA, NRW and SEPA, paired with Met Office annual rainfall context.</p>
          </button>
          <button type="button" class="overview-nav-card" data-ov-tab="forensics">
            <h3>Can the data be trusted?</h3>
            <p>${escapeHtml(dataQualityCopy)}</p>
          </button>
          <button type="button" class="overview-nav-card" data-ov-tab="coastal">
            <h3>Coastal waters</h3>
            <p>Tidal persistence, bathing water comparisons, and wastewater permit screening around coastal harbours.</p>
          </button>
          <button type="button" class="overview-nav-card" data-ov-tab="reaudit">
            <h3>Southern Water 2020–23 audit</h3>
            <p>Re-audit of the peer-reviewed 2021–23 Beachbuoy record: duplicate events, short spills and tidal-cycle claims.</p>
          </button>
          <button type="button" class="overview-nav-card" data-ov-tab="methods">
            <h3>Methods and data</h3>
            <p>Rules, thresholds, peer-reviewed references, static GeoJSON/JSON downloads and a local DuckDB query.</p>
          </button>
        </div>
      </section>
    </div>
  `;

  // Wire company table
  const compEl = root.querySelector<HTMLElement>("#overview-company-table");
  if (compEl && stats) {
    renderSortableTable<CompanySummary>(compEl, {
      rows: stats.companies,
      initialSort: { key: "discharging", dir: "desc" },
      rowTitle: (c) => `Open the ${COMPANY_LABELS[c.company] ?? c.company} profile`,
      onRowClick: (c) => opts.onOpenCompany(c.company),
      columns: [
        {
          key: "company",
          label: "Water company",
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
          render: (c) =>
            `<span class="status-text-discharging">${c.discharging.toLocaleString()}</span>`,
        },
        {
          key: "active_pct",
          label: "Active (%)",
          align: "right",
          sortValue: (c) => (c.discharging / Math.max(1, c.total)) * 100,
          render: (c) => `${((c.discharging / Math.max(1, c.total)) * 100).toFixed(1)}%`,
        },
        {
          key: "recent_48h",
          label: "Recent ≤48 h",
          align: "right",
          sortValue: (c) => c.recent_48h,
          render: (c) =>
            `<span class="status-text-recent">${c.recent_48h.toLocaleString()}</span>`,
        },
        {
          key: "not_discharging",
          label: "Idle",
          align: "right",
          sortValue: (c) => c.not_discharging,
          render: (c) => c.not_discharging.toLocaleString(),
        },
        {
          key: "offline",
          label: "Offline",
          align: "right",
          sortValue: (c) => c.offline,
          render: (c) => `<span class="status-text-offline">${c.offline.toLocaleString()}</span>`,
        },
        {
          key: "offline_pct",
          label: "Offline (%)",
          align: "right",
          sortValue: (c) => (c.offline / Math.max(1, c.total)) * 100,
          render: (c) => `${((c.offline / Math.max(1, c.total)) * 100).toFixed(1)}%`,
        },
        {
          key: "potential_pollution_hours",
          label: "Offline after spill (h)",
          align: "right",
          explainKey: "potential_pollution_hours",
          sortValue: (c) => c.potential_pollution_hours ?? 0,
          render: (c) =>
            ledger.sufficient
              ? (c.potential_pollution_hours ?? 0).toFixed(1)
              : `<span class="muted-inline" title="${escapeHtml(ledger.reason)}">Not enough data</span>`,
        },
        {
          key: "focus",
          label: "Map",
          align: "right",
          sortValue: () => 0,
          render: (c) =>
            `<button type="button" class="btn-ghost btn-xs overview-company-map" data-company="${escapeHtml(c.company)}" aria-label="Show ${escapeHtml(COMPANY_LABELS[c.company] ?? c.company)} on the live map">Map</button>`,
        },
      ],
    });
    // The Map button opens the live map; the rest of the row opens the profile.
    compEl.addEventListener(
      "click",
      (e) => {
        const btn = (e.target as HTMLElement).closest<HTMLButtonElement>(".overview-company-map");
        if (!btn) return;
        e.stopPropagation();
        onOpenLive({ company: btn.dataset.company });
      },
      true
    );
  } else if (compEl) {
    compEl.innerHTML = `<p class="muted-inline">Loading company monitor counts…</p>`;
  }

  // Wire chart interactivity
  const chartWrap = root.querySelector<HTMLElement>("#overview-trend-chart");
  if (chartWrap) wireChartInteractivity(chartWrap);

  // Wire primary CTAs + intent prefetch
  const openMapBtn = root.querySelector<HTMLButtonElement>("#overview-open-map");
  openMapBtn?.addEventListener("pointerenter", onPrefetchLive, { once: true });
  openMapBtn?.addEventListener("focus", onPrefetchLive, { once: true });
  openMapBtn?.addEventListener("click", () => onOpenLive());

  const previewMapBtn = root.querySelector<HTMLButtonElement>("#overview-map-preview-btn");
  previewMapBtn?.addEventListener("pointerenter", onPrefetchLive, { once: true });
  previewMapBtn?.addEventListener("focus", onPrefetchLive, { once: true });
  previewMapBtn?.addEventListener("click", () => onOpenLive());

  root.querySelector<HTMLButtonElement>("#ov-company-open-map")?.addEventListener("click", () => {
    onOpenLive();
  });
  root.querySelector<HTMLButtonElement>("#overview-open-places")?.addEventListener("click", () => {
    onOpenTab("places");
  });
  root.querySelector<HTMLButtonElement>("#ov-open-trends")?.addEventListener("click", () => {
    onOpenTab("trends");
  });
  root.querySelector<HTMLButtonElement>("#overview-locate-btn")?.addEventListener("click", () => {
    onOpenLive({ locate: true });
  });

  // Wire receptor rows
  root.querySelectorAll<HTMLButtonElement>("[data-ov-receptor]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const rc = btn.dataset.ovReceptor;
      if (rc) onOpenLive({ receptor: rc });
    });
  });

  // Wire notable events
  root.querySelectorAll<HTMLButtonElement>("[data-ov-ev-id]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ev = notableItems.find((x) => x.id === btn.dataset.ovEvId);
      if (ev) onOpenNotableEvent(ev);
    });
  });

  // Wire research nav cards
  root.querySelectorAll<HTMLButtonElement>("[data-ov-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.ovTab as TabId | undefined;
      if (tab) onOpenTab(tab);
    });
  });

  // Wire lightweight place search (lazily loads entity_index.json only on focus/input)
  const searchInput = root.querySelector<HTMLInputElement>("#overview-search-box");
  const searchList = root.querySelector<HTMLUListElement>("#overview-search-list");
  const searchGo = root.querySelector<HTMLButtonElement>("#overview-search-go");

  if (searchInput && searchList) {
    let suggestions: OverviewSuggestion[] = [];
    let activeIdx = -1;

    const closeList = () => {
      searchList.classList.add("hidden");
      searchInput.setAttribute("aria-expanded", "false");
      activeIdx = -1;
    };

    const renderList = () => {
      const q = searchInput.value.trim();
      if (!q) {
        closeList();
        return;
      }
      const bundle = getEntityIndex();
      if (!bundle) {
        searchList.innerHTML = `<li class="place-search-opt" aria-disabled="true"><span>Loading places index…</span></li>`;
        searchList.classList.remove("hidden");
        searchInput.setAttribute("aria-expanded", "true");
        return;
      }
      suggestions = searchEntityIndex(bundle, q);
      if (suggestions.length === 0) {
        searchList.innerHTML = `<li class="place-search-opt" data-ov-map-query="1"><span>Search "${escapeHtml(q)}" on live map</span><span class="place-search-kind">Outfalls / postcodes</span></li>`;
      } else {
        searchList.innerHTML = suggestions
          .map(
            (s, i) => `
            <li class="place-search-opt" role="option" aria-selected="${i === activeIdx}" data-ov-sidx="${i}">
              <span>${escapeHtml(s.label)}</span>
              <span class="place-search-kind">${escapeHtml(s.sub)}</span>
            </li>`
          )
          .join("");
      }
      searchList.classList.remove("hidden");
      searchInput.setAttribute("aria-expanded", "true");
    };

    const triggerLazyLoad = () => {
      if (!getEntityIndex()) {
        void ensureEntityIndex().then(() => {
          if (searchInput.value.trim()) renderList();
        });
      }
    };

    searchInput.addEventListener("focus", triggerLazyLoad);
    searchInput.addEventListener("input", () => {
      activeIdx = -1;
      triggerLazyLoad();
      renderList();
    });
    searchInput.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        closeList();
        return;
      }
      if (ev.key === "ArrowDown" && suggestions.length > 0) {
        ev.preventDefault();
        activeIdx = Math.min(suggestions.length - 1, activeIdx + 1);
        renderList();
        return;
      }
      if (ev.key === "ArrowUp" && suggestions.length > 0) {
        ev.preventDefault();
        activeIdx = Math.max(0, activeIdx - 1);
        renderList();
        return;
      }
      if (ev.key === "Enter") {
        ev.preventDefault();
        if (activeIdx >= 0 && suggestions[activeIdx]) {
          const picked = suggestions[activeIdx];
          closeList();
          onOpenEntity(picked.kind, picked.slug);
        } else {
          const q = searchInput.value.trim();
          closeList();
          onOpenLive(q ? { query: q } : undefined);
        }
      }
    });

    searchList.addEventListener("mousedown", (ev) => {
      const li = (ev.target as HTMLElement | null)?.closest<HTMLLIElement>(".place-search-opt");
      if (!li) return;
      ev.preventDefault();
      if (li.dataset.ovMapQuery) {
        const q = searchInput.value.trim();
        closeList();
        onOpenLive(q ? { query: q } : undefined);
        return;
      }
      const idx = Number(li.dataset.ovSidx);
      const picked = suggestions[idx];
      if (picked) {
        closeList();
        onOpenEntity(picked.kind, picked.slug);
      }
    });

    searchInput.addEventListener("blur", () => {
      window.setTimeout(closeList, 140);
    });

    searchGo?.addEventListener("click", () => {
      const q = searchInput.value.trim();
      closeList();
      onOpenLive(q ? { query: q } : undefined);
    });
  }
}
