import { countCell, countPhrase, workingCell, workingPhrase } from "./annualCounts";
import "./style.css";
import {
  mountBarChart,
  renderDailyActivityChartSvg,
  renderDailyRainSpillCalendarSvg,
  renderDiurnalChartSvg,
  renderDiurnalComparisonSvg,
  renderEcdfChartSvg,
  renderRainfallContextChartSvg,
  renderModelSeriesSvg,
  wireChartInteractivity,
} from "./charts";
import {
  COMPANY_LABELS,
  FAULT_REASON_COLORS,
  FAULT_REASON_LABELS,
  RECEPTOR_LABELS,
  SECTOR_LABELS,
  SENSOR_TYPE_COLORS,
  SENSOR_TYPE_LABELS,
  STATUS_META,
  VINTAGE_COHORT_COLORS,
  VINTAGE_COHORT_LABELS,
  WEATHER_COLORS,
  WEATHER_LABELS,
  companyRegulator,
  escapeHtml,
  formatCompact,
  formatElapsedBetween,
  formatHoursReadable,
  formatRelativeAge,
  formatUkDateTime,
  leadsToNote,
  ledgerCoverage,
  tierTag,
} from "./format";
import { renderPlacesView } from "./entities";
import { mountGlobalSearch, type GlobalResult } from "./globalSearch";
import { renderDataDictionary } from "./dataDictionary";
import { renderDataChecksPanel, type DataChecks } from "./dataChecks";
import {
  latestEffects,
  loadRevisions,
  monitorRevisionsHtml,
  renderRevisionsPanel,
  revisionLegendHtml,
  type RevisionBundle,
  type RevisionPeriod,
} from "./revisions";
import { renderUkCoastView } from "./coastUk";
import {
  readCompareList,
  renderComparePage,
  writeCompareList,
  type CompareRef,
} from "./compare";
import {
  coastalFindings,
  dataQualityFindings,
  findingsBlockHtml,
  reauditFindings,
  trendsFindings,
} from "./findings";
import {
  monitorNowHtml,
  renderCompanyProfile,
  renderMonitorProfile,
  STALE_OBSERVATION_MS,
  type ProfileCallbacks,
} from "./profiles";
import { renderOverview } from "./overview";
import {
  copyCitation,
  downloadOutfallsCsv,
  downloadSvgChartAsPng,
  setDatasetVersion,
} from "./exportUtils";
import { ObservatoryMap, type FilterResult } from "./map";
import { closePopover, explainBtn, initPopovers, openCustomPopover } from "./popover";
import {
  PlaceSearchIndex,
  computeNearbySummary,
  formatNearbyHtml,
} from "./search";
import { loadRainRadar, type RainRadar } from "./rainRadar";
import { renderSortableTable } from "./table";
import {
  loadEarlierHours,
  longOptionLabel,
  spanLabel,
  timelineHours,
  type EarlierHours,
} from "./timelineRange";
import { initTheme, onThemeChange, resolveTheme } from "./theme";
import { ensureUpstreamIndex, upstreamOfMonitor, type UpstreamIndex } from "./upstream";
import type {
  AnomalyReport,
  CoastalScopeConfig,
  CoastalScopeMode,
  CoastalStudy,
  CompanyHistoryShard,
  CompanySummary,
  DisplayState,
  EATrends,
  ReportedCountTotals,
  EntityIndexBundle,
  EntityKind,
  EntitySummary,
  ForensicAuditSummary,
  HydroReceptorsSummary,
  LegacyReaudit,
  MapColorMode,
  MonitorActivityBundle,
  MonitorHardwareSummary,
  NotableEvent,
  NotableEventsBundle,
  OutfallGeoJSON,
  OutfallProps,
  ProtectedWaterProps,
  ProtectedWatersGeoJSON,
  RiverNetworkGeoJSON,
  RiverReachProps,
  SummaryStats,
  TopBasinSummary,
  TracerMode,
  TransportTimeline,
  WWTWForensicsBundle,
} from "./types";

import {
  ALL_STATUSES,
  createDefaultCoastalState,
  createDefaultLiveState,
  createDefaultMethodsState,
  createDefaultPlacesState,
  createDefaultReauditState,
  createDefaultTrendsState,
  parseRoute,
  resolveTimelineFrameIndex,
  serializeRoute,
  VALID_TABS,
  type CameraState,
  type CoastalMode,
  type CoastalUrlState,
  type LiveUrlState,
  type MapMode,
  type MethodsUrlState,
  type PlacesUrlState,
  type ProfileUrlState,
  type ReauditMode,
  type ReauditUrlState,
  type TabId,
  type TrendsMetric,
  type TrendsNorm,
  type TrendsUrlState,
} from "./urlState";

let activeTab: TabId = "overview";
let bootHydrating = true;
let mapInstance: ObservatoryMap | null = null;
let loadedRivers: RiverNetworkGeoJSON | null = null;
let loadedTimeline: TransportTimeline | null = null;
let loadedOutfalls: OutfallGeoJSON | null = null;
let outfallsPromise: Promise<OutfallGeoJSON> | null = null;
let ensureOutfallsFn: (() => Promise<OutfallGeoJSON>) | null = null;
let outfallsLoadFailed = false;
let loadedRiverPaths: UpstreamIndex | null | undefined;
let loadedProtectedWaters: ProtectedWatersGeoJSON | null = null;
let rainRadarRequest: Promise<RainRadar | null> | null = null;
let loadedNotableEvents: NotableEventsBundle | null = null;
let loadedMonitorActivity: MonitorActivityBundle | null = null;
let loadedEntityIndex: EntityIndexBundle | null = null;
let loadedSummaryStats: SummaryStats | null = null;
let loadedEaTrends: EATrends | null = null;
let loadedHydroSummary: HydroReceptorsSummary | null = null;
let loadedForensicAudit: ForensicAuditSummary | null = null;
let latestSnapshotIso: string | null = null;
/** Hourly rounding plus one poll interval; beyond this the timeline is reported as lagging. */
const TIMELINE_LAG_TOLERANCE_H = 2;
let liveMapLoadPromise: Promise<void> | null = null;
let entityIndexPromise: Promise<EntityIndexBundle | null> | null = null;
let overviewDataPromise: Promise<void> | null = null;
let forensicsLoaded = false;
let reauditLoaded = false;
let coastalLoaded = false;
let trendsRendered = false;
let pendingOpenLiveOpts: {
  company?: string;
  receptor?: string;
  query?: string;
  locate?: boolean;
  nearby?: { lat: number; lon: number; label: string };
} | null = null;
let mountSiteSearchFn: ((input: HTMLInputElement, list: HTMLUListElement) => void) | null = null;
let setMapModeFn: ((mode: MapMode) => void) | null = null;
let syncMapModeUiFn: (() => void) | null = null;
let syncTimelineRainFn: (() => void) | null = null;
let pendingNotableEvent: NotableEvent | null = null;
let pendingInspectUid: string | null = null;
let ensureTabDataFn: ((tab: TabId) => void) | null = null;
let ensureLiveMapFn: (() => Promise<void>) | null = null;
let setLiveSubtabFn: ((subtab: "companies" | "basins") => void) | null = null;
/** Close the open phone sheet, if any. Set once the sheets are wired. */
let closeLiveSheetFn: (() => void) | null = null;
/** Apply a request made before or after the live map loaded (company, place, monitor, event). */
let consumeLivePendingFn: (() => void) | null = null;
/** Take a search result to the map. Only set while the live map is ready. */
let showResultOnMapFn: ((r: GlobalResult) => void) | null = null;
let protectedWatersVisible = false;
const historyShardCache = new Map<string, CompanyHistoryShard | null>();
let drawerDurationTimer: number | null = null;
let drawerOverlapping: OutfallProps[] = [];
const placeSearchIndex = new PlaceSearchIndex();
const riverMouthById = new Map<string, TransportTimeline["river_mouths"][number]>();
let currentFrameIdx = 0;
let currentTracerMode: TracerMode = "persistent";
let selectedOutfallUid: string | null = null;
let selectedReachLid: string | null = null;
let currentCamera: CameraState | undefined;

let placesState: PlacesUrlState = createDefaultPlacesState();
let trendsState: TrendsUrlState = createDefaultTrendsState();
let reauditState: ReauditUrlState = createDefaultReauditState();
let coastalState: CoastalUrlState = createDefaultCoastalState();
let methodsState: MethodsUrlState = createDefaultMethodsState();
let profileState: ProfileUrlState = {};
let openMonitorProfileFn: ((uid: string) => void) | null = null;
let openCompanyProfileFn: ((company: string) => void) | null = null;

let liveStateGetter: (() => LiveUrlState) | null = null;
let applyLiveRouteFn: ((live: LiveUrlState) => void) | null = null;
/** A map link opened from another view before the map has loaded. Applied once it has. */
let pendingLiveRoute: LiveUrlState | null = null;
let applyPlacesRouteFn: ((places: PlacesUrlState) => void) | null = null;
let openEntityViewFn: ((kind: EntityKind, name: string) => void) | null = null;
let applyTrendsRouteFn: ((trends: TrendsUrlState) => void) | null = null;
let applyReauditRouteFn: ((reaudit: ReauditUrlState) => void) | null = null;
let applyCoastalRouteFn: ((coastal: CoastalUrlState) => void) | null = null;
let jumpToNotableEventFn: ((ev: NotableEvent) => void) | null = null;
let urlSyncTimer: number | null = null;

function getCurrentHash(): string {
  return serializeRoute(activeTab, {
    live: liveStateGetter ? liveStateGetter() : createDefaultLiveState(),
    places: placesState,
    trends: trendsState,
    reaudit: reauditState,
    coastal: coastalState,
    methods: methodsState,
    profile: profileState,
  });
}

function getShareableUrl(): string {
  return `${window.location.origin}${window.location.pathname}${window.location.search}${getCurrentHash()}`;
}

function replaceHashNow(): void {
  const nextHash = getCurrentHash();
  if (window.location.hash !== nextHash) {
    try {
      history.replaceState(null, "", nextHash);
    } catch {
      // ignore SecurityError if replaceState is rate-limited
    }
  }
}

function pushHashNow(): void {
  try {
    history.pushState(null, "", getCurrentHash());
  } catch {
    // ignore SecurityError if pushState is rate-limited
  }
}

function scheduleUrlSync(immediate = false): void {
  // bootHydrating guards the live map while it restores its state from the
  // URL. It stays set until the map has loaded, which may never happen on a
  // visit that only uses other views, so it must not block their URL updates.
  if (bootHydrating && activeTab === "live") return;
  if (urlSyncTimer !== null) {
    window.clearTimeout(urlSyncTimer);
    urlSyncTimer = null;
  }
  if (immediate) {
    replaceHashNow();
    return;
  }
  urlSyncTimer = window.setTimeout(() => {
    urlSyncTimer = null;
    replaceHashNow();
  }, 180);
}

async function copyToClipboard(text: string): Promise<boolean> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // fall through to textarea fallback
    }
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

function handleCopyLinkClick(btn: HTMLButtonElement, labelEl?: HTMLElement | null): void {
  scheduleUrlSync(true);
  const target = labelEl ?? btn;
  const original = target.textContent ?? "Copy link";
  copyToClipboard(getShareableUrl()).then((ok) => {
    target.textContent = ok ? "Link copied" : "Copy failed";
    btn.classList.toggle("is-copied", ok);
    window.setTimeout(() => {
      target.textContent = original;
      btn.classList.remove("is-copied");
    }, 1800);
  });
}

const RESEARCH_TABS = new Set<TabId>(["trends", "forensics", "coast", "coastal", "reaudit"]);

function closeHeaderMenus(returnFocusTo?: HTMLElement | null): void {
  const researchMenu = document.getElementById("research-menu");
  const researchBtn = document.getElementById("research-menu-btn");
  const utilityMenu = document.getElementById("utility-menu");
  const utilityBtn = document.getElementById("utility-menu-btn");
  researchMenu?.classList.add("hidden");
  researchBtn?.setAttribute("aria-expanded", "false");
  utilityMenu?.classList.add("hidden");
  utilityBtn?.setAttribute("aria-expanded", "false");
  if (returnFocusTo) returnFocusTo.focus();
}

function activateTab(tab: TabId, syncHash = true): void {
  const changed = tab !== activeTab;
  activeTab = tab;
  closePopover(false);
  closeHeaderMenus();

  document.querySelectorAll<HTMLButtonElement>("[data-tab]").forEach((btn) => {
    const isTarget = btn.dataset.tab === tab;
    btn.classList.toggle("active", isTarget);
    if (btn.classList.contains("nav-item")) {
      if (isTarget) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    }
  });
  document.querySelectorAll<HTMLButtonElement>("[data-menu-tab]").forEach((btn) => {
    const isTarget = btn.dataset.menuTab === tab;
    btn.classList.toggle("active", isTarget);
  });
  const researchBtn = document.getElementById("research-menu-btn");
  if (researchBtn) {
    researchBtn.classList.toggle("active", RESEARCH_TABS.has(tab));
    if (RESEARCH_TABS.has(tab)) researchBtn.setAttribute("aria-current", "true");
    else researchBtn.removeAttribute("aria-current");
  }

  document.querySelectorAll<HTMLElement>(".panel").forEach((panel) => {
    const isTarget = panel.id === `tab-${tab}`;
    panel.classList.toggle("active", isTarget);
    panel.hidden = !isTarget;
  });

  const headerSearch = document.getElementById("global-search-box") as HTMLInputElement | null;
  if (headerSearch) {
    headerSearch.placeholder =
      tab === "live" ? "Find a place or monitor on the map" : "Search places, companies, monitors";
  }

  if (tab === "live") {
    void ensureLiveMapFn?.().then(() => {
      requestAnimationFrame(() => mapInstance?.resize());
    });
  } else {
    mapInstance?.setHoveredBasin(null);
    ensureTabDataFn?.(tab);
  }
  if (syncHash) {
    if (changed) {
      // A new view opens at its top with its own history entry, so Back returns to the last one.
      window.scrollTo({ top: 0 });
      pushHashNow();
    }
    scheduleUrlSync(true);
  }
}

function scrollToMethodAnchor(anchorId: string): void {
  requestAnimationFrame(() => {
    const target = document.getElementById(anchorId);
    if (!target) return;
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    target.classList.remove("highlight-pulse");
    void target.offsetWidth;
    target.classList.add("highlight-pulse");
  });
}

function jumpToMethod(anchorId: string): void {
  methodsState = { section: anchorId };
  activateTab("methods", true);
  scrollToMethodAnchor(anchorId);
}

function stopDrawerTimer(): void {
  if (drawerDurationTimer !== null) {
    window.clearInterval(drawerDurationTimer);
    drawerDurationTimer = null;
  }
}

async function loadCompanyHistoryShard(company: string): Promise<CompanyHistoryShard | null> {
  if (historyShardCache.has(company)) {
    return historyShardCache.get(company) ?? null;
  }
  try {
    const res = await fetch(`./data/history/${encodeURIComponent(company)}.json`);
    if (!res.ok) {
      historyShardCache.set(company, null);
      return null;
    }
    const shard: CompanyHistoryShard = await res.json();
    historyShardCache.set(company, shard);
    return shard;
  } catch {
    historyShardCache.set(company, null);
    return null;
  }
}

function formatLiveDurationSec(startIso: string | null | undefined): string | null {
  if (!startIso) return null;
  const startMs = Date.parse(startIso);
  if (!Number.isFinite(startMs)) return null;
  const diffSec = Math.max(0, Math.floor((Date.now() - startMs) / 1000));
  const d = Math.floor(diffSec / 86400);
  const h = Math.floor((diffSec % 86400) / 3600);
  const m = Math.floor((diffSec % 3600) / 60);
  const s = diffSec % 60;
  if (d > 0) return `${d} d ${h} h ${m} min`;
  if (h > 0) return `${h} h ${m} min ${s} s`;
  return `${m} min ${s} s`;
}

const mobileSheetMq = window.matchMedia("(max-width: 768px)");

/** On narrow screens the drawer is a bottom sheet: keep the marker above it. */
function syncDrawerSheet(uid: string | null): void {
  const drawer = document.getElementById("drawer");
  if (!drawer || !mapInstance) return;
  if (!mobileSheetMq.matches || drawer.classList.contains("hidden") || !uid) {
    mapInstance.keepPointAboveInset(null, 0);
    return;
  }
  requestAnimationFrame(() => {
    mapInstance?.keepPointAboveInset(uid, drawer.offsetHeight + 8);
  });
}

function wireDrawerExpand(uid: string): void {
  const drawer = document.getElementById("drawer");
  const btn = document.getElementById("drawer-expand");
  if (!drawer || !btn) return;
  drawer.classList.remove("is-expanded");
  btn.addEventListener("click", () => {
    const expanded = drawer.classList.toggle("is-expanded");
    btn.setAttribute("aria-expanded", String(expanded));
    btn.textContent = expanded ? "Less" : "More";
    drawer.scrollTop = 0;
    // An expanded sheet covers the map by choice; only keep the marker clear when collapsed.
    if (!expanded) syncDrawerSheet(uid);
  });
}

function closeDrawer(): void {
  const drawer = document.getElementById("drawer");
  if (!drawer) return;
  stopDrawerTimer();
  drawer.classList.remove("is-expanded");
  drawerOverlapping = [];
  selectedOutfallUid = null;
  selectedReachLid = null;
  drawer.classList.add("hidden");
  mapInstance?.keepPointAboveInset(null, 0);
  mapInstance?.clearSelection();
  scheduleUrlSync(true);
}

function renderDrawer(props: OutfallProps, overlapping?: OutfallProps[]): void {
  const drawer = document.getElementById("drawer")!;
  stopDrawerTimer();
  if (overlapping && overlapping.length > 1) {
    drawerOverlapping = overlapping;
  } else if (!drawerOverlapping.some((o) => o.u === props.u)) {
    drawerOverlapping = [props];
  }
  selectedOutfallUid = props.u;
  selectedReachLid = null;
  drawer.setAttribute("aria-label", "Outfall details");
  closeLiveSheetFn?.();
  drawer.classList.remove("hidden");

  const statusInfo = STATUS_META[props.s];
  const reg = companyRegulator(props.c);
  const eaBlock =
    props.ey !== undefined && props.ey !== null
      ? `<tr>
          <th>${reg} ${escapeHtml(props.ey)} Return ${explainBtn(props.ee !== null && props.ee !== undefined ? "scottish_events" : "spills_12_24h")}</th>
          <td>${escapeHtml(countPhrase(props.es, props.ee))}, ${props.eh ?? "&mdash;"} h, ${escapeHtml(workingPhrase(props.eu, props.ed))}</td>
        </tr>`
      : "";

  const weatherLabel = props.wc ? WEATHER_LABELS[props.wc] ?? props.wc : null;
  const elapsed =
    props.s === "discharging"
      ? formatElapsedBetween(props.ls)
      : formatElapsedBetween(props.ls, props.le);

  const receptorLabel = props.rc ? RECEPTOR_LABELS[props.rc] ?? props.rc : null;
  const mouthLoad = props.bs ? riverMouthById.get(props.bs) : undefined;
  const receivingWaterRow = `<tr><th>Receiving water</th><td>${
    props.lk && mapInstance?.hasReach(props.lk)
      ? `<button type="button" class="popover-link" id="drawer-receiving-water" aria-label="Show ${escapeHtml(props.rn ?? props.w)} on the map, the river reach this outfall is routed to">${escapeHtml(props.w)}</button>`
      : escapeHtml(props.w)
  }${props.crw && props.crw.toLowerCase() !== props.w.toLowerCase() ? ` <span class="muted-inline">(permit: ${escapeHtml(props.crw)})</span>` : ""}</td></tr>`;
  const receptorRow = receptorLabel
    ? `<tr><th>Water type ${explainBtn("hydro_receptors")}</th><td>${escapeHtml(receptorLabel)}</td></tr>`
    : "";
  const receptorRows = [
    props.rn
      ? `<tr><th>River routing ${explainBtn("river_transport_model")}</th><td>${escapeHtml(props.rn)}${props.rk !== null && props.rk !== undefined ? ` <span class="muted-inline">(${props.rk.toFixed(1)} km${props.th !== null && props.th !== undefined ? `, ~${props.th.toFixed(1)}h` : ""} to sea)</span>` : ""}</td></tr>`
      : "",
    mouthLoad
      ? `<tr><th>72 h mouth load ${explainBtn("coastal_plume_model")}</th><td>${tierTag("Modelled")} ${mouthLoad.total_pers_dose.toFixed(1)} relative CSO-hour index <span class="muted-inline">(${mouthLoad.max_spillers} peak active spill${mouthLoad.max_spillers === 1 ? "" : "s"} in basin)</span></td></tr>`
      : "",
    !props.bw && !props.sf && props.dbw
      ? `<tr><th>Leads to bathing or shellfish water ${explainBtn("leads_to_water")}</th><td>${escapeHtml(props.dbw)}${leadsToNote(props.dmk) ? ` <span class="muted-inline">(${leadsToNote(props.dmk)})</span>` : ""}</td></tr>`
      : "",
    props.bw
      ? `<tr><th>Bathing water</th><td>${waterLinks("beach", props.bw)}</td></tr>`
      : "",
    props.sf
      ? `<tr><th>Shellfish water</th><td>${waterLinks("shellfish", props.sf)}</td></tr>`
      : "",
  ].join("");

  // Weather class and tidal cycles describe the latest reconstructed event,
  // which may not be the discharge in progress.
  const latestEventRows = [
    weatherLabel
      ? `<tr><th>Weather class ${explainBtn("weather_attribution")}</th><td><span class="weather-pill weather-${escapeHtml(props.wc)}">${escapeHtml(weatherLabel)}</span></td></tr>`
      : "",
    props.tc !== undefined && props.tc !== null
      ? `<tr><th>M2 tidal cycles ${explainBtn("m2_tidal_cycle")}</th><td>${escapeHtml(props.tc)} cycles (about 12.42 h each)${props.s === "discharging" ? ` <span class="muted-inline">(up to when the event was last reconstructed)</span>` : ""}</td></tr>`
      : "",
  ].join("");

  // A live counter is only honest while the data is fresh. When the latest
  // observation is old, durations run to that observation, not to now.
  const observedIso = loadedSummaryStats?.observed_at_utc ?? null;
  const observedStale =
    observedIso !== null && Date.now() - new Date(observedIso).getTime() > STALE_OBSERVATION_MS;
  const tickAnchor = props.s === "discharging" ? props.ls ?? props.ss : props.s === "offline" ? props.ss : null;
  const liveTickAnchor = observedStale ? null : tickAnchor;
  const initialTick = liveTickAnchor
    ? formatLiveDurationSec(liveTickAnchor)
    : tickAnchor && observedIso
      ? formatElapsedBetween(tickAnchor, observedIso)
      : null;

  const statusSinceTxt = `${escapeHtml(formatUkDateTime(props.ss))}${props.s === "offline" && initialTick ? ` <span class="muted-inline">(offline <span id="drawer-live-elapsed">${escapeHtml(initialTick)}</span>)</span>` : ""}`;

  const nowHtml = monitorNowHtml(props, {
    durationHtml: `<span id="drawer-live-elapsed">${escapeHtml(initialTick ?? elapsed ?? "")}</span>`,
    observedIso,
    stale: observedStale,
  });

  const ppRow =
    props.pp_h && props.pp_h > 0
      ? `<tr><th>Potential pollution ${explainBtn("potential_pollution_hours")}</th><td>${tierTag("Derived")} ${props.pp_h.toFixed(1)} h offline after discharge${props.off_h ? ` <span class="muted-inline">(${props.off_h.toFixed(1)} h total offline)</span>` : ""}</td></tr>`
      : props.off_h && props.off_h > 0
        ? `<tr><th>Observed offline</th><td>${props.off_h.toFixed(1)} h in polling ledger</td></tr>`
        : "";

  const overlapIdx = drawerOverlapping.findIndex((o) => o.u === props.u);
  const overlapHtml =
    drawerOverlapping.length > 1
      ? `<div class="drawer-overlap" aria-label="Overlapping outfalls at this point">
          <button type="button" class="btn-ghost btn-xs" id="drawer-ov-prev" aria-label="Previous overlapping outfall">&lsaquo;</button>
          <select id="drawer-ov-select" class="drawer-overlap-select" aria-label="Select overlapping outfall">
            ${drawerOverlapping
              .map(
                (o, i) =>
                  `<option value="${escapeHtml(o.u)}"${o.u === props.u ? " selected" : ""}>${i + 1} of ${drawerOverlapping.length}: ${escapeHtml(o.n)} (${escapeHtml(STATUS_META[o.s].label)})</option>`
              )
              .join("")}
          </select>
          <button type="button" class="btn-ghost btn-xs" id="drawer-ov-next" aria-label="Next overlapping outfall">&rsaquo;</button>
        </div>`
      : "";

  const vintageRow = props.cl
    ? `<tr><th>Monitor installed ${explainBtn("edm_vintage")}</th><td>${escapeHtml(props.cl)}${props.cc && VINTAGE_COHORT_LABELS[props.cc] ? ` <span class="muted-inline">(${escapeHtml(VINTAGE_COHORT_LABELS[props.cc])})</span>` : ""}</td></tr>`
    : "";

  const faultRow =
    props.frt || (props.fy && props.fy > 0)
      ? `<tr><th>&lt;90% Fault ${explainBtn("edm_fault_reason")}</th><td>${props.frt ? escapeHtml(props.frt) : "None in latest year"}${props.fy && props.fy > 0 ? ` <span class="muted-inline">(${props.fy} yr${props.fy > 1 ? "s" : ""} &lt;90% fault)</span>` : ""}</td></tr>`
      : "";

  const sensorLabel = props.st ? SENSOR_TYPE_LABELS[props.st] ?? props.st : null;
  const sensorDetail = [props.smf, props.smd].filter(Boolean).join(" ");
  const sensorRow = sensorLabel
    ? `<tr><th>Sensor hardware ${explainBtn("sensor_hardware_eir")}</th><td>${escapeHtml(sensorLabel)}${sensorDetail ? ` <span class="muted-inline">(${escapeHtml(sensorDetail)})</span>` : ""}${props.sm ? ` &middot; <span class="muted-inline">${escapeHtml(props.sm)}</span>` : ""}</td></tr>`
    : `<tr><th>Sensor hardware ${explainBtn("sensor_hardware_eir")}</th><td><span class="muted-inline">Undisclosed (EIR required)</span></td></tr>`;

  drawer.innerHTML = `
    <div class="drawer-head">
      <span class="badge ${escapeHtml(props.s)}">${escapeHtml(statusInfo.label)}</span>
      <button type="button" class="btn-ghost btn-xs drawer-expand" id="drawer-expand" aria-expanded="false" aria-controls="drawer">More</button>
      <button type="button" class="drawer-close" id="drawer-close" aria-label="Close outfall details">&times;</button>
    </div>
    ${overlapHtml}
    <h3 class="drawer-title">${escapeHtml(props.n)}</h3>
    <p class="drawer-sub">
      <button type="button" class="popover-link" id="drawer-company-link">${escapeHtml(COMPANY_LABELS[props.c] ?? props.c)}</button> &middot; ID: <code>${escapeHtml(props.id)}</code>
    </p>
    <div class="drawer-now drawer-now-${escapeHtml(props.s)}" aria-live="polite">${nowHtml}</div>
    <div class="drawer-actions">
      <button type="button" class="btn-primary btn-sm" id="drawer-open-profile">Monitor page</button>
      <button type="button" class="btn-ghost btn-sm" id="drawer-zoom">Zoom in</button>
      ${props.lk ? `<button type="button" class="btn-ghost btn-sm" id="drawer-trace">Trace to sea</button>` : ""}
      <button type="button" class="btn-ghost btn-sm" id="drawer-copy-link">Copy link</button>
      <button type="button" class="btn-ghost btn-sm" id="drawer-copy-cite">Copy citation</button>
    </div>
    <div class="drawer-tabs" role="tablist" aria-label="Outfall detail views">
      <button type="button" class="drawer-tab active" role="tab" aria-selected="true" data-dtab="overview">Overview</button>
      <button type="button" class="drawer-tab" role="tab" aria-selected="false" data-dtab="spills">Spill history</button>
      <button type="button" class="drawer-tab" role="tab" aria-selected="false" data-dtab="offline">Offline history</button>
    </div>
    <div id="drawer-tab-overview">
      <h4 class="drawer-section-head">Where it discharges</h4>
      <table class="drawer-table">
        ${receivingWaterRow}
        ${receptorRows}
        ${receptorRow}
      </table>

      <h4 class="drawer-section-head">Record</h4>
      <table class="drawer-table">
        ${eaBlock}
        ${ppRow}
        ${props.co ? `<tr><th>Constituency</th><td><button type="button" class="popover-link drawer-entity-link" data-ekind="constituency" data-ename="${escapeHtml(props.co)}">${escapeHtml(props.co)}</button></td></tr>` : ""}
        ${props.scn ? `<tr><th>Senedd constituency</th><td><button type="button" class="popover-link drawer-entity-link" data-ekind="senedd" data-ename="${escapeHtml(props.scn)}">${escapeHtml(props.scn)}</button></td></tr>` : ""}
        ${props.ao?.length ? `<tr><th>AONB / landscape ${explainBtn("aonb_protected_landscape")}</th><td>${props.ao.map((a) => `<button type="button" class="popover-link drawer-entity-link" data-ekind="aonb" data-ename="${escapeHtml(a)}">${escapeHtml(a)}</button>`).join(", ")}</td></tr>` : ""}
      </table>

      ${latestEventRows ? `<h4 class="drawer-section-head">Latest recorded event</h4>
      <table class="drawer-table">
        <tr><th>Started</th><td>${props.ls ? escapeHtml(formatUkDateTime(props.ls)) : "&mdash;"}</td></tr>
        <tr><th>Stopped</th><td>${props.le ? escapeHtml(formatUkDateTime(props.le)) : props.s === "discharging" ? "Ongoing" : "&mdash;"}</td></tr>
        ${latestEventRows}
      </table>` : ""}

      <details class="drawer-more">
        <summary>Technical detail <span class="muted-inline">Permit, capacity, monitor hardware</span></summary>
        <table class="drawer-table">
          <tr><th>Permit ${explainBtn("dwf_consent")}</th><td>${escapeHtml(props.p ?? "Not matched")}${props.dwf ? ` ${tierTag("Reported")} <span class="muted-inline">DWF ${props.dwf.toLocaleString()} m&sup3;/d</span>` : ""}</td></tr>
          ${props.fft || props.stk || (props.uv !== undefined && props.uv !== null) ? `<tr><th>WwTW capacity</th><td>${tierTag("Reported")} ${props.fft ? `FFT ${props.fft.toLocaleString()} L/s` : "FFT &mdash;"}${props.stk ? ` &middot; Tank ${props.stk.toLocaleString()} m&sup3;` : ""}${props.uv !== undefined && props.uv !== null ? ` &middot; UV ${props.uv ? "Yes" : "No"}` : ""}</td></tr>` : ""}
          ${props.cdm !== undefined && props.cdm !== null && props.cdm > 500 ? `<tr><th>Distance from permit location ${explainBtn("consent_coord_discrepancy")}</th><td>${tierTag("Derived")} ${Math.round(props.cdm).toLocaleString()} m from permit grid reference</td></tr>` : ""}
          ${props.at ? `<tr><th>Asset type</th><td>${escapeHtml(props.at)}</td></tr>` : ""}
          ${vintageRow}
          ${faultRow}
          ${sensorRow}
          <tr><th>Status since</th><td>${statusSinceTxt}</td></tr>
          <tr><th>Feed ID</th><td><code>${escapeHtml(props.id)}</code></td></tr>
        </table>
      </details>
    </div>
    <div id="drawer-tab-spills" class="hidden"></div>
    <div id="drawer-tab-offline" class="hidden"></div>
  `;

  wireDrawerExpand(props.u);
  syncDrawerSheet(props.u);
  document.getElementById("drawer-open-profile")?.addEventListener("click", () => openMonitorProfileFn?.(props.u));
  document.getElementById("drawer-company-link")?.addEventListener("click", () => openCompanyProfileFn?.(props.c));

  if (liveTickAnchor && (props.s === "discharging" || props.s === "offline")) {
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const periodMs = reduced ? 30_000 : 1_000;
    drawerDurationTimer = window.setInterval(() => {
      const el = document.getElementById("drawer-live-elapsed");
      if (!el) {
        stopDrawerTimer();
        return;
      }
      const next = formatLiveDurationSec(liveTickAnchor);
      if (next) el.textContent = next;
    }, periodMs);
  }

  // Overlapping outfall selector handlers
  if (drawerOverlapping.length > 1) {
    const pickIdx = (nextIdx: number) => {
      const target = drawerOverlapping[(nextIdx + drawerOverlapping.length) % drawerOverlapping.length];
      if (target) {
        mapInstance?.focusOutfall(target.u, false);
        renderDrawer(target, drawerOverlapping);
      }
    };
    document.getElementById("drawer-ov-prev")?.addEventListener("click", () => pickIdx(overlapIdx - 1));
    document.getElementById("drawer-ov-next")?.addEventListener("click", () => pickIdx(overlapIdx + 1));
    document.getElementById("drawer-ov-select")?.addEventListener("change", (ev) => {
      const uid = (ev.target as HTMLSelectElement).value;
      const target = drawerOverlapping.find((o) => o.u === uid);
      if (target) {
        mapInstance?.focusOutfall(target.u, false);
        renderDrawer(target, drawerOverlapping);
      }
    });
  }

  // Drawer tab switching & lazy history loading
  let historyHydrated = false;
  const hydrateHistoryTabs = async () => {
    if (historyHydrated) return;
    historyHydrated = true;
    const spillsPane = document.getElementById("drawer-tab-spills");
    const offlinePane = document.getElementById("drawer-tab-offline");
    if (spillsPane) spillsPane.innerHTML = `<p class="muted-inline">Loading outfall history&hellip;</p>`;
    if (offlinePane) offlinePane.innerHTML = `<p class="muted-inline">Loading offline intervals&hellip;</p>`;

    const shard = await loadCompanyHistoryShard(props.c);
    if (selectedOutfallUid !== props.u) return;
    const entry = shard?.assets?.[props.u];

    if (entry?.rs) {
      const coords = mapInstance?.getOutfallCoords(props.u);
      if (coords) {
        mapInstance?.setRainStationLink(coords[0], coords[1], entry.rs.lon, entry.rs.lat, entry.rs.id);
      }
    } else {
      mapInstance?.clearRainStationLink();
    }

    if (spillsPane) {
      const eaRows = entry?.ea ?? [];
      const eaHtml = eaRows.length
        ? `<h4 style="margin:0.2rem 0 0.35rem">Annual returns ${tierTag("Reported")} ${explainBtn("outfall_history_ledger")}</h4>
           <table class="mini-table">
             <thead><tr><th>Year</th><th class="num">Spills</th><th class="num">Hours</th><th class="num">Working</th></tr></thead>
             <tbody>${eaRows
               .map(
                 ([yr, sp, hr, up, events, days]) =>
                   `<tr><td>${yr}</td><td class="num">${escapeHtml(countCell(sp, events))}</td><td class="num">${hr !== null ? hr.toLocaleString() : "&mdash;"}</td><td class="num">${escapeHtml(workingCell(up, days))}</td></tr>`
               )
               .join("")}</tbody>
           </table>`
        : `<p class="muted-inline">No multi-year EA/NRW/SEPA annual return rows matched for this monitor.</p>`;

      const calHtml = entry?.dy?.length
        ? `<h4 style="margin:0.75rem 0 0.35rem">Daily discharge and rain</h4>${renderDailyRainSpillCalendarSvg(entry.dy)}`
        : "";

      const evRows = entry?.ev ?? [];
      const evHtml = evRows.length
        ? `<h4 style="margin:0.75rem 0 0.35rem">Reconstructed events (${evRows.length}) ${tierTag("Derived")}</h4>
           <div style="max-height:170px;overflow-y:auto">
             <table class="mini-table">
               <thead><tr><th>Start (UK)</th><th class="num">Duration</th><th>Class</th></tr></thead>
               <tbody>${evRows
                 .slice(0, 30)
                 .map(([s, _e, mins, wc, intr]) => {
                   const dur = mins !== null ? `${(mins / 60).toFixed(1)} h` : "Ongoing";
                   const lbl = wc ? WEATHER_LABELS[wc] ?? wc : intr ? "Offline interrupt" : "—";
                   return `<tr><td>${escapeHtml(formatUkDateTime(s))}</td><td class="num">${escapeHtml(dur)}</td><td>${escapeHtml(lbl)}</td></tr>`;
                 })
                 .join("")}</tbody>
             </table>
           </div>`
        : `<p class="muted-inline">No reconstructed spill events recorded in the local ledger window.</p>`;

      const coverageNote = shard && !shard.has_historical_api
        ? `<p class="footnote" style="margin-top:0.55rem">${escapeHtml(COMPANY_LABELS[props.c] ?? props.c)} does not publish a live historical events API; reconstructed live events cover only this ledger's observation window${shard.ledger_start_utc ? ` (from ${escapeHtml(formatUkDateTime(shard.ledger_start_utc))})` : ""}. Annual returns above provide 2021&ndash;2025 totals.</p>`
        : "";

      const revHtml = `<h4 style="margin:0.75rem 0 0.35rem">Revised times ${tierTag("Derived")} ${explainBtn("timestamp_revisions")}</h4><div id="drawer-revisions"><p class="muted-inline">Loading revised times&hellip;</p></div>`;
      spillsPane.innerHTML = eaHtml + calHtml + evHtml + revHtml + coverageNote;
      void loadRevisions().then((b) => {
        const el = document.getElementById("drawer-revisions");
        if (el && selectedOutfallUid === props.u) el.innerHTML = monitorRevisionsHtml(b, props.u);
      });
      wireChartInteractivity(spillsPane);
    }

    if (offlinePane) {
      const offRows = entry?.off ?? [];
      if (!offRows.length) {
        offlinePane.innerHTML = `<p class="muted-inline">No offline intervals recorded for this monitor in the current polling ledger.</p>`;
      } else {
        const ppCount = offRows.filter((r) => r[3] === 1).length;
        offlinePane.innerHTML = `
          <p class="footnote" style="margin:0 0 0.45rem">
            ${tierTag("Derived")} ${offRows.length} offline period${offRows.length === 1 ? "" : "s"} recorded (${ppCount} immediately following an active discharge).
            ${explainBtn("potential_pollution_hours")}
          </p>
          <div style="max-height:220px;overflow-y:auto">
            <table class="mini-table">
              <thead><tr><th>Start (UK)</th><th class="num">Duration</th><th>Context</th></tr></thead>
              <tbody>${offRows
                .map(([s, e, mins, wasDis]) => {
                  const dur = e ? `${(mins / 60).toFixed(1)} h` : "Ongoing";
                  const ctx = wasDis ? "Offline while discharging" : "Offline (idle before)";
                  return `<tr><td>${escapeHtml(formatUkDateTime(s))}</td><td class="num">${escapeHtml(dur)}</td><td>${escapeHtml(ctx)}</td></tr>`;
                })
                .join("")}</tbody>
            </table>
          </div>
        `;
      }
    }
  };

  drawer.querySelectorAll<HTMLButtonElement>(".drawer-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.dataset.dtab ?? "overview";
      drawer.querySelectorAll<HTMLButtonElement>(".drawer-tab").forEach((b) => {
        const act = b.dataset.dtab === tab;
        b.classList.toggle("active", act);
        b.setAttribute("aria-selected", String(act));
      });
      document.getElementById("drawer-tab-overview")?.classList.toggle("hidden", tab !== "overview");
      document.getElementById("drawer-tab-spills")?.classList.toggle("hidden", tab !== "spills");
      document.getElementById("drawer-tab-offline")?.classList.toggle("hidden", tab !== "offline");
      if (tab !== "overview") {
        void hydrateHistoryTabs();
      }
    });
  });

  document.getElementById("drawer-close")?.addEventListener("click", closeDrawer);
  document.getElementById("drawer-zoom")?.addEventListener("click", () => {
    mapInstance?.zoomToOutfall(props.u);
  });
  document.getElementById("drawer-trace")?.addEventListener("click", () => {
    if (props.lk) mapInstance?.traceOutfallToSea(props.lk, true);
  });
  document.getElementById("drawer-receiving-water")?.addEventListener("click", () => {
    if (props.lk) mapInstance?.focusReach(props.lk);
  });
  if (props.lk) {
    mapInstance?.traceOutfallToSea(props.lk, false);
  } else {
    mapInstance?.clearPathToSea();
  }
  mapInstance?.clearRainStationLink();
  document.getElementById("drawer-copy-link")?.addEventListener("click", (e) => {
    handleCopyLinkClick(e.currentTarget as HTMLButtonElement);
  });
  document.getElementById("drawer-copy-cite")?.addEventListener("click", (e) => {
    void copyCitation(
      {
        title: `${props.n} (${COMPANY_LABELS[props.c] ?? props.c}, ID ${props.id})`,
        source: "Live telemetry feed & EA/NRW/SEPA annual returns",
        tier: "Observed",
        buildDateIso: latestSnapshotIso,
      },
      e.currentTarget as HTMLButtonElement
    );
  });
  drawer.querySelectorAll<HTMLButtonElement>(".drawer-entity-link").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.ekind as EntityKind | undefined;
      const nm = btn.dataset.ename;
      if (k && nm) openEntityViewFn?.(k, nm);
    });
  });
  scheduleUrlSync(true);
}

function renderReachDrawer(props: RiverReachProps): void {
  const drawer = document.getElementById("drawer")!;
  selectedReachLid = props.lid;
  selectedOutfallUid = null;
  drawer.setAttribute("aria-label", "River reach details");
  closeLiveSheetFn?.();
  drawer.classList.remove("hidden");
  drawer.classList.remove("is-expanded");
  mapInstance?.keepPointAboveInset(null, 0);
  mapInstance?.traceOutfallToSea(props.lid, false);

  const tl = loadedTimeline;
  const feat = loadedRivers?.features.find((f) => f.properties.lid === props.lid);
  const fid = feat?.id;
  const span = `last ${spanLabel(timelineHours(tl?.timestamps ?? []))}`;
  let seriesHtml = `<p class="muted-inline" style="margin:0.4rem 0">In the model, too little from the ${span} passes this stretch to draw a chart. That does not mean the water is clean.</p>`;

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
      const [title, yUnit] =
        currentTracerMode === "spill_count"
          ? [`Upstream discharges passing, ${span}`, "Discharges at once"]
          : currentTracerMode === "bacteria"
            ? [`E. coli passing, ${span}`, "Relative E. coli index (no physical unit)"]
            : [`Load passing, ${span}`, "Relative CSO-hour index (no physical unit)"];
      seriesHtml = renderModelSeriesSvg({
        timestamps: tl.timestamps,
        values: vals,
        activeIdx: currentFrameIdx,
        title,
        yUnit,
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
            <td class="num">${c.lag_h.toFixed(1)}</td>
            <td class="num">${c.share_pct.toFixed(0)}</td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="3" class="muted-inline">No upstream overflow adds enough in the last 72 h to list.</td></tr>`;

  drawer.innerHTML = `
    <div class="drawer-head">
      <span class="scope-badge">River stretch</span>
      <button type="button" class="drawer-close" id="drawer-close" aria-label="Close reach details">&times;</button>
    </div>
    <h3 class="drawer-title">${escapeHtml(props.n)}</h3>
    <p class="drawer-sub">Basin: ${escapeHtml(props.bn)} &middot; stream order ${escapeHtml(props.ord)} &middot; ${props.dk.toFixed(1)} km${props.th !== null && props.th !== undefined ? ` (about ${props.th.toFixed(1)} h)` : ""} to sea</p>
    <div class="drawer-actions">
      <button type="button" class="btn-ghost btn-sm" id="drawer-reach-zoom">Zoom to reach</button>
      <button type="button" class="btn-ghost btn-sm" id="drawer-reach-trace">Trace to sea</button>
      <button type="button" class="btn-ghost btn-sm" id="drawer-reach-copy-link">Copy link</button>
    </div>
    <table class="drawer-table">
      ${props.dbw ? `<tr><th>Leads to bathing or shellfish water ${explainBtn("leads_to_water")}</th><td>${escapeHtml(props.dbw)}${leadsToNote(props.dmk) ? ` <span class="muted-inline">(${leadsToNote(props.dmk)})</span>` : ""}</td></tr>` : ""}
      <tr><th>Upstream spills, 2025</th><td>${escapeHtml(countPhrase(props.as || !props.ae ? props.as ?? 0 : null, props.ae || null))} (${escapeHtml((props.ah ?? 0).toLocaleString())} h) ${tierTag("Reported")}</td></tr>
      <tr><th>Monitored overflows upstream</th><td>${escapeHtml((props.ao ?? 0).toLocaleString())} ${tierTag("Derived")}</td></tr>
      <tr><th>Highest load, last 72 h ${explainBtn("river_transport_model")}</th><td>${props.pkp.toFixed(2)} on a relative index${props.ms > 0 ? `, with up to ${props.ms} ${props.ms === 1 ? "discharge" : "discharges"} at once` : ""} ${tierTag("Modelled")}</td></tr>
    </table>
    <div style="margin:0.65rem 0">${seriesHtml}</div>
    <div class="table-scroll" style="max-height:170px;overflow-y:auto">
      <table class="mini-table">
        <thead><tr><th>Upstream overflow</th><th class="num">Travel time (h)</th><th class="num">Share of load, last 72 h (%)</th></tr></thead>
        <tbody>${contribRows}</tbody>
      </table>
    </div>
  `;

  document.getElementById("drawer-close")?.addEventListener("click", closeDrawer);
  document.getElementById("drawer-reach-zoom")?.addEventListener("click", () => {
    mapInstance?.zoomToReach(props.lid);
  });
  document.getElementById("drawer-reach-trace")?.addEventListener("click", () => {
    mapInstance?.traceOutfallToSea(props.lid, true);
  });
  document.getElementById("drawer-reach-copy-link")?.addEventListener("click", (e) => {
    handleCopyLinkClick(e.currentTarget as HTMLButtonElement);
  });
  drawer.querySelectorAll<HTMLButtonElement>(".reach-cso-link").forEach((btn) => {
    btn.addEventListener("click", () => {
      const uid = btn.dataset.uid;
      if (uid) mapInstance?.focusOutfall(uid);
    });
  });
  scheduleUrlSync(true);
}

/** One link for each water in a field that can list several ("A; B"). */
function waterLinks(kind: EntityKind, names: string): string {
  return names
    .split(";")
    .map((n) => escapeHtml(n.trim()))
    .map((n) => `<button type="button" class="popover-link drawer-entity-link" data-ekind="${kind}" data-ename="${n}">${n}</button>`)
    .join("; ");
}

function renderProtectedWaterDrawer(props: ProtectedWaterProps): void {
  const drawer = document.getElementById("drawer")!;
  selectedOutfallUid = null;
  selectedReachLid = null;
  drawer.setAttribute("aria-label", "Protected water details");
  closeLiveSheetFn?.();
  drawer.classList.remove("hidden");
  drawer.classList.remove("is-expanded");
  mapInstance?.keepPointAboveInset(null, 0);

  // The export writes "Designated" or "Not designated" for a bathing water that has no grade.
  const undesignated = props.classification === "Not designated";
  const kindLabel =
    props.kind !== "bathing"
      ? "Shellfish water"
      : undesignated
        ? "Bathing water, not designated"
        : "Designated bathing water";
  const hasGrade = props.kind === "bathing" && !undesignated && props.classification !== "Designated";
  const gradeHtml = hasGrade
    ? `${escapeHtml(props.classification)} <span class="muted-inline">(${props.classification_year ? `${Number(props.classification_year)} ` : ""}annual regulatory grade)</span>`
    : `— <span class="muted-inline">(${undesignated ? "not on the official list for England or Wales" : "no grade in the source"})</span>`;
  // With no linked monitor nothing is measured here, so no row may read 0.
  const linked = Number(props.outfalls);
  const count = (n: number) => (linked ? Number(n).toLocaleString() : "—");
  drawer.innerHTML = `
    <div class="drawer-head">
      ${tierTag("Reported")}
      <button type="button" class="drawer-close" id="drawer-close" aria-label="Close details">&times;</button>
    </div>
    <h3 class="drawer-title">${escapeHtml(props.name)}</h3>
    <p class="drawer-sub">${escapeHtml(kindLabel)} &middot; ${escapeHtml(props.country)}</p>
    <div class="drawer-actions">
      <button type="button" class="btn-ghost btn-sm" id="pw-filter-map">Filter map to this site</button>
    </div>
    <table class="drawer-table">
      <tr><th>Classification</th><td>${gradeHtml}</td></tr>
      <tr><th>Linked monitors</th><td>${linked ? `${linked.toLocaleString()} outfalls` : "None"}</td></tr>
      <tr><th>Discharging now</th><td>${count(props.discharging)}</td></tr>
      <tr><th>Recent (&le;48 h)</th><td>${count(props.recent_48h)}</td></tr>
      <tr><th>Offline / no data</th><td>${count(props.offline)}</td></tr>
      <tr><th>2025 annual return</th><td>${linked ? `${escapeHtml(countPhrase(props.spills_2025, props.events_2025))} (${count(props.hours_2025)} h)` : "—"}</td></tr>
      <tr><th>Source</th><td>${escapeHtml(props.source)}</td></tr>
    </table>
    ${linked ? "" : `<p class="footnote" style="margin-top:0.65rem">No monitor is linked to this water. That does not show that no overflow affects it.</p>`}
    <p class="footnote" style="margin-top:0.65rem">
      Annual bathing water classifications reflect multi-year regulatory samples and never indicate current bacterial levels or whether water is safe to enter.
    </p>
  `;

  document.getElementById("drawer-close")?.addEventListener("click", closeDrawer);
  document.getElementById("pw-filter-map")?.addEventListener("click", () => {
    const nameEl = document.getElementById("name-filter") as HTMLInputElement | null;
    if (nameEl) {
      nameEl.value = props.name;
      nameEl.dispatchEvent(new Event("input", { bubbles: true }));
    }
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
        label: "72 h model load",
        align: "right",
        explainKey: "coastal_plume_model",
        sortValue: (b) => b.active_72h_dose,
        render: (b) => b.active_72h_dose.toFixed(1),
      },
      {
        key: "annual_2025_hours",
        label: "2025 (h)",
        align: "right",
        sortValue: (b) => b.annual_2025_hours,
        render: (b) => formatHoursReadable(b.annual_2025_hours),
      },
    ],
  });
}

function renderFreshnessPill(stats: SummaryStats): void {
  const btn = document.getElementById("freshness-btn");
  if (!btn) return;
  const observedIso = stats.observed_at_utc ?? stats.generated_at_utc;
  const age = formatRelativeAge(observedIso);
  btn.textContent = age ? `Observed ${age}` : `Observed ${formatUkDateTime(observedIso)}`;
  btn.title = `Latest observation ${formatUkDateTime(observedIso)}; site built ${formatUkDateTime(stats.generated_at_utc)}. Click for per-company timestamps.`;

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
      "How fresh the data is",
      `<p class="popover-summary">Latest observation <strong>${escapeHtml(
        formatUkDateTime(observedIso)
      )}</strong>. Site built <strong>${escapeHtml(
        formatUkDateTime(stats.generated_at_utc)
      )}</strong>. The site is rebuilt after the 15-minute polls. A build takes time and can cover several polls.</p>
      <div class="table-scroll" style="max-height:220px;overflow-y:auto">
        <table class="mini-table">
          <thead><tr><th>Company</th><th>Latest observation</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`
    );
  });
}

// The status buttons are the summary line, the filter and the key for live status.
// Each count respects every filter except status, so an unselected status keeps its number.
function renderStatusCounts(counts: Record<DisplayState, number>): void {
  document.querySelectorAll<HTMLElement>("[data-status-count]").forEach((el) => {
    el.textContent = counts[el.dataset.statusCount as DisplayState].toLocaleString();
  });
}

function renderCompanyTable(
  stats: SummaryStats,
  activeCompany: string,
  onSelectCompany: (company: string) => void
): void {
  const tbl = document.getElementById("company-table")!;
  renderSortableTable<CompanySummary>(tbl, {
    rows: stats.companies,
    initialSort: { key: "discharging", dir: "desc" },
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
        label: "Company",
        sortValue: (c) => COMPANY_LABELS[c.company] ?? c.company,
        render: (c) =>
          `<span class="row-link">${escapeHtml(COMPANY_LABELS[c.company] ?? c.company)}</span>`,
      },
      {
        key: "discharging",
        label: "Active",
        align: "right",
        sortValue: (c) => c.discharging,
        render: (c) => `<span class="status-text-discharging">${c.discharging.toLocaleString()}</span>`,
      },
      {
        key: "offline",
        label: "Offline",
        align: "right",
        sortValue: (c) => c.offline,
        render: (c) => `<span class="status-text-offline">${c.offline.toLocaleString()}</span>`,
      },
    ],
  });
}

type KeyFilter = { mode: "fault_reason" | "vintage"; value: string };

/** Colour rows of the key. Fault reasons and monitor ages also filter the map. */
function renderColourKey(
  mode: MapColorMode,
  hw: MonitorHardwareSummary | null,
  revisedHtml: string,
  activeFilter: string
): void {
  const body = document.getElementById("legend-colour-rows");
  if (!body) return;

  const dot = (color: string) => `<span class="legend-dot" style="background:${color}"></span>`;
  const row = (color: string, label: string) =>
    `<div class="legend-row">${dot(color)}<span>${escapeHtml(label)}</span></div>`;
  const filterRow = (value: string, color: string, label: string) =>
    `<button type="button" class="legend-row key-filter" data-key-filter="${escapeHtml(value)}" aria-pressed="${activeFilter === value}">${dot(color)}<span>${escapeHtml(label)}</span></button>`;
  const note = (text: string) => `<p class="legend-note">${escapeHtml(text)}</p>`;

  let html = "";
  if (mode === "status") {
    html = note("Colours match the status buttons above the map (observed).");
  } else if (mode === "revised") {
    html = revisedHtml;
  } else if (mode === "fault_reason") {
    html =
      note("Monitors working under 90% of the year, from annual returns (reported). Select a reason to show only those.") +
      Object.entries(FAULT_REASON_LABELS)
        .filter(([k]) => k === activeFilter || !hw || hw.fault_reasons_latest.some((r) => r.reason === k))
        .map(([k, lbl]) => filterRow(k, FAULT_REASON_COLORS[k] ?? "var(--cat-slate-light)", lbl))
        .join("") +
      row("var(--cat-slate-dark)", "90% or more, or no fault given");
  } else if (mode === "vintage") {
    html =
      note("Year the monitor started, from annual returns (reported). Select a period to show only those.") +
      Object.entries(VINTAGE_COHORT_LABELS)
        .map(([k, lbl]) => filterRow(k, VINTAGE_COHORT_COLORS[k] ?? "var(--cat-slate-dark)", lbl))
        .join("") +
      row("var(--cat-slate-dark)", "Unknown or unmatched");
  } else {
    const types =
      hw && hw.sensor_types.length > 0
        ? hw.sensor_types.slice(0, 8).map((s) => s.sensor_type)
        : Object.keys(SENSOR_TYPE_LABELS).slice(0, 6);
    html =
      note("Disclosed by water companies on request (reported).") +
      types
        .map((t) => row(SENSOR_TYPE_COLORS[t] ?? "var(--cat-slate-light)", SENSOR_TYPE_LABELS[t] ?? t))
        .join("") +
      row("var(--cat-slate-dark)", "Not disclosed");
  }

  // Selecting a row redraws the rows, so put keyboard focus back on the same one.
  const focused = document.activeElement as HTMLElement | null;
  const focusedValue = focused && body.contains(focused) ? focused.dataset.keyFilter : undefined;
  body.innerHTML = html;
  if (focusedValue) {
    body.querySelector<HTMLElement>(`[data-key-filter="${CSS.escape(focusedValue)}"]`)?.focus();
  }
}

function renderForensicsTab(
  fa: ForensicAuditSummary | null,
  anomaly: AnomalyReport | null,
  hw: MonitorHardwareSummary | null,
  onInspectOutfall: (uid: string) => void,
  onApplyMonitorView: (opts: { colorMode: MapColorMode; faultReason?: string; vintageCohort?: string }) => void
): void {
  const root = document.getElementById("forensics-content")!;
  if (!fa && !anomaly && !hw) {
    root.innerHTML = `<div class="info-card">Data-quality audit and ML anomaly bundles could not be loaded.</div>`;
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
    const weatherParts = ["storm", "low_rain", "dry_day", "infiltration_tail", "unknown"].map((key) => ({
      key,
      label: WEATHER_LABELS[key],
      color: WEATHER_COLORS[key],
      n: fa.weather_breakdown[key] ?? 0,
    }));

    faHtml = `
      <div class="table-card">
        <div class="card-head">
          <h2>Live data-quality audit &amp; UK annual return cross-walk</h2>
          <span class="scope-badge">All 11 WaSCs &middot; ${fa.live_events_analyzed.toLocaleString()} reconstructed events</span>
        </div>
        <div class="kpi-strip">
          <div class="kpi">
            <div class="kpi-label">Matched to annual returns ${explainBtn("ea_crosswalk")}</div>
            <div class="kpi-value">${fa.ea_crosswalk_matched.toLocaleString()} (${fa.ea_crosswalk_pct}%)</div>
            <div class="kpi-sub">of ${fa.total_live_assets.toLocaleString()} live monitors</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Events matched to rainfall ${explainBtn("weather_attribution")}</div>
            <div class="kpi-value">${matched.toLocaleString()} (${matchedPct}%)</div>
            <div class="kpi-sub">${unknown.toLocaleString()} unmatched (${unknownPct}%)</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Dry-day events ${explainBtn("flag_dry_day")}</div>
            <div class="kpi-value">${dry.toLocaleString()}</div>
            <div class="kpi-sub">${((dry / Math.max(1, matched)) * 100).toFixed(1)}% of weather-matched</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Storm events ${explainBtn("weather_attribution")}</div>
            <div class="kpi-value">${storm.toLocaleString()}</div>
            <div class="kpi-sub">${((storm / Math.max(1, matched)) * 100).toFixed(1)}% of weather-matched</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Low-rain events ${explainBtn("weather_attribution")}</div>
            <div class="kpi-value">${lowRain.toLocaleString()}</div>
            <div class="kpi-sub">${((lowRain / Math.max(1, matched)) * 100).toFixed(1)}% of weather-matched</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Infiltration-tail events ${explainBtn("weather_attribution")}</div>
            <div class="kpi-value">${infTail.toLocaleString()}</div>
            <div class="kpi-sub">${((infTail / Math.max(1, matched)) * 100).toFixed(1)}% of weather-matched</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Coastal events of 1 tidal cycle or more ${explainBtn("m2_tidal_cycle")}</div>
            <div class="kpi-value">${fa.coastal_events_spanning_full_tidal_cycle.toLocaleString()} / ${fa.coastal_events_analyzed.toLocaleString()}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Offline readings in rain ${explainBtn("storm_blackout")}</div>
            <div class="kpi-value">${fa.storm_blackouts_detected.toLocaleString()}</div>
          </div>
          ${(() => {
            const ppHrs =
              fa.total_potential_pollution_hours ??
              loadedSummaryStats?.total_potential_pollution_hours ??
              0;
            const ppInts =
              fa.offline_while_discharging_events ??
              (loadedSummaryStats?.companies ?? []).reduce(
                (acc, c) => acc + (c.offline_interrupts ?? 0),
                0
              );
            const ledger = ledgerCoverage(loadedSummaryStats);
            if (!ledger.sufficient) {
              return `<div class="kpi">
              <div class="kpi-label">Potential pollution ${explainBtn("potential_pollution_hours")}</div>
              <div class="kpi-value">Not enough data yet</div>
              <div class="kpi-sub">${tierTag("Derived")} ${ppInts.toLocaleString()} monitors went offline straight after a spill. ${escapeHtml(ledger.reason)}</div>
            </div>`;
            }
            return `<div class="kpi">
              <div class="kpi-label">Potential pollution ${explainBtn("potential_pollution_hours")}</div>
              <div class="kpi-value">${ppHrs.toLocaleString()} h</div>
              <div class="kpi-sub">${tierTag("Derived")} ${ppInts.toLocaleString()} offline-after-spill interrupts</div>
            </div>`;
          })()}
        </div>

        <div class="breakdown-wrap">
          <div class="breakdown-head">
            <span>Weather when each discharge began (${fa.live_events_analyzed.toLocaleString()} events)</span>
            <span>Unmatched share ${explainBtn("weather_unknown")}</span>
          </div>
          <div class="stacked-bar" role="img" aria-label="Weather when each discharge began: ${weatherParts.map((w) => `${w.n.toLocaleString()} ${w.label.toLowerCase()}`).join(", ")}">
            ${weatherParts.map((w) => `<span style="width:${segPct(w.n)};background:${w.color}" title="${w.label}: ${w.n.toLocaleString()}"></span>`).join("")}
          </div>
          <div class="stacked-legend">
            ${weatherParts.map((w) => `<span><i class="legend-swatch" style="background:${w.color}"></i>${w.label} (${w.n.toLocaleString()}${w.key === "unknown" ? ` &middot; ${unknownPct}%` : ""})</span>`).join("")}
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
          <span class="scope-badge">Pilot Scope: ${escapeHtml(titleCo)} &middot; ${anomaly.assets_modeled.toLocaleString()} assets &middot; ${anomaly.days}-day temporal split${anomaly.trained_at_utc ? ` &middot; trained ${formatUkDateTime(anomaly.trained_at_utc)}` : ""}</span>
        </div>
        <div class="kpi-strip">
          <div class="kpi">
            <div class="kpi-label">Held-out ROC-AUC ${explainBtn("ml_roc_auc")}</div>
            <div class="kpi-value">${roc !== undefined ? roc.toFixed(2) : "&mdash;"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Brier score ${explainBtn("ml_brier")}</div>
            <div class="kpi-value">${brier !== undefined ? brier.toFixed(2) : "&mdash;"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Assets Modeled</div>
            <div class="kpi-value">${anomaly.assets_modeled.toLocaleString()}</div>
            <div class="kpi-sub">${anomaly.panel_rows.toLocaleString()} hourly rows</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">False-Positive Hrs ${explainBtn("ml_false_positive")}</div>
            <div class="kpi-value">${anomaly.suspected_false_positive_hours.toLocaleString()}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">False-Negative Hrs ${explainBtn("ml_false_negative")}</div>
            <div class="kpi-value">${anomaly.suspected_false_negative_hours.toLocaleString()}</div>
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

  let hwHtml = "";
  if (hw) {
    const vintagePct = hw.total_live_assets
      ? ((hw.matched_vintage_assets / hw.total_live_assets) * 100).toFixed(1)
      : "0.0";
    const faultedPct = hw.total_live_assets
      ? ((hw.faulted_latest_assets / hw.total_live_assets) * 100).toFixed(1)
      : "0.0";
    const sensorPct = hw.total_live_assets
      ? ((hw.disclosed_sensor_assets / hw.total_live_assets) * 100).toFixed(1)
      : "0.0";

    const faultTotal = Math.max(1, hw.faulted_latest_assets);
    const faultBarSegs = hw.fault_reasons_latest
      .map((r) => {
        const col = FAULT_REASON_COLORS[r.reason] ?? "var(--cat-slate-light)";
        const lbl = FAULT_REASON_LABELS[r.reason] ?? r.reason;
        const w = (r.assets / faultTotal) * 100;
        return `<span style="width:${w.toFixed(2)}%;background:${col}" title="${escapeHtml(lbl)}: ${r.assets.toLocaleString()} (${r.pct_of_faulted}%)"></span>`;
      })
      .join("");

    const faultRowsHtml = hw.fault_reasons_latest.length
      ? hw.fault_reasons_latest
          .map((r) => {
            const col = FAULT_REASON_COLORS[r.reason] ?? "var(--cat-slate-light)";
            const lbl = FAULT_REASON_LABELS[r.reason] ?? r.reason;
            return `
              <button type="button" class="receptor-row fault-filter-row" data-fault="${escapeHtml(r.reason)}">
                <span class="receptor-row-left">
                  <i class="legend-swatch" style="background:${col}"></i>
                  <span>${escapeHtml(lbl)}</span>
                </span>
                <span class="receptor-row-right">${r.assets.toLocaleString()} (${r.pct_of_faulted}%)</span>
              </button>`;
          })
          .join("")
      : `<p class="muted-inline" style="margin:0">No &lt;90% fault reasons matched yet.</p>`;

    const vintageRowsHtml = hw.vintage_cohorts.length
      ? hw.vintage_cohorts
          .map((c) => {
            const col = VINTAGE_COHORT_COLORS[c.cohort] ?? "var(--cat-slate-dark)";
            const lbl = VINTAGE_COHORT_LABELS[c.cohort] ?? c.cohort;
            return `
              <button type="button" class="receptor-row vintage-filter-row" data-cohort="${escapeHtml(c.cohort)}">
                <span class="receptor-row-left">
                  <i class="legend-swatch" style="background:${col}"></i>
                  <span>${escapeHtml(lbl)}</span>
                </span>
                <span class="receptor-row-right">${c.assets.toLocaleString()} (${c.pct}%) &middot; ${c.mean_edm_pct ?? "&mdash;"}% uptime &middot; ${c.hardware_fault_pct}% fault</span>
              </button>`;
          })
          .join("")
      : `<p class="muted-inline" style="margin:0">No EDM commission vintage matched yet.</p>`;

    const eirPanelHtml =
      hw.disclosed_sensor_assets > 0
        ? `
          <div class="receptor-list">
            ${hw.sensor_types
              .map(
                (s) => `
              <div class="receptor-row" style="cursor:default">
                <span class="receptor-row-left">
                  <i class="legend-swatch" style="background:${SENSOR_TYPE_COLORS[s.sensor_type] ?? "var(--cat-slate-light)"}"></i>
                  <span>${escapeHtml(SENSOR_TYPE_LABELS[s.sensor_type] ?? s.sensor_type)}</span>
                </span>
                <span class="receptor-row-right">${s.assets.toLocaleString()} (${s.pct}%)</span>
              </div>`
              )
              .join("")}
          </div>
          <div style="margin-top:0.6rem">
            <button type="button" class="btn-ghost btn-sm" id="view-sensor-map-btn">Show Sensor Hardware on Map &rarr;</button>
          </div>`
        : `<p class="muted-inline" style="margin:0">
            No UK water company publishes physical CSO sensor types (ultrasonic, radar, float/ballcock, optical) in open feeds.
            Use the EIR request kit in <code>reports/eir_sensor_hardware_request.md</code> and import responses via
            <code>uv run csodata import-sensors &lt;csv&gt;</code> to map hardware across the UK.
          </p>`;

    hwHtml = `
      <div class="table-card">
        <div class="card-head">
          <h2>EDM Hardware, Commission Vintage &amp; &lt;90% Fault Diagnostics</h2>
          <span class="scope-badge">England (EA) &amp; Wales (NRW) proxies + EIR sensor slot</span>
        </div>
        <div class="kpi-strip">
          <div class="kpi">
            <div class="kpi-label">Commission Vintage Matched ${explainBtn("edm_vintage")}</div>
            <div class="kpi-value">${hw.matched_vintage_assets.toLocaleString()} (${vintagePct}%)</div>
            <div class="kpi-sub">of ${hw.total_live_assets.toLocaleString()} live assets</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Latest &lt;90% Faulted Sites ${explainBtn("edm_fault_reason")}</div>
            <div class="kpi-value">${hw.faulted_latest_assets.toLocaleString()} (${faultedPct}%)</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">Non-telemetry loggers, all years ${explainBtn("edm_fault_reason")}</div>
            <div class="kpi-value">${hw.non_telemetry_logger_all_years.toLocaleString()}</div>
            <div class="kpi-sub">annual-return records since 2021; a monitor can appear in several years</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">EIR Sensor Hardware Disclosed ${explainBtn("sensor_hardware_eir")}</div>
            <div class="kpi-value">${hw.disclosed_sensor_assets.toLocaleString()} (${sensorPct}%)</div>
            <div class="kpi-sub">${hw.disclosed_sensor_assets === 0 ? "awaiting EIR CSV import" : "matched to live map"}</div>
          </div>
        </div>

        <div class="card-grid" style="margin:0 0 1rem 0">
          <div class="info-card" style="margin-bottom:0">
            <h3 style="margin-top:0">Latest &lt;90% Operational Fault Reasons ${explainBtn("edm_fault_reason")}</h3>
            <p class="card-hint" style="margin-top:-0.25rem;margin-bottom:0.5rem">Click any reason to map faulted monitors</p>
            ${hw.fault_reasons_latest.length ? `<div class="stacked-bar" role="img" aria-label="Latest EDM <90% fault reasons">${faultBarSegs}</div>` : ""}
            <div class="receptor-list">${faultRowsHtml}</div>
          </div>
          <div class="info-card" style="margin-bottom:0">
            <h3 style="margin-top:0">Monitor Commission Vintage Cohorts ${explainBtn("edm_vintage")}</h3>
            <p class="card-hint" style="margin-top:-0.25rem;margin-bottom:0.5rem">Click a cohort to view installation wave on map</p>
            <div class="receptor-list">${vintageRowsHtml}</div>
          </div>
        </div>

        <div class="card-grid" style="margin:0">
          <div class="info-card" style="margin-bottom:0">
            <h3 style="margin-top:0">Disclosed Sensor Hardware (EIR) ${explainBtn("sensor_hardware_eir")}</h3>
            ${eirPanelHtml}
          </div>
          <div class="info-card" style="margin-bottom:0">
            <h3 style="margin-top:0">Chronic Multi-Year Hardware Fault Outfalls (&ge;2 yrs)</h3>
            <div id="hw-chronic-table"></div>
          </div>
        </div>
      </div>
    `;
  }

  const activityHtml = loadedMonitorActivity
    ? `<div class="chart-card">
        <div class="card-head">
          <div>
            <h2 style="margin:0">Daily active discharging versus offline monitors ${explainBtn("daily_monitor_activity")}</h2>
            <p class="footnote" style="margin:0.25rem 0 0">Distinct UK monitors observed discharging or offline per UTC day across the polling ledger.</p>
          </div>
        </div>
        <div id="forensics-activity-chart">${renderDailyActivityChartSvg(loadedMonitorActivity.uk_daily ?? [])}</div>
      </div>`
    : "";

  const notableHtml = loadedNotableEvents?.events?.length
    ? `<div class="table-card" id="forensics-notable-card">
        <div class="card-head">
          <div>
            <h2 style="margin:0">Notable data-quality events ${explainBtn("notable_forensic_events")}</h2>
            <p class="footnote" style="margin:0.25rem 0 0">Select an incident to inspect the outfall on the live map and jump the 72 h timeline.</p>
          </div>
        </div>
        <div class="notable-chips" id="forensics-notable-chips" role="group" aria-label="Filter notable events">
          <button type="button" class="chip active" aria-pressed="true" data-ncat="all">All</button>
          <button type="button" class="chip" aria-pressed="false" data-ncat="dry_day_spill">Dry-day</button>
          <button type="button" class="chip" aria-pressed="false" data-ncat="offline_while_discharging">Offline interrupt</button>
          <button type="button" class="chip" aria-pressed="false" data-ncat="prolonged_coastal">Multi-tidal</button>
          <button type="button" class="chip" aria-pressed="false" data-ncat="peak_wet_window">Peak wet</button>
        </div>
        <div id="forensics-notable-list" class="notable-list"></div>
      </div>`
    : "";

  const findingsHtml = fa
    ? findingsBlockHtml({
        scope: `All 11 UK water companies; ${fa.live_events_analyzed.toLocaleString()} discharge events reconstructed from 15-minute polls, matched to annual returns and rainfall.`,
        partial: "Sensor-health model: Thames Water only",
        findings: dataQualityFindings(fa, ledgerCoverage(loadedSummaryStats)),
      })
    : "";
  root.innerHTML =
    findingsHtml + `<div id="revisions-slot"></div><div id="data-checks-slot"></div>` + faHtml + activityHtml + notableHtml + hwHtml + mlHtml;
  const actEl = document.getElementById("forensics-activity-chart");
  if (actEl) wireChartInteractivity(actEl);

  if (loadedNotableEvents?.events?.length) {
    let activeCat = "all";
    const renderNotable = () => {
      const listEl = document.getElementById("forensics-notable-list");
      if (!listEl) return;
      const items = (loadedNotableEvents?.events ?? []).filter(
        (e) => activeCat === "all" || e.category === activeCat
      );
      listEl.innerHTML = items.length
        ? items
            .map(
              (ev) => `
              <button type="button" class="notable-item" data-ev-id="${escapeHtml(ev.id)}">
                <span class="notable-item-head">
                  <span>${escapeHtml(ev.title)}</span>
                  <span class="muted-inline">${escapeHtml(COMPANY_LABELS[ev.company] ?? ev.company)}</span>
                </span>
                <span class="notable-item-meta">${escapeHtml(ev.summary)}${ev.timestamp_utc ? ` &middot; ${escapeHtml(formatUkDateTime(ev.timestamp_utc))}` : ""}</span>
              </button>`
            )
            .join("")
        : `<p class="muted-inline">No notable events in this category.</p>`;
      listEl.querySelectorAll<HTMLButtonElement>(".notable-item").forEach((btn) => {
        btn.addEventListener("click", () => {
          const ev = (loadedNotableEvents?.events ?? []).find((x) => x.id === btn.dataset.evId);
          if (ev) jumpToNotableEventFn?.(ev);
        });
      });
    };
    renderNotable();
    document.querySelectorAll<HTMLButtonElement>("#forensics-notable-chips .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        activeCat = chip.dataset.ncat ?? "all";
        document.querySelectorAll<HTMLButtonElement>("#forensics-notable-chips .chip").forEach((c) => {
          const on = c.dataset.ncat === activeCat;
          c.classList.toggle("active", on);
          c.setAttribute("aria-pressed", String(on));
        });
        renderNotable();
      });
    });
  }

  if (hw) {
    root.querySelectorAll<HTMLButtonElement>(".fault-filter-row").forEach((btn) => {
      btn.addEventListener("click", () => {
        const reason = btn.dataset.fault;
        if (reason) onApplyMonitorView({ colorMode: "fault_reason", faultReason: reason });
      });
    });
    root.querySelectorAll<HTMLButtonElement>(".vintage-filter-row").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cohort = btn.dataset.cohort;
        if (cohort) onApplyMonitorView({ colorMode: "vintage", vintageCohort: cohort });
      });
    });
    document.getElementById("view-sensor-map-btn")?.addEventListener("click", () => {
      onApplyMonitorView({ colorMode: "sensor_type" });
    });

    const chronicEl = document.getElementById("hw-chronic-table");
    if (chronicEl) {
      renderSortableTable(chronicEl, {
        rows: hw.chronic_fault_outfalls,
        initialSort: { key: "fault_years", dir: "desc" },
        emptyMessage: "No multi-year hardware faults recorded.",
        columns: [
          {
            key: "site_name",
            label: "Outfall",
            sortValue: (r) => r.site_name,
            render: (r) =>
              `${escapeHtml(r.site_name)} <span class="muted-inline">(${escapeHtml(COMPANY_LABELS[r.company] ?? r.company)})</span>`,
          },
          {
            key: "fault_years",
            label: "Fault Yrs",
            align: "right",
            sortValue: (r) => r.fault_years,
            render: (r) => `${r.fault_years} yr${r.fault_years > 1 ? "s" : ""}`,
          },
          {
            key: "latest_edm_pct",
            label: "Latest %",
            align: "right",
            sortValue: (r) => r.latest_edm_pct ?? -1,
            render: (r) => (r.latest_edm_pct !== null ? `${r.latest_edm_pct.toFixed(1)}%` : "&mdash;"),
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
    }
  }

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
  } else if (hw) {
    root.querySelectorAll<HTMLButtonElement>(".inspect-outfall-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const uid = btn.dataset.uid;
        if (uid) onInspectOutfall(uid);
      });
    });
  }
}

function renderReaudit(
  data: LegacyReaudit,
  initial: ReauditUrlState,
  onChange: (next: ReauditUrlState) => void
): void {
  const root = document.getElementById("reaudit-content")!;
  let currentMode: ReauditMode = initial.mode;

  root.innerHTML = `
    <div class="card-head" style="margin-bottom:0.75rem">
      <h2 style="margin:0">2020&ndash;2023 Southern Water Beachbuoy re-audit</h2>
      <span class="scope-badge">${data.unique_events.toLocaleString()} deduplicated events &middot; ${data.receptor_rows.toLocaleString()} receptor rows</span>
    </div>
    ${findingsBlockHtml({
      scope: "Southern Water's Beachbuoy discharge record, 2020 to 2023, as studied in Ford et al. (2025).",
      partial: "Southern Water only",
      findings: reauditFindings(data),
    })}

    <div class="kpi-strip">
      <div class="kpi">
        <div class="kpi-label">Original CSO-all-meta.json</div>
        <div class="kpi-value">${data.original_cso_all_meta_minutes.toLocaleString()} min</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">After de-duplication, excluding events marked not genuine</div>
        <div class="kpi-value">${Math.round(data.corrected_genuine_outfall_minutes).toLocaleString()} min</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Repeated minutes in historicSpillsList ${explainBtn("cso_meta_inflation")}</div>
        <div class="kpi-value">+${data.historic_spills_inflation_pct}%</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Outfalls where every event was a telemetry artefact ${explainBtn("false_alarm_outfalls")}</div>
        <div class="kpi-value">${data.hundred_pct_false_alarm_outfalls_count}</div>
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
        <h2>Outfalls where every recorded event was a telemetry artefact (${data.hundred_pct_false_alarm_outfalls.length}) ${explainBtn("false_alarm_outfalls")}</h2>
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
        color: "var(--accent)",
        title: "Genuine Spills (<24h) — Active Minutes by UK Local Hour (Europe/London)",
        yUnit: "Minutes",
      });
    } else {
      container.innerHTML = renderDiurnalChartSvg({
        bins: data.diurnal["Not Genuine"]["all_durations"],
        metric: "onset_count",
        color: "var(--muted)",
        title: "Not Genuine (False Alarms) — Onset Count by UK Local Hour",
        yUnit: "Onsets",
      });
    }
    wireChartInteractivity(container);
  };

  const syncReauditPills = () => {
    document.querySelectorAll<HTMLButtonElement>("#diurnal-mode .seg-btn").forEach((b) => {
      const active = b.dataset.mode === currentMode;
      b.classList.toggle("active", active);
      b.setAttribute("aria-checked", String(active));
    });
  };

  syncReauditPills();
  drawChart();
  document.querySelectorAll<HTMLButtonElement>("#diurnal-mode .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      currentMode = btn.dataset.mode as ReauditMode;
      syncReauditPills();
      drawChart();
      onChange({ mode: currentMode });
    });
  });

  applyReauditRouteFn = (next) => {
    currentMode = next.mode;
    syncReauditPills();
    drawChart();
  };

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
        label: "Ongoing when archived",
        align: "right",
        explainKey: "ongoing_truncated",
        sortValue: (s) => s.ongoing_truncated,
        render: (s) => s.ongoing_truncated.toLocaleString(),
      },
      {
        key: "year_end_truncated",
        label: "Cut at the year end",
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
        label: "Telemetry artefact events",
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

function renderCoastalStudy(
  data: CoastalStudy,
  initial: CoastalUrlState,
  onChange: (next: CoastalUrlState) => void
): void {
  const root = document.getElementById("coastal-content")!;
  let mode: CoastalMode = initial.mode;

  const bwq = data.solent_bwq_linkage;
  const ge2Sub =
    data.non_impacting_ge_2_cycle_hours !== null && data.non_impacting_ge_2_cycle_hours !== undefined
      ? `${Math.round(data.non_impacting_ge_2_cycle_hours).toLocaleString()} hrs total`
      : "Each &ge;24.8 hrs duration";

  const bwqHintHtml =
    bwq.total_samples_2021_2023 > 0
      ? `${tierTag("Derived")} Median count, cfu/100 ml. ${bwq.total_samples_2021_2023.toLocaleString()} Environment Agency samples at ${bwq.waters} bathing waters from Felpham to Sandown, May to September, 2021&ndash;2023. Rain washes in bacteria from other sources too, so this does not show that discharges caused the difference. A low count does not show that the water was safe.`
      : `<strong>No bathing water samples in this build.</strong> The comparison of Environment Agency samples from 2021&ndash;2023 is missing because their file could not be used. This says nothing about water quality.`;

  root.innerHTML = `
    <div class="card-head" style="margin-bottom:0.75rem">
      <h2 style="margin:0">Solent coastal case study: rainfall and tides, 2020&ndash;2023</h2>
      <span class="scope-badge">Southern Water Coastal Sectors &middot; 2020&ndash;2023 &middot; ${data.total_events_analyzed.toLocaleString()} events</span>
    </div>
    ${findingsBlockHtml({
      scope: "Southern Water's coastal sectors around the Solent, 2020 to 2023, with ERA5 rainfall and M2 tides. UK-wide coastal tidal persistence is in the data-quality view.",
      partial: "Solent case study",
      findings: coastalFindings(data),
    })}

    <div class="kpi-strip">
      <div class="kpi">
        <div class="kpi-label">Dry-Day Genuine Spills ${explainBtn("flag_dry_day")}</div>
        <div class="kpi-value">${data.genuine_dry_day_count.toLocaleString()} (${data.genuine_dry_day_pct}%)</div>
        <div class="kpi-sub">of ${data.genuine_events.toLocaleString()} genuine spills</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Classed &ldquo;non-impacting&rdquo; by company (&ge;1 tidal cycle) ${explainBtn("non_impacting_claim")}</div>
        <div class="kpi-value">${data.non_impacting_ge_1_tidal_cycle.toLocaleString()} / ${data.non_impacting_total.toLocaleString()} (${data.non_impacting_ge_1_tidal_cycle_pct}%)</div>
        <div class="kpi-sub">${Math.round(data.non_impacting_ge_1_cycle_hours).toLocaleString()} hrs total (&ge;12.42h ea)</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Classed &ldquo;non-impacting&rdquo; by company (&ge;2 tidal cycles) ${explainBtn("m2_tidal_cycle")}</div>
        <div class="kpi-value">${data.non_impacting_ge_2_tidal_cycles.toLocaleString()} events</div>
        <div class="kpi-sub">${ge2Sub}</div>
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

    <div class="table-card" id="coastal-samples">
      <h2>Bacteria in bathing water samples after a discharge ${explainBtn("solent_bwq")}</h2>
      <p class="card-hint">${bwqHintHtml}</p>
      <div id="coastal-samples-table"></div>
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
        colorA: WEATHER_COLORS.dry_day,
        binsB: data.diurnal_storm_u24,
        labelB: "Storm (<24h)",
        colorB: WEATHER_COLORS.storm,
        title: `Dry-Day vs. Storm Onsets (% of daily total) — Both peak at ${data.dry_day_genuine_u24_peak_hour_uk.slice(0, 2)}:00 UK`,
      });
    } else if (mode === "dry") {
      box.innerHTML = renderDiurnalChartSvg({
        bins: data.diurnal_dry_day_u24,
        metric: "onset_count",
        color: WEATHER_COLORS.dry_day,
        title: `Dry-Day Genuine Spills (<24h) — Onset Peak at ${data.dry_day_genuine_u24_peak_hour_uk.slice(0, 2)}:00 UK`,
        yUnit: "Onsets",
      });
    } else {
      box.innerHTML = renderDiurnalChartSvg({
        bins: data.diurnal_storm_u24,
        metric: "onset_count",
        color: WEATHER_COLORS.storm,
        title: `Storm Genuine Spills (<24h) — Onset Peak at ${data.storm_genuine_u24_peak_hour_uk.slice(0, 2)}:00 UK`,
        yUnit: "Onsets",
      });
    }
    wireChartInteractivity(box);
  };

  const syncCoastalPills = () => {
    document.querySelectorAll<HTMLButtonElement>("#coastal-mode .seg-btn").forEach((b) => {
      const active = b.dataset.cmode === mode;
      b.classList.toggle("active", active);
      b.setAttribute("aria-checked", String(active));
    });
  };

  syncCoastalPills();
  draw();
  document.querySelectorAll<HTMLButtonElement>("#coastal-mode .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      mode = btn.dataset.cmode as CoastalMode;
      syncCoastalPills();
      draw();
      onChange({ mode });
    });
  });

  applyCoastalRouteFn = (next) => {
    mode = next.mode;
    syncCoastalPills();
    draw();
  };

  if (bwq.total_samples_2021_2023 > 0) {
    const count = (value: number | null, isLimit: boolean) =>
      value === null ? "&mdash;" : `${isLimit ? "&lt;" : ""}${value.toLocaleString()}`;
    renderSortableTable(document.getElementById("coastal-samples-table")!, {
      rows: [
        {
          when: "During a recorded discharge, or up to 48 h after",
          n: bwq.post_spill_48h_samples,
          ecoli: count(bwq.post_spill_median_ecoli, bwq.post_spill_median_ecoli_is_limit),
          enterococci: count(bwq.post_spill_median_enterococci, bwq.post_spill_median_enterococci_is_limit),
        },
        {
          when: "No recorded discharge in the 48 h before",
          n: bwq.baseline_samples,
          ecoli: count(bwq.baseline_median_ecoli, bwq.baseline_median_ecoli_is_limit),
          enterococci: count(bwq.baseline_median_enterococci, bwq.baseline_median_enterococci_is_limit),
        },
      ],
      columns: [
        {
          key: "when",
          label: "Sample taken",
          render: (r) => `${r.when} <span class="muted-inline">(${r.n.toLocaleString()} samples)</span>`,
        },
        { key: "ecoli", label: "E. coli", align: "right", render: (r) => r.ecoli },
        { key: "enterococci", label: "Enterococci", align: "right", render: (r) => r.enterococci },
      ],
    });
  }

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
        render: (s) => `${s.dry_day_events.toLocaleString()}`,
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
          `${s.ge_1_tidal_cycle.toLocaleString()} <span class="muted-inline">(${((s.ge_1_tidal_cycle / Math.max(1, s.genuine_events)) * 100).toFixed(1)}%)</span>`,
      },
    ],
  });
}

function renderEATrends(
  data: EATrends,
  initial: TrendsUrlState,
  onChange: (next: TrendsUrlState) => void
): void {
  const root = document.getElementById("trends-content")!;
  const companies = Array.from(
    new Set((data.by_company_year ?? []).map((r) => r.company))
  ).sort((a, b) => a.localeCompare(b));

  let selectedCompany =
    initial.company !== "all" && companies.includes(initial.company) ? initial.company : "all";
  let selectedNorm: TrendsNorm = initial.norm;
  let selectedMetric: TrendsMetric = initial.metric;

  root.innerHTML = `
    ${findingsBlockHtml({
      scope: "Annual returns from the Environment Agency, Natural Resources Wales and SEPA, 2021 to 2025, for all UK water companies.",
      findings: trendsFindings(data),
    })}
    <div class="chart-card">
      <div class="card-head">
        <div>
          <h2 style="margin:0" id="trend-chart-heading">UK Annual Audited Storm Overflow Hours (2021&ndash;2025)</h2>
          <p class="footnote" style="margin:0.25rem 0 0">
            England EA (2021&ndash;2025), Scotland SEPA (2021&ndash;2025), Wales NRW (2023&ndash;2025).
            ${explainBtn("coverage_shift_2023")}
          </p>
          <p class="footnote" style="margin:0.25rem 0 0" id="trend-count-note"></p>
        </div>
        <div class="trends-controls">
          <select id="trend-company-select" aria-label="Select water company for 5-year trend">
            <option value="all">All UK (England + Wales + Scotland)</option>
            ${companies.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join("")}
          </select>
          <div class="segmented" id="trend-norm-pills" role="radiogroup" aria-label="Normalization mode">
            <button type="button" class="seg-btn active" role="radio" aria-checked="true" data-tnorm="per_monitor">Per monitor</button>
            <button type="button" class="seg-btn" role="radio" aria-checked="false" data-tnorm="totals">Totals</button>
          </div>
          <div class="segmented" id="trend-metric-pills" role="radiogroup" aria-label="Metric">
            <button type="button" class="seg-btn active" role="radio" aria-checked="true" data-tmetric="hours">Spill Hours</button>
            <button type="button" class="seg-btn" role="radio" aria-checked="false" data-tmetric="spills">Spill counts</button>
          </div>
        </div>
      </div>
      <div id="trend-chart-box"></div>
    </div>

    <div class="chart-card" id="trend-rainfall-card">
      <div class="card-head">
        <div>
          <h2 style="margin:0">UK Annual Rainfall Context (Met Office HadUK-Grid)</h2>
          <p class="footnote" style="margin:0.25rem 0 0">
            Annual UK rainfall as % of 1991&ndash;2020 average, 2020&ndash;present. Drier years (e.g. 2025) reduce runoff without indicating infrastructure fixes.
            ${explainBtn("uk_annual_rainfall")}
          </p>
        </div>
      </div>
      <div id="trend-rainfall-box"></div>
    </div>

    <div class="chart-card" id="trend-ecdf-card">
      <div class="card-head">
        <div>
          <h2 style="margin:0">Cross-company spill duration concentration (ECDF) ${explainBtn("duration_ecdf")}</h2>
          <p class="footnote" style="margin:0.25rem 0 0">
            Share of monitors at or below a given annual spill duration (latest available annual return per company).
          </p>
        </div>
      </div>
      <div id="trend-ecdf-box"></div>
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
    // Scottish Water reports events, not 12/24 h counts. Its own view shows them under their own
    // name. The UK view leaves them out of the counts and says so.
    const showsEvents = rows.length > 0 && rows.every((r) => r.spill_assets === 0 && r.event_assets > 0);
    const countOf = (r: ReportedCountTotals) => (showsEvents ? r.total_events : r.total_spills);
    const countAssets = (r: ReportedCountTotals) => (showsEvents ? r.event_assets : r.spill_assets);
    const countLabel = showsEvents ? "Reported events" : "12/24 h spills";
    const countPerMonLabel = showsEvents ? "Events / monitor" : "12/24 h spills / monitor";
    const countKey = showsEvents ? "scottish_events" : "spills_12_24h";
    const countScope = selectedCompany === "all" ? "England and Wales" : selectedCompany;
    const chartScope = isHours ? scopeLabel : countScope;
    const yUnit = isHours
      ? isPerMon
        ? "Hrs / Monitor"
        : "Total Hours"
      : isPerMon
        ? countPerMonLabel
        : countLabel;
    const metricLabel = isHours
      ? isPerMon
        ? "Hours per Monitor"
        : "Audited Spill Hours"
      : isPerMon
        ? `${countLabel} per monitor`
        : countLabel;
    document.getElementById("trend-count-note")!.innerHTML = showsEvents
      ? `Scottish Water reports the number of events, not 12/24 h counts, and days with data, not the share of the year a monitor worked. Do not compare either with England or Wales. ${explainBtn("scottish_events")}`
      : selectedCompany === "all"
        ? `Hours cover all three nations. Spill counts and time working cover England and Wales, because Scottish Water reports events and days with data instead. ${explainBtn("scottish_events")}`
        : "";

    // Mark the first year that monitors grew by more than 10%. Wales joining in 2023 added 15% to
    // the UK count, and the chart has to show it.
    let breakBeforeIndex: number | undefined;
    let breakLabel: string | undefined;
    for (let i = 1; i < rows.length; i++) {
      const now = isHours ? rows[i].assets : countAssets(rows[i]);
      const before = isHours ? rows[i - 1].assets : countAssets(rows[i - 1]);
      if (now > before * 1.1) {
        breakBeforeIndex = i;
        breakLabel = `${rows[i].year} coverage expansion (+${Math.round(
          ((now - before) / Math.max(1, before)) * 100
        )}% assets)`;
        break;
      }
    }

    const chartData = rows.map((r) => {
      const raw = isHours ? r.total_hours : countOf(r) ?? 0;
      const monitors = isHours ? r.assets : countAssets(r);
      const val = isPerMon ? Number((raw / Math.max(1, monitors)).toFixed(1)) : raw;
      const perMon = (raw / Math.max(1, monitors)).toFixed(1);
      const unitStr = isHours ? "hrs" : showsEvents ? "events" : "spills";
      return {
        label: String(r.year),
        value: val,
        readout: `${r.year} · ${Math.round(raw).toLocaleString()} ${unitStr} across ${monitors.toLocaleString()} monitors (${perMon} ${unitStr}/monitor)`,
      };
    });

    document.getElementById("trend-chart-heading")!.textContent = `${chartScope} — ${metricLabel}`;
    const chartBox = document.getElementById("trend-chart-box")!;
    mountBarChart(chartBox, {
      data: chartData,
      color: "var(--accent)",
      label: `${chartScope} (${metricLabel}, ${rows[0]?.year ?? 2021}–${rows[rows.length - 1]?.year ?? 2025})`,
      yUnit,
      breakBeforeIndex,
      breakLabel,
    });

    const ecdfBox = document.getElementById("trend-ecdf-box");
    if (ecdfBox) {
      ecdfBox.innerHTML = renderEcdfChartSvg(data.duration_ecdf_latest ?? [], selectedCompany);
      wireChartInteractivity(ecdfBox);
    }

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
          label: selectedCompany === "all" ? "Spills, England and Wales" : countLabel,
          align: "right",
          explainKey: countKey,
          sortValue: (r) => countOf(r) ?? -1,
          render: (r) => countOf(r)?.toLocaleString() ?? "&mdash;",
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
          label: countPerMonLabel,
          align: "right",
          sortValue: (r) => (countOf(r) ?? -1) / Math.max(1, countAssets(r)),
          render: (r) => {
            const count = countOf(r);
            return count === null ? "&mdash;" : (count / Math.max(1, countAssets(r))).toFixed(1);
          },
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
          label: showsEvents
            ? "Average days with data"
            : selectedCompany === "all"
              ? "Working (%), England and Wales"
              : "Time monitors were working (%)",
          align: "right",
          explainKey: showsEvents ? "scottish_events" : "edm_uptime",
          sortValue: (r) => (showsEvents ? r.mean_data_days : r.mean_edm_pct) ?? -1,
          render: (r) =>
            showsEvents
              ? r.mean_data_days?.toLocaleString() ?? "&mdash;"
              : r.mean_edm_pct !== null && r.mean_edm_pct !== undefined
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
          label: countLabel,
          align: "right",
          explainKey: countKey,
          sortValue: (c) => countOf(c) ?? -1,
          render: (c) => escapeHtml(showsEvents ? c.total_events?.toLocaleString() ?? "—" : countCell(c.total_spills, c.total_events)),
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
          label: showsEvents ? "Reported events" : "Spills",
          align: "right",
          explainKey: countKey,
          sortValue: (o) => (showsEvents ? o.events : o.spills) ?? -1,
          render: (o) => escapeHtml(showsEvents ? o.events?.toLocaleString() ?? "—" : countCell(o.spills, o.events)),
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

  const syncTrendsControls = () => {
    const sel = document.getElementById("trend-company-select") as HTMLSelectElement | null;
    if (sel) sel.value = selectedCompany;
    document.querySelectorAll<HTMLButtonElement>("#trend-norm-pills .seg-btn").forEach((p) => {
      const active = p.dataset.tnorm === selectedNorm;
      p.classList.toggle("active", active);
      p.setAttribute("aria-checked", String(active));
    });
    document.querySelectorAll<HTMLButtonElement>("#trend-metric-pills .seg-btn").forEach((p) => {
      const active = p.dataset.tmetric === selectedMetric;
      p.classList.toggle("active", active);
      p.setAttribute("aria-checked", String(active));
    });
  };

  syncTrendsControls();
  redraw();
  const rainBox = document.getElementById("trend-rainfall-box");
  if (rainBox) {
    rainBox.innerHTML = renderRainfallContextChartSvg(data.uk_rainfall_by_year ?? []);
    wireChartInteractivity(rainBox);
  }

  const emitTrendsChange = () => {
    onChange({
      company: selectedCompany,
      norm: selectedNorm,
      metric: selectedMetric,
    });
  };

  document.getElementById("trend-company-select")?.addEventListener("change", (e) => {
    selectedCompany = (e.target as HTMLSelectElement).value;
    redraw();
    emitTrendsChange();
  });
  document.querySelectorAll<HTMLButtonElement>("#trend-norm-pills .seg-btn").forEach((pill) => {
    pill.addEventListener("click", () => {
      selectedNorm = pill.dataset.tnorm as TrendsNorm;
      syncTrendsControls();
      redraw();
      emitTrendsChange();
    });
  });
  document.querySelectorAll<HTMLButtonElement>("#trend-metric-pills .seg-btn").forEach((pill) => {
    pill.addEventListener("click", () => {
      selectedMetric = pill.dataset.tmetric as TrendsMetric;
      syncTrendsControls();
      redraw();
      emitTrendsChange();
    });
  });

  applyTrendsRouteFn = (next) => {
    selectedCompany =
      next.company !== "all" && companies.includes(next.company) ? next.company : "all";
    selectedNorm = next.norm;
    selectedMetric = next.metric;
    syncTrendsControls();
    redraw();
  };
}

async function boot(): Promise<void> {
  initTheme();
  initPopovers(jumpToMethod);

  const initHeaderMenus = () => {
    const bindMenu = (btnId: string, menuId: string) => {
      const btn = document.getElementById(btnId) as HTMLButtonElement | null;
      const menu = document.getElementById(menuId) as HTMLElement | null;
      if (!btn || !menu) return;
      btn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const isOpen = !menu.classList.contains("hidden");
        closeHeaderMenus();
        if (!isOpen) {
          menu.classList.remove("hidden");
          btn.setAttribute("aria-expanded", "true");
        }
      });
    };
    bindMenu("research-menu-btn", "research-menu");
    bindMenu("utility-menu-btn", "utility-menu");

    document.addEventListener("click", (ev) => {
      const t = ev.target as Node | null;
      if (!t) return;
      if (
        !document.getElementById("research-dropdown")?.contains(t) &&
        !document.getElementById("utility-dropdown")?.contains(t)
      ) {
        closeHeaderMenus();
      }
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        const researchOpen = !document.getElementById("research-menu")?.classList.contains("hidden");
        const utilityOpen = !document.getElementById("utility-menu")?.classList.contains("hidden");
        if (researchOpen) closeHeaderMenus(document.getElementById("research-menu-btn"));
        else if (utilityOpen) closeHeaderMenus(document.getElementById("utility-menu-btn"));
      }
    });
  };
  initHeaderMenus();

  // Desktop: filters sit above the map, the key floats on it and the lists open beside it.
  // Phone and tablet: the same three elements become bottom sheets, one at a time.
  const initLivePanels = () => {
    const liveShell = document.getElementById("live-shell");
    const listsBtn = document.getElementById("toggle-live-panel") as HTMLButtonElement | null;

    const applyListsOpen = (open: boolean, persist = true) => {
      liveShell?.classList.toggle("is-panel-collapsed", !open);
      listsBtn?.setAttribute("aria-expanded", String(open));
      if (persist) {
        try {
          localStorage.setItem("csodata-live-lists-open", open ? "1" : "0");
        } catch {
          // ignore storage restrictions
        }
      }
      requestAnimationFrame(() => mapInstance?.resize());
    };
    let listsOpen = false;
    try {
      listsOpen = localStorage.getItem("csodata-live-lists-open") === "1";
    } catch {
      // ignore storage restrictions
    }
    applyListsOpen(listsOpen, false);
    listsBtn?.addEventListener("click", () => {
      applyListsOpen(liveShell?.classList.contains("is-panel-collapsed") ?? true);
    });

    const sheetButtons = Array.from(document.querySelectorAll<HTMLButtonElement>("[data-open-sheet]"));
    let openBtn: HTMLButtonElement | null = null;
    const setSheet = (next: HTMLButtonElement | null, returnFocus = false) => {
      const prev = openBtn;
      openBtn = next;
      for (const b of sheetButtons) {
        const on = b === next;
        b.setAttribute("aria-expanded", String(on));
        document.getElementById(b.getAttribute("aria-controls") ?? "")?.classList.toggle("is-sheet-open", on);
      }
      if (next) {
        if (!document.getElementById("drawer")?.classList.contains("hidden")) closeDrawer();
        document.getElementById(next.getAttribute("aria-controls") ?? "")?.focus({ preventScroll: true });
      } else if (returnFocus) {
        prev?.focus();
      }
    };
    closeLiveSheetFn = () => {
      if (openBtn) setSheet(null);
    };
    sheetButtons.forEach((b) => b.addEventListener("click", () => setSheet(openBtn === b ? null : b, true)));
    document.querySelectorAll<HTMLButtonElement>("[data-close-sheet]").forEach((b) =>
      b.addEventListener("click", () => {
        if (openBtn) {
          setSheet(null, true);
        } else {
          applyListsOpen(false);
          listsBtn?.focus();
        }
      })
    );
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && !ev.defaultPrevented && openBtn) setSheet(null, true);
    });
    // Same width as the compact layout in style.css.
    window.matchMedia("(max-width: 1099px)").addEventListener("change", () => setSheet(null));

    const setSubtab = (subtab: "companies" | "basins") => {
      document.querySelectorAll<HTMLButtonElement>("[data-live-subtab]").forEach((b) => {
        const act = b.dataset.liveSubtab === subtab;
        b.classList.toggle("active", act);
        b.setAttribute("aria-selected", String(act));
      });
      (["companies", "basins"] as const).forEach((name) => {
        document.getElementById(`live-subpanel-${name}`)?.classList.toggle("active", name === subtab);
      });
    };
    setLiveSubtabFn = setSubtab;
    document.querySelectorAll<HTMLButtonElement>("[data-live-subtab]").forEach((btn) => {
      btn.addEventListener("click", () => setSubtab(btn.dataset.liveSubtab === "basins" ? "basins" : "companies"));
    });

    const legendEl = document.getElementById("map-legend");
    const legendToggleBtn = document.getElementById("toggle-legend");
    const applyKeyMinimized = (min: boolean) => {
      legendEl?.classList.toggle("is-minimized", min);
      legendToggleBtn?.setAttribute("aria-expanded", String(!min));
      const caret = legendToggleBtn?.querySelector(".dock-caret");
      if (caret) caret.textContent = min ? "+" : "−";
    };
    let keyMin = false;
    try {
      keyMin = localStorage.getItem("csodata-key-min") === "1";
    } catch {
      // ignore storage restrictions
    }
    applyKeyMinimized(keyMin);
    legendToggleBtn?.addEventListener("click", () => {
      if (openBtn) {
        setSheet(null, true);
        return;
      }
      keyMin = !keyMin;
      applyKeyMinimized(keyMin);
      try {
        localStorage.setItem("csodata-key-min", keyMin ? "1" : "0");
      } catch {
        // ignore storage restrictions
      }
    });
  };
  initLivePanels();

  document.getElementById("brand-home-link")?.addEventListener("click", (ev) => {
    ev.preventDefault();
    activateTab("overview", true);
  });

  document.getElementById("menu-copy-citation")?.addEventListener("click", (ev) => {
    const btn = ev.currentTarget as HTMLButtonElement;
    void copyCitation(
      {
        title: "UK Storm Overflow Observatory",
        source: "csodata v2 lakehouse (all 11 UK water companies)",
        tier: "Observed",
        buildDateIso: latestSnapshotIso,
      },
      btn
    );
    window.setTimeout(() => closeHeaderMenus(), 1200);
  });

  document.querySelectorAll<HTMLButtonElement>("[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab as TabId;
      if (target && VALID_TABS.has(target)) activateTab(target, true);
    });
  });

  document.querySelectorAll<HTMLButtonElement>("[data-menu-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.menuTab as TabId;
      if (target && VALID_TABS.has(target)) activateTab(target, true);
    });
  });

  // Intent prefetch on desktop Live map nav hover/focus
  document.getElementById("tabbtn-live")?.addEventListener("pointerenter", () => {
    void ensureLiveMapFn?.();
  }, { once: true });

  const initialRoute = parseRoute(window.location.hash);
  placesState = initialRoute.places;
  trendsState = initialRoute.trends;
  reauditState = initialRoute.reaudit;
  coastalState = initialRoute.coastal;
  methodsState = initialRoute.methods;
  profileState = initialRoute.profile;
  selectedOutfallUid = initialRoute.live.outfall ?? null;
  selectedReachLid = initialRoute.live.reach ?? null;
  currentCamera = initialRoute.live.camera;

  const copyViewBtn = document.getElementById("copy-view-link") as HTMLButtonElement | null;
  copyViewBtn?.addEventListener("click", () => {
    handleCopyLinkClick(copyViewBtn, copyViewBtn.querySelector<HTMLElement>(".share-link-label"));
  });

  window.addEventListener("hashchange", () => {
    const nextRoute = parseRoute(window.location.hash);
    bootHydrating = true;
    try {
      placesState = nextRoute.places;
      trendsState = nextRoute.trends;
      reauditState = nextRoute.reaudit;
      coastalState = nextRoute.coastal;
      methodsState = nextRoute.methods;
      profileState = nextRoute.profile;
      if (nextRoute.tab !== activeTab) {
        activateTab(nextRoute.tab, false);
      } else if (nextRoute.tab === "monitor" || nextRoute.tab === "company" || nextRoute.tab === "compare") {
        ensureTabDataFn?.(nextRoute.tab);
      }
      if (nextRoute.tab === "live") {
        if (applyLiveRouteFn) applyLiveRouteFn(nextRoute.live);
        else pendingLiveRoute = nextRoute.live;
      } else if (nextRoute.tab === "places") {
        applyPlacesRouteFn?.(nextRoute.places);
      } else if (nextRoute.tab === "trends") {
        applyTrendsRouteFn?.(nextRoute.trends);
      } else if (nextRoute.tab === "reaudit") {
        applyReauditRouteFn?.(nextRoute.reaudit);
      } else if (nextRoute.tab === "coastal") {
        applyCoastalRouteFn?.(nextRoute.coastal);
      } else if (nextRoute.tab === "methods" && nextRoute.methods.section) {
        scrollToMethodAnchor(nextRoute.methods.section);
      }
    } finally {
      bootHydrating = pendingLiveRoute !== null;
    }
  });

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

  document.addEventListener("click", (ev) => {
    const target = ev.target as HTMLElement | null;
    const toggle = target?.closest<HTMLButtonElement>(".chart-data-toggle");
    if (toggle) {
      const targetId = toggle.getAttribute("aria-controls");
      if (!targetId) return;
      const panel = document.getElementById(targetId);
      if (!panel) return;
      const expanded = toggle.getAttribute("aria-expanded") === "true";
      toggle.setAttribute("aria-expanded", String(!expanded));
      toggle.textContent = expanded ? "Show data" : "Hide data";
      panel.classList.toggle("hidden", expanded);
      return;
    }

    const pngBtn = target?.closest<HTMLButtonElement>(".chart-png-btn");
    if (pngBtn) {
      const wrap = pngBtn.closest<HTMLElement>(".chart-wrap");
      if (wrap) {
        void downloadSvgChartAsPng(wrap, {
          title: pngBtn.dataset.chartTitle ?? "UK Storm Overflow Observatory",
          subtitle: pngBtn.dataset.chartSource ?? "",
          source: pngBtn.dataset.chartSource ?? "csodata v2",
          tier: pngBtn.dataset.chartTier ?? "Reported",
          buildDateIso: latestSnapshotIso,
        });
      }
      return;
    }

    const citeBtn = target?.closest<HTMLButtonElement>(".chart-cite-btn");
    if (citeBtn) {
      const tier = (citeBtn.dataset.chartTier ?? "Reported") as
        | "Observed"
        | "Derived"
        | "Reported"
        | "Modelled";
      void copyCitation(
        {
          title: citeBtn.dataset.chartTitle ?? "UK Storm Overflow Observatory chart",
          source: citeBtn.dataset.chartSource ?? "csodata v2",
          tier,
          buildDateIso: latestSnapshotIso,
        },
        citeBtn
      );
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeDrawer();
    }
  });

  let activeCompany = initialRoute.live.company;
  let activeReceptor = initialRoute.live.receptor;
  let activeFaultReason = initialRoute.live.faultReason;
  let activeVintageCohort = initialRoute.live.vintageCohort;
  let activeColorMode: MapColorMode = initialRoute.live.colorMode;
  let revisionPeriod: RevisionPeriod = initialRoute.live.revisionPeriod;
  // undefined while loading, null if it could not be loaded
  let loadedRevisions: RevisionBundle | null | undefined;
  let activeStatuses = new Set<DisplayState>(initialRoute.live.statuses);
  let activeQuery = initialRoute.live.query;
  let dryDayOnly = initialRoute.live.dryDayOnly;
  let highSpillerOnly = initialRoute.live.highSpillerOnly;
  const coastalScope: CoastalScopeConfig = { ...initialRoute.live.coastalScope };
  let showRivers = initialRoute.live.showRivers;
  let showPlumes = initialRoute.live.showPlumes;
  let showPuffRings = initialRoute.live.showPuffRings;
  let showProtectedWaters = initialRoute.live.showProtectedWaters;
  let showTimelineRain = initialRoute.live.showTimelineRain;
  currentTracerMode = initialRoute.live.tracerMode;
  let cumulativeMode = initialRoute.live.cumulative;
  /** The reader's choice, which links carry. */
  let wantLongTimeline = initialRoute.live.longTimeline;
  /** What is on screen: false until the earlier hours arrive, or if they cannot be loaded. */
  let longTimeline = false;
  let clusterEnabled = initialRoute.live.clusterEnabled;
  let clusterRadius = initialRoute.live.clusterRadius;
  let clusterMaxZoom = initialRoute.live.clusterMaxZoom;
  /** The link gives a map position, so opening its monitor or river must not move the map. */
  let linkHasCamera = Boolean(initialRoute.live.camera);
  let pendingTimelineTs: string | undefined = initialRoute.live.timestamp;
  let pendingReachLid: string | null = initialRoute.live.reach ?? null;
  let mapMode: MapMode = initialRoute.live.mapMode;
  /** Model layers draw only in model mode; the chips keep their own on/off choice. */
  const effectiveModelLayers = () => ({
    showRivers: mapMode === "model" && showRivers,
    showPlumes: mapMode === "model" && showPlumes,
    showPuffRings: mapMode === "model" && showPuffRings,
  });

  liveStateGetter = () => ({
    mapMode,
    camera: currentCamera ?? mapInstance?.getCamera(),
    outfall: selectedOutfallUid ?? undefined,
    reach: selectedReachLid ?? pendingReachLid ?? undefined,
    company: activeCompany,
    receptor: activeReceptor,
    statuses: ALL_STATUSES.filter((s) => activeStatuses.has(s)),
    query: activeQuery,
    dryDayOnly,
    highSpillerOnly,
    coastalScope: { ...coastalScope },
    colorMode: activeColorMode,
    faultReason: activeFaultReason,
    vintageCohort: activeVintageCohort,
    revisionPeriod,
    showRivers,
    showPlumes,
    showPuffRings,
    showProtectedWaters,
    showTimelineRain,
    tracerMode: currentTracerMode,
    cumulative: cumulativeMode,
    longTimeline: wantLongTimeline,
    timestamp: loadedTimeline
      ? currentTracerMode !== "annual_2025" && currentFrameIdx < loadedTimeline.timestamps.length - 1
        ? loadedTimeline.timestamps[currentFrameIdx]
        : undefined
      : pendingTimelineTs,
    clusterEnabled,
    clusterRadius,
    clusterMaxZoom,
  });
  let hwSummaryData: MonitorHardwareSummary | null = null;
  let resetAllFiltersFn: (() => void) | null = null;
  let applyMonitorViewFn:
    | ((opts: { colorMode: MapColorMode; faultReason?: string; vintageCohort?: string }) => void)
    | null = null;

  const loadingOverlay = document.getElementById("map-loading");
  const emptyOverlay = document.getElementById("map-empty");

  const ensureEntityIndex = (): Promise<EntityIndexBundle | null> => {
    if (loadedEntityIndex) return Promise.resolve(loadedEntityIndex);
    if (entityIndexPromise) return entityIndexPromise;
    // Place pages also show the observation time and UK rainfall, which come with the overview data.
    entityIndexPromise = Promise.all([
      fetch("./data/entity_index.json").then((r) =>
        r.ok ? (r.json() as Promise<EntityIndexBundle>) : Promise.reject(new Error(`HTTP ${r.status}`))
      ),
      ensureOverviewData().catch(() => undefined),
    ])
      .then(([bundle]) => {
        loadedEntityIndex = bundle;
        const placesRoot = document.getElementById("places-content");
        if (placesRoot) {
          const showEntityOnMap = (entity: EntitySummary) => {
            openLiveWithOpts({
              query:
                entity.kind === "constituency" ||
                entity.kind === "beach" ||
                entity.kind === "shellfish"
                  ? entity.name
                  : undefined,
            });
            void ensureLiveMapLoaded().then(() => {
              const [minLon, minLat, maxLon, maxLat] = entity.bbox;
              const cLon = (minLon + maxLon) / 2;
              const cLat = (minLat + maxLat) / 2;
              requestAnimationFrame(() => {
                mapInstance?.resize();
                mapInstance?.flyToPoint(cLon, cLat, entity.kind === "beach" ? 12 : 10.5);
                document.getElementById("map")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
              });
            });
          };

          const mountPlaces = (nextState: PlacesUrlState) => {
            placesState = nextState;
            // Rivers and designated waters also need the order of monitors down each river.
            const needsPaths =
              loadedRiverPaths === undefined && ["river", "beach", "shellfish"].includes(nextState.kind);
            if (nextState.slug && ensureOutfallsFn && ((!loadedOutfalls && !outfallsLoadFailed) || needsPaths)) {
              void Promise.all([
                ensureOutfallsFn(),
                needsPaths
                  ? ensureUpstreamIndex().then((ix) => {
                      loadedRiverPaths = ix;
                    })
                  : undefined,
              ])
                .then(() => {
                  if (activeTab === "places" && placesState.slug) mountPlaces(placesState);
                })
                .catch((err) => {
                  console.error("Failed to load outfalls for place page:", err);
                  outfallsLoadFailed = true;
                  loadedRiverPaths ??= null;
                  if (activeTab === "places" && placesState.slug) mountPlaces(placesState);
                });
            }
            renderPlacesView({
              root: placesRoot,
              bundle,
              outfalls: loadedOutfalls,
              outfallsStatus: loadedOutfalls ? "ready" : outfallsLoadFailed ? "failed" : "loading",
              upstreamIndex: loadedRiverPaths,
              getObservedAtIso: () =>
                loadedSummaryStats?.observed_at_utc ?? loadedSummaryStats?.generated_at_utc ?? null,
              getRainfall: () => loadedEaTrends?.uk_rainfall_by_year,
              state: placesState,
              onChange: (next) => {
                placesState = next;
                scheduleUrlSync(true);
              },
              onShowOnMap: showEntityOnMap,
              onInspectOutfall: (uid) => openMonitorProfileFn?.(uid),
            });
          };

          applyPlacesRouteFn = mountPlaces;
          openEntityViewFn = (kind, name) => {
            const list = loadedEntityIndex?.entities[kind] ?? [];
            const match = list.find((e) => e.name.toLowerCase() === name.trim().toLowerCase());
            // Some rivers have no page (small ones, and names that separate rivers share).
            // The map shows their monitors where they are.
            if (!match && kind === "river") {
              openLiveWithOpts({ query: name });
              return;
            }
            placesState = { kind, slug: match?.slug, norm: placesState.norm };
            activateTab("places");
            mountPlaces(placesState);
          };

          mountPlaces(placesState);
        }
        return bundle;
      })
      .catch((err) => {
        console.error("Failed to load entity index:", err);
        const el = document.getElementById("places-content");
        if (el) el.innerHTML = `<div class="info-card">Failed to load UK places &amp; areas index.</div>`;
        entityIndexPromise = null;
        return null;
      });
    return entityIndexPromise;
  };
  // Map popups link to places before the places list is loaded. Loading it replaces this function.
  openEntityViewFn = (kind, name) => {
    void ensureEntityIndex().then((bundle) => {
      if (bundle) openEntityViewFn?.(kind, name);
    });
  };

  const renderOverviewNow = () => {
    const ovRoot = document.getElementById("overview-content");
    if (!ovRoot) return;
    renderOverview({
      root: ovRoot,
      mountSearch: (input, list) => mountSiteSearchFn?.(input, list),
      stats: loadedSummaryStats,
      trends: loadedEaTrends,
      hydro: loadedHydroSummary,
      notable: loadedNotableEvents,
      forensicAudit: loadedForensicAudit,
      getEntityIndex: () => loadedEntityIndex,
      ensureEntityIndex,
      onOpenLive: (opts) => openLiveWithOpts(opts),
      onPrefetchLive: () => {
        void ensureLiveMapLoaded();
      },
      onOpenTab: (tab) => activateTab(tab, true),
      onOpenCompany: (company) => openCompanyProfileFn?.(company),
      onOpenEntity: (kind, slug) => {
        placesState = { ...placesState, kind, slug };
        activateTab("places", true);
        void ensureEntityIndex().then(() => {
          applyPlacesRouteFn?.(placesState);
        });
      },
      onOpenNotableEvent: (ev) => {
        pendingNotableEvent = ev;
        activateTab("live", true);
        void ensureLiveMapLoaded();
      },
    });
  };

  const ensureOverviewData = (): Promise<void> => {
    if (overviewDataPromise) return overviewDataPromise;
    overviewDataPromise = Promise.all([
      fetch("./data/summary_stats.json")
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      fetch("./data/ea_trends.json")
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      fetch("./data/hydro_receptors.json")
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      fetch("./data/notable_events.json")
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
      fetch("./data/forensic_audit.json")
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null),
    ]).then(([stats, trends, hydro, notable, fa]) => {
      if (stats) {
        loadedSummaryStats = stats as SummaryStats;
        setDatasetVersion(loadedSummaryStats.dataset_version ?? loadedSummaryStats.generated_at_utc);
        latestSnapshotIso = loadedSummaryStats.generated_at_utc;
        renderFreshnessPill(loadedSummaryStats);
      }
      if (trends) loadedEaTrends = trends as EATrends;
      if (hydro) loadedHydroSummary = hydro as HydroReceptorsSummary;
      if (notable) loadedNotableEvents = notable as NotableEventsBundle;
      if (fa) loadedForensicAudit = fa as ForensicAuditSummary;
      renderOverviewNow();
      if (activeTab === "trends" && loadedEaTrends && !trendsRendered) {
        trendsRendered = true;
        renderEATrends(loadedEaTrends, trendsState, (next) => {
          trendsState = next;
          scheduleUrlSync(true);
        });
      }
    });
    return overviewDataPromise;
  };

  const ensureTabData = (tab: TabId) => {
    if (tab === "overview") {
      void ensureOverviewData();
      return;
    }
    if (tab === "places") {
      void ensureEntityIndex();
      return;
    }
    if (tab === "monitor") {
      void renderMonitorRoute();
      return;
    }
    if (tab === "compare") {
      void renderCompareRoute();
      return;
    }
    if (tab === "coast") {
      void renderCoastRoute();
      return;
    }
    if (tab === "methods") {
      void ensureOverviewData().then(() => {
        const dd = document.getElementById("data-dictionary");
        if (dd) renderDataDictionary(dd);
      });
      return;
    }
    if (tab === "company") {
      void renderCompanyRoute();
      return;
    }
    if (tab === "trends") {
      if (loadedEaTrends && !trendsRendered) {
        trendsRendered = true;
        renderEATrends(loadedEaTrends, trendsState, (next) => {
          trendsState = next;
          scheduleUrlSync(true);
        });
      } else if (!loadedEaTrends) {
        void ensureOverviewData();
      }
      return;
    }
    if (tab === "forensics" && !forensicsLoaded) {
      forensicsLoaded = true;
      void Promise.all([
        loadedForensicAudit
          ? Promise.resolve(loadedForensicAudit)
          : fetch("./data/forensic_audit.json")
              .then((r) => (r.ok ? r.json() : null))
              .catch(() => null),
        fetch("./data/anomaly_report.json")
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null),
        hwSummaryData
          ? Promise.resolve(hwSummaryData)
          : fetch("./data/monitor_hardware.json")
              .then((r) => (r.ok ? r.json() : null))
              .catch(() => null),
        fetch("./data/monitor_activity.json")
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null),
        fetch("./data/data_checks.json")
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null),
        ensureOverviewData(),
      ]).then(([fa, anomaly, hw, activity, checks]) => {
        if (fa) loadedForensicAudit = fa as ForensicAuditSummary;
        if (hw) hwSummaryData = hw as MonitorHardwareSummary;
        if (activity) loadedMonitorActivity = activity as MonitorActivityBundle;
        renderForensicsTab(
          loadedForensicAudit,
          (anomaly as AnomalyReport | null) ?? null,
          hwSummaryData,
          inspectOutfall,
          (opts) => {
            activateTab("live", true);
            void ensureLiveMapLoaded().then(() => {
              applyMonitorViewFn?.(opts);
            });
          }
        );
        const slot = document.getElementById("data-checks-slot");
        if (slot && checks) renderDataChecksPanel(slot, checks as DataChecks, loadedSummaryStats);
        const revSlot = document.getElementById("revisions-slot");
        if (revSlot) {
          void loadRevisions().then((b) =>
            renderRevisionsPanel(revSlot, b, {
              onInspect: inspectOutfall,
              onShowMap: () => {
                activateTab("live", true);
                void ensureLiveMapLoaded().then(() => applyMonitorViewFn?.({ colorMode: "revised" }));
              },
            })
          );
        }
      });
      return;
    }
    if (tab === "reaudit" && !reauditLoaded) {
      reauditLoaded = true;
      fetch("./data/legacy_reaudit.json")
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then((reaudit: LegacyReaudit) =>
          renderReaudit(reaudit, reauditState, (next) => {
            reauditState = next;
            scheduleUrlSync(true);
          })
        )
        .catch((err) => {
          console.error("Failed to load legacy reaudit bundle:", err);
          reauditLoaded = false;
          document.getElementById("reaudit-content")!.innerHTML =
            `<div class="info-card">Failed to load 2020&ndash;2023 re-audit data.</div>`;
        });
      return;
    }
    if (tab === "coastal" && !coastalLoaded) {
      coastalLoaded = true;
      fetch("./data/coastal_study.json")
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then((coastal: CoastalStudy) =>
          renderCoastalStudy(coastal, coastalState, (next) => {
            coastalState = next;
            scheduleUrlSync(true);
          })
        )
        .catch((err) => {
          console.error("Failed to load coastal study bundle:", err);
          coastalLoaded = false;
          document.getElementById("coastal-content")!.innerHTML =
            `<div class="info-card">Failed to load coastal &amp; Solent study data.</div>`;
        });
      fetch("./data/wwtw_forensics.json")
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then((wwtw: WWTWForensicsBundle) => renderWWTWForensics(wwtw, inspectOutfall))
        .catch(() => {
          const el = document.getElementById("wwtw-forensics-content");
          if (el) el.innerHTML = "";
        });
    }
  };
  ensureTabDataFn = ensureTabData;

  const inspectOutfall = (uid: string) => {
    pendingInspectUid = uid;
    activateTab("live", true);
    void ensureLiveMapLoaded();
  };

  const openLiveWithOpts = (opts?: {
    company?: string;
    receptor?: string;
    query?: string;
    locate?: boolean;
    nearby?: { lat: number; lon: number; label: string };
  }) => {
    if (opts) {
      pendingOpenLiveOpts = opts;
    }
    activateTab("live", true);
    void ensureLiveMapLoaded();
  };

  // ── Monitor and company profiles (#monitor?id=…, #company?id=…) ──
  const profileCallbacks: ProfileCallbacks = {
    onShowMonitorOnMap: (uid) => inspectOutfall(uid),
    onShowCompanyOnMap: (company) => openLiveWithOpts({ company }),
    onOpenCompany: (company) => openCompanyProfile(company),
    onOpenMonitor: (uid) => openMonitorProfile(uid),
    onOpenPlace: (kind, name) => {
      void ensureEntityIndex().then(() => openEntityViewFn?.(kind, name));
    },
    onCopyLink: (btn) => handleCopyLinkClick(btn),
  };

  const renderMonitorRoute = async (): Promise<void> => {
    const root = document.getElementById("monitor-content");
    if (!root) return;
    const uid = profileState.monitor;
    if (!uid) {
      root.innerHTML = `<div class="info-card">No monitor selected. <a href="#live">Open the live map</a> and select a monitor.</div>`;
      return;
    }
    root.innerHTML = `<div class="info-card">Loading monitor&hellip;</div>`;
    try {
      await ensureOverviewData();
      const [geo, riverPaths] = await Promise.all([ensureOutfalls(), ensureUpstreamIndex()]);
      const feat = geo.features.find((f) => f.properties.u === uid) ?? null;
      const shard = feat ? await loadCompanyHistoryShard(feat.properties.c) : null;
      if (activeTab !== "monitor" || profileState.monitor !== uid) return;
      renderMonitorProfile({
        root,
        uid,
        props: feat?.properties ?? null,
        history: shard?.assets[uid] ?? null,
        shard,
        stats: loadedSummaryStats,
        observedIso: loadedSummaryStats?.observed_at_utc ?? null,
        buildIso: loadedSummaryStats?.generated_at_utc ?? null,
        upstream: feat && riverPaths ? upstreamOfMonitor(riverPaths, geo, feat.properties) : undefined,
        rainfall: loadedEaTrends?.uk_rainfall_by_year,
        callbacks: profileCallbacks,
      });
    } catch (err) {
      console.error("Failed to load monitor profile:", err);
      root.innerHTML = `<div class="info-card">The monitor data could not be loaded. Refresh to try again.</div>`;
    }
  };

  const renderCompanyRoute = async (): Promise<void> => {
    const root = document.getElementById("company-content");
    if (!root) return;
    const company = profileState.company;
    if (!company) {
      root.innerHTML = `<div class="info-card">No water company selected. <a href="#overview">Choose one from the overview</a>.</div>`;
      return;
    }
    root.innerHTML = `<div class="info-card">Loading water company&hellip;</div>`;
    try {
      await ensureOverviewData();
      // Outfalls only link the top-monitor rows; render without them if they fail.
      const geo = await ensureOutfalls().catch(() => null);
      if (activeTab !== "company" || profileState.company !== company) return;
      renderCompanyProfile({
        root,
        company,
        stats: loadedSummaryStats,
        trends: loadedEaTrends,
        outfalls: geo,
        buildIso: loadedSummaryStats?.generated_at_utc ?? null,
        callbacks: profileCallbacks,
      });
    } catch (err) {
      console.error("Failed to load company profile:", err);
      root.innerHTML = `<div class="info-card">The company data could not be loaded. Refresh to try again.</div>`;
    }
  };

  // Changing the hash adds a history entry, as activateTab does for other views.
  const openProfile = (tab: "monitor" | "company", id: string) => {
    const nextHash = `#${tab}?${new URLSearchParams({ id }).toString()}`;
    window.scrollTo({ top: 0 });
    if (window.location.hash === nextHash) {
      ensureTabDataFn?.(tab);
    } else {
      window.location.hash = nextHash;
    }
  };
  const renderCompareRoute = async (): Promise<void> => {
    const root = document.getElementById("compare-content");
    if (!root) return;
    const bundle = await ensureEntityIndex();
    if (!bundle || activeTab !== "compare") return;
    // The URL wins; with no places in it, use the list built with "Add to compare".
    if (!profileState.compare?.length) {
      const saved = readCompareList();
      if (saved.length) {
        profileState = { compare: saved };
        scheduleUrlSync(true);
      }
    }
    renderComparePage({
      root,
      bundle,
      refs: profileState.compare ?? [],
      buildIso: loadedSummaryStats?.generated_at_utc ?? null,
      onOpenPlace: (e) => {
        const qs = new URLSearchParams();
        if (e.kind !== "constituency") qs.set("kind", e.kind);
        qs.set("slug", e.slug);
        window.location.hash = `#places?${qs.toString()}`;
      },
      onChange: (refs) => {
        writeCompareList(refs as CompareRef[]);
        profileState = { compare: refs };
        scheduleUrlSync(true);
        void renderCompareRoute();
      },
    });
  };

  const renderCoastRoute = async (): Promise<void> => {
    const root = document.getElementById("coast-content");
    if (!root) return;
    try {
      await ensureOverviewData();
      const [geo, audit] = await Promise.all([
        ensureOutfalls(),
        loadedForensicAudit
          ? Promise.resolve(loadedForensicAudit)
          : fetch("./data/forensic_audit.json")
              .then((r) => (r.ok ? (r.json() as Promise<ForensicAuditSummary>) : null))
              .catch(() => null),
      ]);
      if (audit) loadedForensicAudit = audit;
      if (activeTab !== "coast") return;
      renderUkCoastView({
        root,
        outfalls: geo,
        audit: loadedForensicAudit,
        observedIso: loadedSummaryStats?.observed_at_utc ?? null,
        onOpenMonitor: (uid) => openMonitorProfile(uid),
        onOpenCompany: (c) => openCompanyProfile(c),
        onOpenPlace: (kind, name) => {
          void ensureEntityIndex().then(() => openEntityViewFn?.(kind, name));
        },
        onOpenModelMap: () => {
          openLiveWithOpts();
          void ensureLiveMapLoaded().then(() => setMapModeFn?.("model"));
        },
      });
    } catch (err) {
      console.error("Failed to load UK coastal view:", err);
      root.innerHTML = `<div class="info-card">The coastal data could not be loaded. Refresh to try again.</div>`;
    }
  };

  const openMonitorProfile = (uid: string) => openProfile("monitor", uid);
  const openCompanyProfile = (company: string) => openProfile("company", company);
  openMonitorProfileFn = openMonitorProfile;
  openCompanyProfileFn = openCompanyProfile;

  // ── Site-wide search (header and Overview hero) ──
  const openSearchResult = (r: GlobalResult) => {
    if (activeTab === "live" && showResultOnMapFn) {
      showResultOnMapFn(r);
      return;
    }
    openResultPage(r);
  };
  const openResultPage = (r: GlobalResult) => {
    if (r.type === "entity") {
      const qs = new URLSearchParams();
      if (r.kind !== "constituency") qs.set("kind", r.kind);
      qs.set("slug", r.slug);
      window.scrollTo({ top: 0 });
      window.location.hash = `#places?${qs.toString()}`;
    } else if (r.type === "company") {
      openCompanyProfile(r.company);
    } else if (r.type === "monitor") {
      openMonitorProfile(r.uid);
    } else {
      openLiveWithOpts({ nearby: { lat: r.lat, lon: r.lon, label: r.label } });
    }
  };
  const mountSiteSearch = (input: HTMLInputElement, list: HTMLUListElement) => {
    mountGlobalSearch({
      input,
      list,
      prefetch: () => {
        void ensureEntityIndex();
      },
      ensureSources: async () => {
        await ensureEntityIndex();
        await ensureOutfalls();
      },
      getEntities: () => loadedEntityIndex,
      getOutfalls: () => loadedOutfalls,
      lookupExternal: (q) => placeSearchIndex.lookupExternal(q),
      onPick: openSearchResult,
    });
  };
  mountSiteSearchFn = mountSiteSearch;
  const headerSearchInput = document.getElementById("global-search-box") as HTMLInputElement | null;
  const headerSearchList = document.getElementById("global-search-list") as HTMLUListElement | null;
  if (headerSearchInput && headerSearchList) mountSiteSearch(headerSearchInput, headerSearchList);

  // Outfalls are shared by the live map and place pages. Place pages opened
  // from a shared link must not depend on the live map having loaded first.
  const ensureOutfalls = (): Promise<OutfallGeoJSON> => {
    if (loadedOutfalls) return Promise.resolve(loadedOutfalls);
    if (outfallsPromise) return outfallsPromise;
    outfallsPromise = fetch("./data/uk_outfalls.geojson")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((geo: OutfallGeoJSON) => {
        loadedOutfalls = geo;
        return geo;
      })
      .catch((err) => {
        outfallsPromise = null;
        throw err;
      });
    return outfallsPromise;
  };
  ensureOutfallsFn = ensureOutfalls;

  const ensureLiveMapLoaded = (): Promise<void> => {
    if (liveMapLoadPromise) {
      void liveMapLoadPromise.then(() => consumeLivePendingFn?.());
      return liveMapLoadPromise;
    }
    liveMapLoadPromise = (async () => {
      const map = new ObservatoryMap(
        "map",
        renderDrawer,
        resolveTheme(),
        renderReachDrawer,
        initialRoute.live.camera,
        (cam) => {
          currentCamera = cam;
          if (activeTab === "live") {
            scheduleUrlSync(false);
          }
        }
      );
      mapInstance = map;
      map.setOnSelectProtectedWater(renderProtectedWaterDrawer);
      onThemeChange((resolved) => map.setTheme(resolved));

      try {
        await ensureOverviewData();
        const stats: SummaryStats | null = loadedSummaryStats;
        const geo = await ensureOutfalls();
        if (!stats) {
          throw new Error("Summary stats unavailable");
        }
        latestSnapshotIso = stats.generated_at_utc;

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
    document.getElementById("download-view-csv")?.addEventListener("click", () => {
      const stamp = (latestSnapshotIso ?? new Date().toISOString()).slice(0, 10);
      downloadOutfallsCsv(`storm-overflow-monitors-${stamp}.csv`, map.getFilteredFeatures());
    });
    const openFiltersBtn = document.getElementById("open-filters-btn") as HTMLButtonElement | null;
    const clearKeyFilterBtn = document.getElementById("clear-key-filter") as HTMLButtonElement | null;
    const nameFilterInput = document.getElementById("name-filter") as HTMLInputElement | null;
    nameFilterInput?.addEventListener("input", () => {
      activeQuery = nameFilterInput.value;
      update();
      scheduleUrlSync(false);
    });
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
          upVal.textContent = `${coastalScope.maxHours} h`;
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

    const drawMapLegend = () => {
      const { shown, total } = map.revisedCounts();
      const keyFilter = activeColorMode === "fault_reason" ? activeFaultReason : activeVintageCohort;
      renderColourKey(
        activeColorMode,
        hwSummaryData,
        revisionLegendHtml(loadedRevisions, revisionPeriod, shown, total),
        keyFilter
      );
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
          faultReason: activeFaultReason,
          vintageCohort: activeVintageCohort,
        },
        fitCompany
      );
      const isFiltered =
        activeCompany !== "all" ||
        activeReceptor !== "all" ||
        activeFaultReason !== "all" ||
        activeVintageCohort !== "all" ||
        activeStatuses.size !== ALL_STATUSES.length ||
        activeQuery.trim().length > 0 ||
        dryDayOnly ||
        coastalScope.enabled ||
        highSpillerOnly;

      renderStatusCounts(res.byStatus);
      const all = stats.total_monitors.toLocaleString();
      filterCountEl.textContent = isFiltered
        ? `${res.total.toLocaleString()} of ${all} monitors`
        : `${all} monitors`;
      // A filter chosen in the key, or by a link, is named here so it can be seen and removed.
      const keyFilterLabel =
        activeFaultReason !== "all"
          ? `Fault: ${FAULT_REASON_LABELS[activeFaultReason] ?? activeFaultReason}`
          : activeVintageCohort !== "all"
            ? `Monitor age: ${VINTAGE_COHORT_LABELS[activeVintageCohort] ?? activeVintageCohort}`
            : "";
      if (clearKeyFilterBtn) {
        clearKeyFilterBtn.classList.toggle("hidden", !keyFilterLabel);
        clearKeyFilterBtn.textContent = `${keyFilterLabel} ×`;
        clearKeyFilterBtn.setAttribute("aria-label", `Remove filter, ${keyFilterLabel}`);
      }
      if (openFiltersBtn) {
        const n = [
          activeCompany !== "all",
          activeReceptor !== "all",
          activeQuery.trim().length > 0,
          dryDayOnly,
          coastalScope.enabled,
          highSpillerOnly,
          Boolean(keyFilterLabel),
        ].filter(Boolean).length;
        openFiltersBtn.textContent = n > 0 ? `Filter (${n})` : "Filter";
        openFiltersBtn.classList.toggle("has-active", n > 0);
      }
      if (scopeHint && coastalScope.enabled) {
        if (coastalScope.mode === "direct") {
          scopeHint.textContent = `Direct: ${res.directCoastal.toLocaleString()} outfalls (choose an upstream range above to include feeding rivers).`;
        } else {
          const limTxt =
            coastalScope.mode === "upstream_hours"
              ? `≤${coastalScope.maxHours} h travel`
              : coastalScope.mode === "upstream_km"
                ? `≤${coastalScope.maxKm} km river`
                : "full basin";
          scopeHint.textContent = `Direct: ${res.directCoastal.toLocaleString()} · River-fed: +${res.indirectCoastal.toLocaleString()} (${limTxt}, mouth ≤${coastalScope.mouthMaxKm.toFixed(1)} km)`;
        }
      }
      resetBtn.classList.toggle("hidden", !isFiltered);
      emptyOverlay?.classList.toggle("hidden", res.total > 0);
      renderCompanyTable(stats, activeCompany, setCompany);
      if (activeColorMode === "revised") drawMapLegend();
    };

    const setCompany = (company: string) => {
      activeCompany = company;
      select.value = company;
      update(true);
    };

    // With every status shown, no button is pressed: pressing one shows only that status.
    const syncStatusChips = () => {
      const allOn = activeStatuses.size === ALL_STATUSES.length;
      document.querySelectorAll<HTMLButtonElement>("#status-pills [data-status]").forEach((p) => {
        const on = !allOn && activeStatuses.has(p.dataset.status as DisplayState);
        p.classList.toggle("active", on);
        p.setAttribute("aria-pressed", String(on));
      });
    };

    const setColorModeUi = (mode: MapColorMode) => {
      activeColorMode = mode;
      map.setColorMode(mode);
      const modeSelect = document.getElementById("map-color-mode") as HTMLSelectElement | null;
      if (modeSelect) modeSelect.value = mode;
      // Status dots would no longer match the map, so they show only in status colours.
      document.getElementById("status-pills")?.classList.toggle("is-not-key", mode !== "status");
      document.getElementById("revision-period-row")?.classList.toggle("hidden", mode !== "revised");
      document.querySelectorAll<HTMLButtonElement>("#revision-period .seg-btn").forEach((b) => {
        const act = b.dataset.period === revisionPeriod;
        b.classList.toggle("active", act);
        b.setAttribute("aria-checked", String(act));
      });
      drawMapLegend();
      if (mode === "revised") {
        void loadRevisions().then((b) => {
          loadedRevisions = b;
          if (activeColorMode !== "revised") return;
          map.setRevisionEffects(b ? latestEffects(b, revisionPeriod) : new Map());
          drawMapLegend();
        });
      }
    };

    document.querySelectorAll<HTMLButtonElement>("#revision-period .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        revisionPeriod = (btn.dataset.period as RevisionPeriod) ?? "all";
        setColorModeUi("revised");
        scheduleUrlSync(true);
      });
    });

    const resetAll = () => {
      activeCompany = "all";
      activeReceptor = "all";
      activeFaultReason = "all";
      activeVintageCohort = "all";
      activeStatuses = new Set(ALL_STATUSES);
      activeQuery = "";
      dryDayOnly = false;
      coastalScope.enabled = false;
      coastalScope.mode = "direct";
      highSpillerOnly = false;
      select.value = "all";
      receptorSelect.value = "all";
      if (nameFilterInput) nameFilterInput.value = "";
      map.clearSearchPin();
      document.getElementById("nearby-summary-pill")?.classList.add("hidden");
      syncStatusChips();
      syncScopePanelUi();
      drawMapLegend();
      ["toggle-dry-day", "toggle-coastal", "toggle-high-spiller"].forEach((id) => {
        const el = document.getElementById(id);
        el?.classList.remove("active");
        el?.setAttribute("aria-pressed", "false");
      });
      update(true);
    };
      resetAllFiltersFn = resetAll;

    const syncAllLiveUi = () => {
      select.value = activeCompany;
      receptorSelect.value = activeReceptor;
      if (nameFilterInput) nameFilterInput.value = activeQuery;
      syncStatusChips();
      syncScopePanelUi();
      setColorModeUi(activeColorMode);
      const syncFlagBtn = (id: string, on: boolean) => {
        const el = document.getElementById(id);
        if (el instanceof HTMLInputElement) {
          el.checked = on;
          return;
        }
        el?.classList.toggle("active", on);
        el?.setAttribute("aria-pressed", String(on));
      };
      syncFlagBtn("toggle-dry-day", dryDayOnly);
      syncFlagBtn("toggle-coastal", coastalScope.enabled);
      syncFlagBtn("toggle-high-spiller", highSpillerOnly);
      syncMapModeUiFn?.();
      syncFlagBtn("toggle-rivers", showRivers);
      syncFlagBtn("toggle-plumes", showPlumes);
      syncFlagBtn("toggle-puff-rings", showPuffRings);
      syncFlagBtn("toggle-protected-waters", showProtectedWaters);
      syncFlagBtn("toggle-timeline-rain", showTimelineRain);
      document.getElementById("legend-protected-group")?.classList.toggle("hidden", !showProtectedWaters);
      syncClusterUi();
      syncTracerUi();
    };

    const syncClusterUi = () => {
      const clusterToggle = document.getElementById("toggle-cluster") as HTMLInputElement | null;
      if (clusterToggle) clusterToggle.checked = clusterEnabled;
      map.setClusterConfig({
        enabled: clusterEnabled,
        radius: clusterRadius,
        maxZoom: clusterMaxZoom,
      });
    };

    const syncTracerUi = () => {
      const tracerSelect = document.getElementById("tracer-mode") as HTMLSelectElement | null;
      if (tracerSelect) tracerSelect.value = currentTracerMode;
      const cumulativeBox = document.getElementById("toggle-cumulative") as HTMLInputElement | null;
      if (cumulativeBox) cumulativeBox.checked = cumulativeMode;
      document
        .getElementById("time-scrubber")
        ?.classList.toggle("is-annual", currentTracerMode === "annual_2025");
      const windowEl = document.getElementById("key-model-window");
      if (windowEl) {
        const hours = timelineHours(loadedTimeline?.timestamps ?? []) || 72;
        windowEl.textContent =
          currentTracerMode === "annual_2025" ? "2025, full year" : `Last ${spanLabel(hours)}`;
      }
    };

    applyMonitorViewFn = (opts) => {
      activateTab("live", true);
      activeFaultReason = opts.faultReason ?? "all";
      activeVintageCohort = opts.vintageCohort ?? "all";
      setColorModeUi(opts.colorMode);
      update(false);
      scheduleUrlSync(true);
      requestAnimationFrame(() => {
        map.resize();
        document.getElementById("map")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    };

    const colorModeSelect = document.getElementById("map-color-mode") as HTMLSelectElement | null;
    colorModeSelect?.addEventListener("change", () => {
      const mode = colorModeSelect.value as MapColorMode;
      if (mode !== "fault_reason") activeFaultReason = "all";
      if (mode !== "vintage") activeVintageCohort = "all";
      setColorModeUi(mode);
      update(false);
      scheduleUrlSync(true);
    });

    const setKeyFilter = ({ mode, value }: KeyFilter) => {
      if (mode === "fault_reason") activeFaultReason = activeFaultReason === value ? "all" : value;
      else activeVintageCohort = activeVintageCohort === value ? "all" : value;
      update(false);
      drawMapLegend();
      scheduleUrlSync(true);
    };
    document.getElementById("legend-colour-rows")?.addEventListener("click", (ev) => {
      const value = (ev.target as HTMLElement).closest<HTMLElement>("[data-key-filter]")?.dataset.keyFilter;
      if (value && (activeColorMode === "fault_reason" || activeColorMode === "vintage")) {
        setKeyFilter({ mode: activeColorMode, value });
      }
    });
    clearKeyFilterBtn?.addEventListener("click", () => {
      activeFaultReason = "all";
      activeVintageCohort = "all";
      update(false);
      drawMapLegend();
      scheduleUrlSync(true);
    });

    select.addEventListener("change", () => {
      activeCompany = select.value;
      update(true);
      scheduleUrlSync(true);
    });
    receptorSelect.addEventListener("change", () => {
      activeReceptor = receptorSelect.value;
      update(false);
      scheduleUrlSync(true);
    });
    document.querySelectorAll<HTMLButtonElement>("#status-pills [data-status]").forEach((pill) => {
      pill.addEventListener("click", () => {
        const st = pill.dataset.status as DisplayState;
        if (activeStatuses.size === ALL_STATUSES.length) {
          activeStatuses = new Set([st]);
        } else if (activeStatuses.has(st)) {
          activeStatuses.delete(st);
          if (activeStatuses.size === 0) activeStatuses = new Set(ALL_STATUSES);
        } else {
          activeStatuses.add(st);
        }
        syncStatusChips();
        update();
        scheduleUrlSync(true);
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
        scheduleUrlSync(true);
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
      scheduleUrlSync(true);
    });
    upRange?.addEventListener("input", () => {
      const v = Number(upRange.value);
      if (coastalScope.mode === "upstream_hours") {
        coastalScope.maxHours = v;
        if (upVal) upVal.textContent = `${v} h`;
      } else if (coastalScope.mode === "upstream_km") {
        coastalScope.maxKm = v;
        if (upVal) upVal.textContent = `${v} km`;
      }
      update();
      scheduleUrlSync(false);
    });
    mouthRange?.addEventListener("input", () => {
      coastalScope.mouthMaxKm = Number(mouthRange.value);
      if (mouthVal) mouthVal.textContent = `${coastalScope.mouthMaxKm.toFixed(1)} km`;
      update();
      scheduleUrlSync(false);
    });

    /** Change the hours on the timeline. Resolves once they are shown, or could not be. */
    let setTimelineSpan: ((long: boolean, at?: string) => Promise<void>) | null = null;
    const syncTransport = () => {
      map.setTransportState({
        ...effectiveModelLayers(),
        tracerMode: currentTracerMode,
        cumulative: cumulativeMode,
        frameIdx: currentFrameIdx,
      });
    };
    const wireLayerBox = (id: string, set: (v: boolean) => void) => {
      const box = document.getElementById(id) as HTMLInputElement | null;
      box?.addEventListener("change", () => {
        set(box.checked);
        syncTransport();
        scheduleUrlSync(true);
      });
    };
    // Map mode: observed monitors, or the model spread estimate with its timeline.
    const mapDockEl = document.getElementById("map-dock");
    const mapLegendEl = document.getElementById("map-legend");
    const mapLayoutEl = document.getElementById("map-layout");
    const syncMapModeUi = () => {
      document.querySelectorAll<HTMLButtonElement>("#map-mode-switch .seg-btn").forEach((b) => {
        const on = b.dataset.mapMode === mapMode;
        b.classList.toggle("active", on);
        b.setAttribute("aria-checked", String(on));
      });
      mapDockEl?.classList.toggle("is-observed-mode", mapMode === "observed");
      mapLegendEl?.classList.toggle("is-observed-mode", mapMode === "observed");
      mapLayoutEl?.classList.toggle("has-timeline", mapMode === "model");
      syncTimelineRainFn?.();
    };
    const setMapMode = (next: MapMode) => {
      if (next === mapMode) return;
      mapMode = next;
      syncMapModeUi();
      syncTransport();
      if (mapMode === "model" && wantLongTimeline && !longTimeline) {
        void setTimelineSpan?.(true, loadedTimeline?.timestamps[currentFrameIdx]);
      }
      scheduleUrlSync(true);
    };
    setMapModeFn = setMapMode;
    syncMapModeUiFn = syncMapModeUi;
    document.querySelectorAll<HTMLButtonElement>("#map-mode-switch .seg-btn").forEach((b) => {
      b.addEventListener("click", () => setMapMode(b.dataset.mapMode === "model" ? "model" : "observed"));
    });
    syncMapModeUi();

    wireLayerBox("toggle-rivers", (v) => (showRivers = v));
    wireLayerBox("toggle-plumes", (v) => (showPlumes = v));
    wireLayerBox("toggle-puff-rings", (v) => (showPuffRings = v));

    // Protected waters (Bathing & Shellfish sites) layer
    const ensureProtectedWatersLoaded = async (): Promise<void> => {
      if (loadedProtectedWaters) return;
      try {
        const res = await fetch("./data/protected_waters.geojson");
        if (!res.ok) return;
        const fc: ProtectedWatersGeoJSON = await res.json();
        loadedProtectedWaters = fc;
        map.setProtectedWatersData(fc);
      } catch {
        // ignore offline fetch failure
      }
    };
    const syncProtectedWatersLayer = async () => {
      protectedWatersVisible = showProtectedWaters;
      const box = document.getElementById("toggle-protected-waters") as HTMLInputElement | null;
      if (box) box.checked = showProtectedWaters;
      document.getElementById("legend-protected-group")?.classList.toggle("hidden", !showProtectedWaters);
      if (showProtectedWaters) {
        await ensureProtectedWatersLoaded();
      }
      map.setShowProtectedWaters(showProtectedWaters);
    };
    document.getElementById("toggle-protected-waters")?.addEventListener("change", () => {
      showProtectedWaters = !showProtectedWaters;
      void syncProtectedWatersLayer();
      scheduleUrlSync(true);
    });
    if (showProtectedWaters) void syncProtectedWatersLayer();

    // Radar rain for the timeline hour. The file is fetched the first time rain is drawn.
    const rainNote = document.getElementById("rain-hour-note");
    const setRainNote = (text: string) => {
      if (!rainNote || rainNote.textContent === text) return;
      rainNote.textContent = text;
      rainNote.classList.toggle("hidden", text === "");
    };
    let rainUnavailable = false;
    /** Rain for the hours before the latest 72, fetched when the timeline shows them. */
    let earlierRain: "none" | "loading" | "ready" = "none";
    map.setRainStatusHandler((status) => {
      setRainNote(
        rainUnavailable
          ? "Rain radar could not be loaded"
          : status === "loading" || (status === "no_radar" && longTimeline && earlierRain === "loading")
            ? "Loading rain radar"
            : status === "no_radar"
              ? "No radar data for this hour"
              : status === "yearly"
                ? "Rain is hourly, so it is not shown for the full year"
                : ""
      );
    });
    const syncTimelineRainLayer = async () => {
      const box = document.getElementById("toggle-timeline-rain") as HTMLInputElement | null;
      if (box) box.checked = showTimelineRain;
      // Rain is drawn for the timeline hour, so it belongs to model mode.
      const visible = () => showTimelineRain && mapMode === "model";
      map.setShowTimelineRain(visible());
      if (!visible()) {
        setRainNote("");
        return;
      }
      if (!rainRadarRequest) {
        rainUnavailable = false;
        rainRadarRequest = loadRainRadar("./data/rain_radar.bin");
        const first = await rainRadarRequest;
        if (first) {
          map.setRainRadar(first);
        } else {
          rainRadarRequest = null; // try again next time rain is switched on
          rainUnavailable = true;
          map.setShowTimelineRain(visible());
        }
      }
      const radar = await rainRadarRequest;
      if (!radar || !longTimeline || earlierRain !== "none") return;
      earlierRain = "loading";
      map.setShowTimelineRain(visible());
      const earlier = await loadRainRadar("./data/rain_radar_earlier.bin");
      if (earlier) radar.addHours(earlier);
      earlierRain = earlier ? "ready" : "none";
      map.setShowTimelineRain(visible());
    };
    syncTimelineRainFn = () => void syncTimelineRainLayer();
    document.getElementById("toggle-timeline-rain")?.addEventListener("change", () => {
      showTimelineRain = !showTimelineRain;
      void syncTimelineRainLayer();
      scheduleUrlSync(true);
    });
    void syncTimelineRainLayer();

    // Header search results and "Locate me", with a summary of what is nearby
    const nearbyPill = document.getElementById("nearby-summary-pill");
    const locateBtn = document.getElementById("locate-me-btn");
    if (locateBtn) map.addButtonControl(locateBtn);

    const showPill = (html: string, page?: { label: string; open: () => void }) => {
      if (!nearbyPill) return;
      nearbyPill.innerHTML = `${html}
        <span class="nearby-actions">
          ${page ? `<button type="button" class="btn-ghost btn-sm" id="nearby-open-page">${escapeHtml(page.label)}</button>` : ""}
          <button type="button" class="btn-ghost btn-sm" id="clear-search-pin">Clear</button>
        </span>`;
      nearbyPill.classList.remove("hidden");
      document.getElementById("nearby-open-page")?.addEventListener("click", () => page?.open());
      document.getElementById("clear-search-pin")?.addEventListener("click", () => {
        map.clearSearchPin();
        nearbyPill.classList.add("hidden");
      });
    };

    const showNearbyFor = (lat: number, lon: number, label: string, zoom = 12) => {
      map.flyToPoint(lon, lat, zoom);
      map.setSearchPin(lat, lon, label);
      if (loadedOutfalls) {
        showPill(formatNearbyHtml(computeNearbySummary(lat, lon, label, loadedOutfalls.features, 3.0)));
      }
    };

    showResultOnMapFn = (r) => {
      closeLiveSheetFn?.();
      closeDrawer();
      if (r.type === "location") {
        showNearbyFor(r.lat, r.lon, r.label);
      } else if (r.type === "company") {
        setCompany(r.company);
        map.clearSearchPin();
        nearbyPill?.classList.add("hidden");
      } else if (r.type === "monitor") {
        // Keep the current filters unless they hide this monitor.
        if (map.getFilteredFeatures().some((f) => f.properties.u === r.uid)) map.focusOutfall(r.uid, true);
        else inspectOutfall(r.uid);
      } else {
        const entity = loadedEntityIndex?.entities[r.kind]?.find((e) => e.slug === r.slug);
        if (!entity) {
          openResultPage(r);
          return;
        }
        // The place's own counts, as on its page. A 3 km circle round the middle of a harbour,
        // river or constituency would leave out most of its monitors.
        map.clearSearchPin();
        map.fitToBounds(entity.bbox);
        showPill(
          `<div class="nearby-counts"><strong>${escapeHtml(entity.name)}</strong> &middot;
            <strong>${entity.assets.toLocaleString()}</strong> ${entity.assets === 1 ? "monitor" : "monitors"}
            (${entity.discharging.toLocaleString()} discharging, ${entity.recent_48h.toLocaleString()} recent &le;48 h, ${entity.offline.toLocaleString()} offline)</div>`,
          { label: "Open place page", open: () => openResultPage(r) }
        );
      }
      scheduleUrlSync(true);
    };

    locateBtn?.addEventListener("click", () => {
      if (!navigator.geolocation) {
        if (nearbyPill) {
          nearbyPill.textContent = "Geolocation is not supported by this browser.";
          nearbyPill.classList.remove("hidden");
        }
        return;
      }
      locateBtn.setAttribute("disabled", "true");
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          locateBtn.removeAttribute("disabled");
          showNearbyFor(pos.coords.latitude, pos.coords.longitude, "Your location", 12.2);
        },
        () => {
          locateBtn.removeAttribute("disabled");
          if (nearbyPill) {
            nearbyPill.textContent = "Location permission denied or unavailable.";
            nearbyPill.classList.remove("hidden");
          }
        },
        { enableHighAccuracy: false, timeout: 8000 }
      );
    });
    resetBtn.addEventListener("click", () => {
      resetAll();
      scheduleUrlSync(true);
    });
    document.getElementById("map-empty-reset")?.addEventListener("click", () => {
      resetAll();
      scheduleUrlSync(true);
    });

    const clusterToggle = document.getElementById("toggle-cluster") as HTMLInputElement | null;
    clusterToggle?.addEventListener("change", () => {
      clusterEnabled = clusterToggle.checked;
      syncClusterUi();
      scheduleUrlSync(true);
    });

    syncAllLiveUi();
    syncTransport();
    update(
      activeCompany !== "all" &&
        !linkHasCamera &&
        !initialRoute.live.outfall &&
        !initialRoute.live.reach
    );

    if (initialRoute.live.outfall) {
      map.focusOutfall(initialRoute.live.outfall, !linkHasCamera);
    }

    let syncScrubberFromRoute: ((syncUrl?: boolean) => void) | null = null;

    applyLiveRouteFn = (live) => {
      activeCompany =
        live.company !== "all" && stats.companies.some((c) => c.company === live.company)
          ? live.company
          : "all";
      activeReceptor = live.receptor;
      activeFaultReason = live.faultReason;
      activeVintageCohort = live.vintageCohort;
      activeColorMode = live.colorMode;
      revisionPeriod = live.revisionPeriod;
      activeStatuses = new Set(live.statuses);
      activeQuery = live.query;
      dryDayOnly = live.dryDayOnly;
      highSpillerOnly = live.highSpillerOnly;
      coastalScope.enabled = live.coastalScope.enabled;
      coastalScope.mode = live.coastalScope.mode;
      coastalScope.maxHours = live.coastalScope.maxHours;
      coastalScope.maxKm = live.coastalScope.maxKm;
      coastalScope.mouthMaxKm = live.coastalScope.mouthMaxKm;
      mapMode = live.mapMode;
      showRivers = live.showRivers;
      showPlumes = live.showPlumes;
      showPuffRings = live.showPuffRings;
      showProtectedWaters = live.showProtectedWaters;
      showTimelineRain = live.showTimelineRain;
      currentTracerMode = live.tracerMode;
      cumulativeMode = live.cumulative;
      clusterEnabled = live.clusterEnabled;
      clusterRadius = live.clusterRadius;
      clusterMaxZoom = live.clusterMaxZoom;
      pendingTimelineTs = live.timestamp;
      wantLongTimeline = live.longTimeline;
      if (setTimelineSpan) {
        const long = wantLongTimeline && (mapMode === "model" || longTimeline);
        void setTimelineSpan(long, pendingTimelineTs);
        pendingTimelineTs = undefined;
      }

      syncAllLiveUi();
      if (syncScrubberFromRoute) {
        syncScrubberFromRoute(false);
      } else {
        syncTransport();
      }
      void syncProtectedWatersLayer();
      void syncTimelineRainLayer();
      update(false);

      if (live.camera) {
        currentCamera = live.camera;
        map.setCamera(live.camera, false);
      }

      if (live.outfall) {
        pendingReachLid = null;
        map.focusOutfall(live.outfall, !live.camera);
      } else if (live.reach) {
        if (loadedRivers) {
          pendingReachLid = null;
          map.focusReach(live.reach, !live.camera);
        } else {
          pendingReachLid = live.reach;
          linkHasCamera = Boolean(live.camera);
        }
      } else {
        pendingReachLid = null;
        closeDrawer();
      }
    };

    if (pendingLiveRoute) {
      applyLiveRouteFn(pendingLiveRoute);
      pendingLiveRoute = null;
    }
    bootHydrating = false;

    // Load river network and transport timeline asynchronously (only once #live is opened)
    Promise.all([
      fetch("./data/river_network_impacted.geojson").then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch("./data/transport_timeline.json").then((r) => (r.ok ? r.json() : null)).catch(() => null),
    ]).then(([rivers, timeline]: [RiverNetworkGeoJSON | null, TransportTimeline | null]) => {
      if (rivers && timeline) {
        loadedRivers = rivers;
        loadedTimeline = timeline;
        riverMouthById.clear();
        for (const m of timeline.river_mouths ?? []) {
          if (m.basin_id) riverMouthById.set(m.basin_id, m);
          if (m.outlet_node_id) riverMouthById.set(m.outlet_node_id, m);
        }
        currentFrameIdx = resolveTimelineFrameIndex(timeline.timestamps, pendingTimelineTs);
        map.setTransportData(rivers, timeline, {
          ...effectiveModelLayers(),
          tracerMode: currentTracerMode,
          cumulative: cumulativeMode,
          frameIdx: currentFrameIdx,
        });
        if (pendingReachLid) {
          const lid = pendingReachLid;
          pendingReachLid = null;
          if (!selectedOutfallUid) {
            map.focusReach(lid, !linkHasCamera);
          }
        }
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

        const scrubber = document.getElementById("time-scrubber");
        const slider = document.getElementById("scrub-slider") as HTMLInputElement | null;
        const timeEl = document.getElementById("scrub-time");
        const freshnessEl = document.getElementById("scrub-freshness");
        const renderFreshness = () => {
          const stamps = loadedTimeline?.timestamps ?? [];
          if (!freshnessEl || stamps.length === 0) return;
          const endIso = stamps[stamps.length - 1];
          let label = `Model window to ${formatUkDateTime(endIso)} (${spanLabel(timelineHours(stamps))})`;
          // The timeline is built hourly from the polling ledger. Say so when it
          // trails the latest observation by more than its hourly rounding.
          const observedIso = loadedSummaryStats?.observed_at_utc;
          const lagH = observedIso
            ? (new Date(observedIso).getTime() - new Date(endIso).getTime()) / 3_600_000
            : 0;
          const lagging = lagH > TIMELINE_LAG_TOLERANCE_H;
          if (lagging) {
            label += ` · ${Math.round(lagH)} h behind latest observation`;
          }
          freshnessEl.textContent = label;
          freshnessEl.classList.toggle("is-lagging", lagging);
          freshnessEl.title = lagging
            ? `The model timeline ends at ${formatUkDateTime(endIso)}, but the latest monitor observation is ${formatUkDateTime(observedIso)}. Model estimates do not yet include discharges after the timeline end.`
            : "";
        };
        renderFreshness();
        const playBtn = document.getElementById("scrub-play");
        const speedSel = document.getElementById("scrub-speed") as HTMLSelectElement | null;
        let playTimer: number | null = null;

        if (scrubber && slider && timeEl) {
          scrubber.classList.remove("hidden");
          slider.max = String(Math.max(0, timeline.timestamps.length - 1));
          slider.value = String(currentFrameIdx);

          const renderTimelineRuler = (timestamps: string[]) => {
            const ticksEl = document.getElementById("timeline-ruler-ticks");
            if (!ticksEl || timestamps.length < 2) return;
            const total = timestamps.length - 1;
            const dateFmt = new Intl.DateTimeFormat("en-GB", {
              timeZone: "Europe/London",
              day: "numeric",
              month: "short",
            });
            const hourFmt = new Intl.DateTimeFormat("en-GB", {
              timeZone: "Europe/London",
              hour: "2-digit",
              hour12: false,
            });
            const frag = document.createDocumentFragment();
            // Label the hours only where they fit, and on a phone perhaps not every date.
            const dayPx = (ticksEl.clientWidth / total) * 24;
            if (dayPx === 0) return; // not on screen yet: the observer below draws it then
            const crowded = dayPx < 176;
            const dateStep = Math.ceil(56 / dayPx);
            let midnights = 0;
            timestamps.forEach((iso, idx) => {
              const dt = new Date(iso);
              const pct = (idx / total) * 100;
              const hh = Number(hourFmt.format(dt)) % 24;
              const isEdge = idx === 0 || idx === total;
              const isMajor = hh === 0;
              const isMedium = !isMajor && hh % 6 === 0;
              if (crowded && !isMajor && !isMedium) return;
              const dated = isMajor && midnights++ % dateStep === 0;

              const tick = document.createElement("span");
              tick.className = `ruler-tick ${
                isMajor ? "ruler-tick--major" : isMedium ? "ruler-tick--medium" : "ruler-tick--minor"
              }`;
              tick.style.left = `${pct}%`;
              frag.appendChild(tick);

              if (crowded ? dated : isMajor || isMedium || isEdge) {
                // Skip cramped edge label if a midnight tick is within 4 hours
                if (isEdge && !isMajor && !isMedium) return;
                const lbl = document.createElement("span");
                const edgeCls =
                  pct < 5 ? " ruler-label--edge-start" : pct > 95 ? " ruler-label--edge-end" : "";
                lbl.className = `ruler-label ${isMajor ? "ruler-label--major" : "ruler-label--medium"}${edgeCls}`;
                lbl.style.left = `${pct}%`;
                lbl.textContent = isMajor ? dateFmt.format(dt) : `${String(hh).padStart(2, "0")}:00`;
                frag.appendChild(lbl);
              }
            });
            ticksEl.innerHTML = "";
            ticksEl.appendChild(frag);
          };
          const rulerEl = document.getElementById("timeline-ruler-ticks");
          if (rulerEl) {
            new ResizeObserver(() =>
              renderTimelineRuler((loadedTimeline ?? timeline).timestamps)
            ).observe(rulerEl);
          }

          const stamps = () => (loadedTimeline ?? timeline).timestamps;
          const syncScrubber = (syncUrl = false, immediateUrl = false) => {
            slider.value = String(currentFrameIdx);
            const tsText =
              currentTracerMode === "annual_2025"
                ? "2025 full year"
                : formatUkDateTime(stamps()[currentFrameIdx]);
            timeEl.textContent = tsText;
            slider.setAttribute("aria-valuetext", tsText);
            map.setTransportState({
              ...effectiveModelLayers(),
              tracerMode: currentTracerMode,
              cumulative: cumulativeMode,
              frameIdx: currentFrameIdx,
            });
            if (syncUrl) {
              scheduleUrlSync(immediateUrl);
            }
          };
          syncScrubberFromRoute = (syncUrl = false) => syncScrubber(syncUrl, false);

          const stopPlay = (syncAfterStop = false) => {
            const wasPlaying = playTimer !== null;
            if (playTimer !== null) {
              window.clearInterval(playTimer);
              playTimer = null;
            }
            if (playBtn) {
              playBtn.textContent = "Play";
              playBtn.setAttribute("aria-pressed", "false");
            }
            if (wasPlaying && syncAfterStop) {
              scheduleUrlSync(true);
            }
          };

          playBtn?.addEventListener("click", () => {
            if (playTimer !== null) {
              stopPlay(true);
              return;
            }
            if (currentTracerMode === "annual_2025") {
              currentTracerMode = "persistent";
              syncTracerUi();
            }
            playBtn.textContent = "Pause";
            playBtn.setAttribute("aria-pressed", "true");
            const ms = Number(speedSel?.value ?? 180);
            playTimer = window.setInterval(() => {
              currentFrameIdx = (currentFrameIdx + 1) % stamps().length;
              syncScrubber(false);
            }, ms);
          });

          speedSel?.addEventListener("change", () => {
            if (playTimer !== null) {
              stopPlay(false);
              playBtn?.click();
            }
          });

          slider.addEventListener("input", () => {
            stopPlay(false);
            currentFrameIdx = Number(slider.value);
            syncScrubber(true, false);
          });

          document.getElementById("scrub-prev")?.addEventListener("click", () => {
            stopPlay(false);
            currentFrameIdx = Math.max(0, currentFrameIdx - 1);
            syncScrubber(true, true);
          });
          document.getElementById("scrub-next")?.addEventListener("click", () => {
            stopPlay(false);
            currentFrameIdx = Math.min(stamps().length - 1, currentFrameIdx + 1);
            syncScrubber(true, true);
          });

          const tracerSelect = document.getElementById("tracer-mode") as HTMLSelectElement | null;
          tracerSelect?.addEventListener("change", () => {
            currentTracerMode = tracerSelect.value as TracerMode;
            if (currentTracerMode === "annual_2025") stopPlay(false);
            syncTracerUi();
            syncScrubber(true, true);
          });

          const cumulativeBox = document.getElementById("toggle-cumulative") as HTMLInputElement | null;
          cumulativeBox?.addEventListener("change", () => {
            cumulativeMode = cumulativeBox.checked;
            syncScrubber(true, true);
          });

          // Earlier hours: a second set of files, fetched the first time they are asked for.
          const spanSel = document.getElementById("scrub-span") as HTMLSelectElement | null;
          const latestIso = timeline.timestamps[timeline.timestamps.length - 1];
          const earliestIso = timeline.earlier_from;
          const longOption = spanSel?.querySelector<HTMLOptionElement>('option[value="long"]');
          if (spanSel && longOption && earliestIso) {
            longOption.textContent = longOptionLabel(earliestIso, latestIso);
            spanSel.hidden = false;
          }
          let earlierHours: EarlierHours | null = null;
          let earlierRequest: Promise<EarlierHours | null> | null = null;
          let spanRequest = 0;

          const showSpan = (long: boolean, at?: string): boolean => {
            const shown = long && earlierHours ? earlierHours.timeline : timeline;
            const idx = resolveTimelineFrameIndex(shown.timestamps, at);
            const joined = map.setTimeline(
              shown,
              long,
              { ...effectiveModelLayers(), tracerMode: currentTracerMode, cumulative: cumulativeMode, frameIdx: idx },
              long ? earlierHours?.field : null
            );
            if (!joined) return false;
            if (long && earlierHours) earlierHours.field = null; // joined once, then kept by the map
            longTimeline = long;
            loadedTimeline = shown;
            currentFrameIdx = idx;
            slider.max = String(timelineHours(shown.timestamps));
            renderTimelineRuler(shown.timestamps);
            renderFreshness();
            const reach = loadedRivers?.features.find((f) => f.properties.lid === selectedReachLid);
            if (reach) renderReachDrawer(reach.properties);
            return true;
          };

          setTimelineSpan = async (long, at) => {
            const request = ++spanRequest;
            // A link can also name an hour that only the longer timeline has.
            const older = at !== undefined && Date.parse(at) < Date.parse(timeline.timestamps[0]);
            const want = (long || older) && Boolean(earliestIso);
            const startIdx = currentFrameIdx;
            stopPlay(false);
            if (spanSel) spanSel.value = want ? "long" : "recent";
            if (want && !earlierHours) {
              if (freshnessEl) {
                freshnessEl.textContent = timeline.earlier_mb
                  ? `Loading earlier hours (${Math.ceil(timeline.earlier_mb)} MB)`
                  : "Loading earlier hours";
              }
              earlierRequest ??= loadEarlierHours(timeline);
              const [loaded] = await Promise.all([earlierRequest, map.plumeFieldReady()]);
              earlierHours = loaded;
              if (!loaded) earlierRequest = null; // try again next time they are asked for
              if (request !== spanRequest) return; // the reader has chosen again since
              // Keep the hour of a reader who moved the slider while these loaded.
              if (currentFrameIdx !== startIdx) at = stamps()[currentFrameIdx];
            }
            const shown = want && earlierHours !== null && showSpan(true, at);
            if (!shown) showSpan(false, at);
            if (spanSel) spanSel.value = longTimeline ? "long" : "recent";
            syncTracerUi();
            syncScrubber(false);
            void syncTimelineRainLayer();
            if (want && !shown && freshnessEl) {
              freshnessEl.textContent =
                "Earlier hours could not be loaded. Reload the page to try again.";
            }
          };
          spanSel?.addEventListener("change", () => {
            const long = spanSel.value === "long";
            wantLongTimeline = long;
            // Keep the hour on screen when both timelines have it.
            const at = stamps()[currentFrameIdx];
            void setTimelineSpan?.(long, long || timeline.timestamps.includes(at) ? at : undefined).then(
              () => scheduleUrlSync(true)
            );
          });

          syncTracerUi();
          syncScrubber(false);
          const asked = pendingTimelineTs;
          pendingTimelineTs = undefined;
          const long = wantLongTimeline && mapMode === "model";
          if (long || asked) {
            void setTimelineSpan(long, asked).then(() => scheduleUrlSync(true));
          }
        }
      }
    });
        if (activeColorMode !== "revised") drawMapLegend();
        const consumePending = () => {
          // The map measures zero while its page is hidden, and then cannot fit bounds.
          map.resize();
          if (pendingOpenLiveOpts) {
            const opts = pendingOpenLiveOpts;
            pendingOpenLiveOpts = null;
            if (opts.company) {
              setCompany(opts.company);
              setLiveSubtabFn?.("companies");
            } else if (opts.receptor) {
              activeReceptor = opts.receptor;
              receptorSelect.value = opts.receptor;
              update(false);
            } else if (opts.query) {
              activeQuery = opts.query;
              if (nameFilterInput) nameFilterInput.value = opts.query;
              update(false);
            }
            if (opts.locate) {
              document.getElementById("locate-me-btn")?.click();
            }
            if (opts.nearby) {
              showNearbyFor(opts.nearby.lat, opts.nearby.lon, opts.nearby.label, 12);
            }
          }
          if (pendingInspectUid) {
            const uid = pendingInspectUid;
            pendingInspectUid = null;
            resetAllFiltersFn?.();
            selectedOutfallUid = uid;
            selectedReachLid = null;
            scheduleUrlSync(true);
            requestAnimationFrame(() => {
              map.resize();
              map.focusOutfall(uid);
            });
          }
          if (pendingNotableEvent) {
            const ev = pendingNotableEvent;
            pendingNotableEvent = null;
            jumpToNotableEventFn?.(ev);
          }
        };
        consumeLivePendingFn = consumePending;
        consumePending();
      } catch (err) {
        bootHydrating = false;
        liveMapLoadPromise = null;
        console.error("Failed to load live bundles:", err);
        if (loadingOverlay) {
          loadingOverlay.innerHTML = `<div class="map-overlay-card">Unable to load live UK outfall telemetry. Please refresh or check <code>data/uk_outfalls.geojson</code>.</div>`;
        }
      }
    })();
    return liveMapLoadPromise;
  };
  ensureLiveMapFn = ensureLiveMapLoaded;

  jumpToNotableEventFn = (ev) => {
    activateTab("live", false);
    if (resetAllFiltersFn) resetAllFiltersFn();
    if (ev.timestamp_utc && loadedTimeline?.timestamps?.length) {
      const idx = resolveTimelineFrameIndex(loadedTimeline.timestamps, ev.timestamp_utc);
      currentFrameIdx = idx;
      const slider = document.getElementById("scrub-slider") as HTMLInputElement | null;
      if (slider) {
        slider.value = String(idx);
        slider.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }
    requestAnimationFrame(() => {
      mapInstance?.resize();
      if (ev.asset_uid) {
        mapInstance?.focusOutfall(ev.asset_uid, true);
      } else {
        mapInstance?.flyToPoint(ev.lon, ev.lat, 8.5);
      }
      document.getElementById("map")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  };

  // Boot: load lightweight Overview metadata (~109 KB) first; defer 34 MB map until needed.
  activateTab(initialRoute.tab, false);
  if (initialRoute.tab === "methods" && initialRoute.methods.section) {
    scrollToMethodAnchor(initialRoute.methods.section);
  }
  await ensureOverviewData();
}

function renderWWTWForensics(
  data: WWTWForensicsBundle,
  onInspectOutfall: (uid: string) => void
): void {
  const root = document.getElementById("wwtw-forensics-content");
  if (!root) return;

  const nat = data.national_dwf_summary;
  const bf = data.budds_farm_audit;
  const sondes = data.solent_sonde_wq.stations;
  const natSondes = data.national_sonde_summary;
  const bf2025Hours = bf.permits.reduce((acc, p) => acc + (p.hours_2025 ?? 0), 0);
  const nh3Winter = bf.efficacy_and_toxicity.crude_nh3_winter_solent;
  const roTn = bf.efficacy_and_toxicity.ro_concentrate_tn;
  const eastneyEmma = bf.emma_audit.eastney;
  const havantEmma = bf.emma_audit.havant;

  root.innerHTML = `
    <div class="chart-card">
      <h2 style="margin:0 0 0.25rem">EA discharge permits, Budds Farm WwTW audit, and Solent water-quality sondes</h2>
      <p class="muted-inline" style="margin:0 0 0.75rem">
        Scope: UK EA Consented Discharges (${nat.total_consents_loaded.toLocaleString()} permits), Budds Farm system (2023&ndash;2025), and ${sondes.length} EA Hydrology continuous sondes &middot; Built ${escapeHtml(formatUkDateTime(data.generated_at_utc))}
      </p>
      <div class="kpi-row">
        <div class="kpi-card">
          <div class="kpi-label">UK monitors with DWF permit ${explainBtn("dwf_consent")}</div>
          <div class="kpi-val">${nat.assets_with_dwf_consent.toLocaleString()}</div>
          <div class="kpi-sub">${tierTag("Reported")} of ${nat.assets_with_consent_match.toLocaleString()} EA consent matches</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Budds Farm system 2025 spill hours</div>
          <div class="kpi-val">${bf2025Hours.toLocaleString(undefined, { maximumFractionDigits: 1 })} h</div>
          <div class="kpi-sub">${tierTag("Reported")} across ${bf.permits.length} permitted outfalls</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Solent EA continuous WQ sondes</div>
          <div class="kpi-val">${sondes.length}</div>
          <div class="kpi-sub">${tierTag("Observed")} Langstone &amp; Chichester Harbours</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Budds Farm crude NH<sub>3</sub>-N vs marine EQS ${explainBtn("unionized_ammonia_eqs")}</div>
          <div class="kpi-val">${nh3Winter.eqs_ratio.toFixed(1)}&times;</div>
          <div class="kpi-sub">${tierTag("Derived")} ${nh3Winter.nh3_n_mg_l.toFixed(3)} mg/L vs ${nh3Winter.eqs_mg_l} mg/L EQS (10 &deg;C, pH 8.1)</div>
        </div>
      </div>
    </div>

    <div class="chart-card">
      <h3 style="margin:0 0 0.25rem">Budds Farm &amp; Eastney system permits and annual returns (2023&ndash;2025)</h3>
      <p class="muted-inline" style="margin:0 0 0.65rem">
        ${tierTag("Reported")} Source: EA annual returns (2024&ndash;2025), EA Consented Discharges register, and SOSCA 2023 primary tables.
      </p>
      <div id="wwtw-bf-permits-table"></div>
    </div>

    <div class="chart-card">
      <h3 style="margin:0 0 0.25rem">Langstone &amp; Chichester Harbours continuous water-quality sondes</h3>
      <p class="muted-inline" style="margin:0 0 0.65rem">
        ${tierTag("Observed")} / ${tierTag("Derived")} Source: Environment Agency Hydrology API continuous sondes within 15 km of Budds Farm.
      </p>
      <div id="wwtw-solent-sondes-table"></div>
    </div>

    ${
      natSondes && natSondes.top_stations.length > 0
        ? `<div class="chart-card">
      <h3 style="margin:0 0 0.25rem">
        ${natSondes.stations_exceeding_ref_eqs} of ${natSondes.stations_synced.toLocaleString()} national EA ammonium sondes exceeded the reference NH<sub>3</sub>-N threshold
      </h3>
      <p class="muted-inline" style="margin:0 0 0.65rem">
        ${tierTag("Observed")} / ${tierTag("Derived")}
        Top ${natSondes.top_stations.length} stations by peak ammonium (mg/L) across ${natSondes.stations_synced.toLocaleString()} synced England sondes (latest 50 readings per station). Screening uses freshwater reference conditions (10 &deg;C, pH 7.8, 0 PSU). ${explainBtn("national_ammonium_sondes")}
      </p>
      <div id="wwtw-national-sondes-table"></div>
    </div>`
        : ""
    }

    <div class="chart-card">
      <h3 style="margin:0 0 0.25rem">Top 15 UK high-spilling monitors with EA Dry Weather Flow permits</h3>
      <p class="muted-inline" style="margin:0 0 0.65rem">
        ${tierTag("Reported")} Ranked by latest annual return spill hours (h). Select a row to inspect on the map.
      </p>
      <div id="wwtw-top-dwf-table"></div>
    </div>

    <div class="chart-card model-audit-card">
      <h3 style="margin:0 0 0.25rem">
        ${tierTag("Modelled")} Budds Farm EMMA mass-balance, efficacy, and RO concentrate screening
      </h3>
      <p class="muted-inline" style="margin:0 0 0.65rem">
        Exact two-component End-Member Mixing Analysis (EMMA) with 3,000-draw Monte Carlo uncertainty on SOSCA 2023 Total Nitrogen grab samples (12 Jan &amp; 27 Jun 2023).
      </p>
      <ul>
        <li>
          <strong>Eastney EMMA audit ${explainBtn("emma_wastewater_fraction")}:</strong>
          Exact mixing yields <code>${escapeHtml(eastneyEmma.physical_consistency_flag)}</code>
          (<code>${eastneyEmma.q_spill_point_m3?.toLocaleString() ?? "&mdash;"} m&sup3;</code>), demonstrating that reactive Total Nitrogen first-flush scour and single morning grab samples cannot recover Eastney&rsquo;s spill volume; conservative tracers (chloride, conductivity) via EIR are required.
        </li>
        <li>
          <strong>Havant EMMA envelope:</strong>
          Point wastewater share <code>${havantEmma.f_ww_point_pct?.toFixed(1) ?? "&mdash;"}%</code>
          (90% Monte Carlo interval: <code>${havantEmma.f_ww_p05_pct?.toFixed(1) ?? "&mdash;"}%&ndash;${havantEmma.f_ww_p95_pct?.toFixed(1) ?? "&mdash;"}%</code>);
          storm-day spill volume <code>${havantEmma.q_spill_p50_m3?.toLocaleString() ?? "&mdash;"} m&sup3;</code>
          (p05&ndash;p95: <code>${havantEmma.q_spill_p05_m3?.toLocaleString() ?? "&mdash;"}&ndash;${havantEmma.q_spill_p95_m3?.toLocaleString() ?? "&mdash;"} m&sup3;</code>), confounded by unmeasured tanker imports.
        </li>
        <li>
          <strong>Wet-weather TN removal efficacy ${explainBtn("wwtw_treatment_efficacy")}:</strong>
          Eastney fell from <code>${bf.efficacy_and_toxicity.eastney.records[0]?.efficacy_pct.toFixed(1) ?? "&mdash;"}%</code> (dry) to <code>${bf.efficacy_and_toxicity.eastney.records[1]?.efficacy_pct.toFixed(1) ?? "&mdash;"}%</code> (storm);
          Havant fell from <code>${bf.efficacy_and_toxicity.havant.records[0]?.efficacy_pct.toFixed(1) ?? "&mdash;"}%</code> to <code>${bf.efficacy_and_toxicity.havant.records[1]?.efficacy_pct.toFixed(1) ?? "&mdash;"}%</code>, with no UV disinfection installed.
        </li>
        <li>
          <strong>Havant Thicket RO concentrate screening ${explainBtn("ro_concentrate_factor")}:</strong>
          At 75% permeate recovery (60 of 80 Ml/d) and 95% rejection, <code>${roTn.c_feed.toFixed(2)} mg/L</code> Final Effluent TN concentrates <code>${roTn.concentration_factor.toFixed(2)}&times;</code> to <code>${roTn.c_concentrate.toFixed(2)} mg/L</code> in the 20 Ml/d Solent Long Sea Outfall return.
        </li>
      </ul>
    </div>
  `;

  renderSortableTable(document.getElementById("wwtw-bf-permits-table")!, {
    rows: bf.permits,
    initialSort: { key: "hours_2025", dir: "desc" },
    columns: [
      {
        key: "site_name",
        label: "Site name",
        sortValue: (r) => r.site_name ?? "",
        render: (r) => escapeHtml(r.site_name ?? r.asset_uid),
      },
      {
        key: "ea_permit_id",
        label: "Permit",
        sortValue: (r) => r.ea_permit_id ?? "",
        render: (r) => `<code>${escapeHtml(r.ea_permit_id ?? "—")}</code>`,
      },
      {
        key: "dwf_consent_m3d",
        label: "DWF permit (m³/d)",
        align: "right",
        sortValue: (r) => r.dwf_consent_m3d ?? -1,
        render: (r) => (r.dwf_consent_m3d !== null ? r.dwf_consent_m3d.toLocaleString() : "&mdash;"),
      },
      {
        key: "fft_consent_ls",
        label: "FFT limit (L/s)",
        align: "right",
        sortValue: (r) => r.fft_consent_ls ?? -1,
        render: (r) => (r.fft_consent_ls !== null ? r.fft_consent_ls.toLocaleString() : "&mdash;"),
      },
      {
        key: "hours_2024",
        label: "2024 hours (h)",
        align: "right",
        sortValue: (r) => r.hours_2024 ?? -1,
        render: (r) => (r.hours_2024 !== null ? r.hours_2024.toLocaleString() : "&mdash;"),
      },
      {
        key: "spills_2025",
        label: "2025 spills",
        align: "right",
        sortValue: (r) => r.spills_2025 ?? -1,
        render: (r) => (r.spills_2025 !== null ? r.spills_2025.toLocaleString() : "&mdash;"),
      },
      {
        key: "hours_2025",
        label: "2025 hours (h)",
        align: "right",
        sortValue: (r) => r.hours_2025 ?? -1,
        render: (r) => (r.hours_2025 !== null ? r.hours_2025.toLocaleString() : "&mdash;"),
      },
    ],
  });

  renderSortableTable(document.getElementById("wwtw-solent-sondes-table")!, {
    rows: sondes,
    initialSort: { key: "ammonium_max_mg_l", dir: "desc" },
    columns: [
      {
        key: "label",
        label: "EA sonde station",
        sortValue: (s) => s.label,
        render: (s) => `${escapeHtml(s.label)} <span class="muted-inline">(${escapeHtml(s.station_id)})</span>`,
      },
      {
        key: "latest_timestamp_utc",
        label: "Latest reading",
        sortValue: (s) => s.latest_timestamp_utc ?? "",
        render: (s) => (s.latest_timestamp_utc ? escapeHtml(formatUkDateTime(s.latest_timestamp_utc)) : "&mdash;"),
      },
      {
        key: "ammonium_max_mg_l",
        label: "Peak ammonium (mg/L)",
        align: "right",
        sortValue: (s) => s.ammonium_max_mg_l ?? -1,
        render: (s) => (s.ammonium_max_mg_l !== null ? s.ammonium_max_mg_l.toFixed(3) : "&mdash;"),
      },
      {
        key: "peak_nh3_n_mg_l",
        label: "Derived NH3-N (mg/L)",
        align: "right",
        explainKey: "unionized_ammonia_eqs",
        sortValue: (s) => s.peak_nh3_n_mg_l ?? -1,
        render: (s) =>
          s.peak_nh3_n_mg_l !== null
            ? `${s.peak_nh3_n_mg_l.toFixed(4)}${s.peak_nh3_eqs_ratio !== null ? ` <span class="muted-inline">(${s.peak_nh3_eqs_ratio.toFixed(1)}&times; EQS)</span>` : ""}`
            : "&mdash;",
      },
      {
        key: "conductivity_median_us_cm",
        label: "Median cond. (µS/cm)",
        align: "right",
        sortValue: (s) => s.conductivity_median_us_cm ?? -1,
        render: (s) => (s.conductivity_median_us_cm !== null ? s.conductivity_median_us_cm.toLocaleString() : "&mdash;"),
      },
      {
        key: "do_min_mg_l",
        label: "Min DO (mg/L)",
        align: "right",
        sortValue: (s) => s.do_min_mg_l ?? 999,
        render: (s) => (s.do_min_mg_l !== null ? s.do_min_mg_l.toFixed(2) : "&mdash;"),
      },
    ],
  });

  const natSondesEl = document.getElementById("wwtw-national-sondes-table");
  if (natSondes && natSondesEl && natSondes.top_stations.length > 0) {
    renderSortableTable(natSondesEl, {
      rows: natSondes.top_stations,
      initialSort: { key: "ammonium_max_mg_l", dir: "desc" },
      columns: [
        {
          key: "station_id",
          label: "EA sonde station ID",
          sortValue: (s) => s.station_id,
          render: (s) => `<code>${escapeHtml(s.station_id)}</code>`,
        },
        {
          key: "n_readings",
          label: "Readings (n)",
          align: "right",
          sortValue: (s) => s.n_readings,
          render: (s) => s.n_readings.toLocaleString(),
        },
        {
          key: "ammonium_max_mg_l",
          label: "Peak ammonium (mg/L)",
          align: "right",
          sortValue: (s) => s.ammonium_max_mg_l,
          render: (s) => s.ammonium_max_mg_l.toFixed(3),
        },
        {
          key: "derived_freshwater_nh3_n_mg_l",
          label: "Ref. NH3-N (mg/L)",
          align: "right",
          explainKey: "national_ammonium_sondes",
          sortValue: (s) => s.derived_freshwater_nh3_n_mg_l,
          render: (s) => s.derived_freshwater_nh3_n_mg_l.toFixed(4),
        },
        {
          key: "eqs_ratio",
          label: "Ref. threshold ratio (×)",
          align: "right",
          sortValue: (s) => s.eqs_ratio,
          render: (s) => `${s.eqs_ratio.toFixed(2)}&times;`,
        },
      ],
    });
  }

  renderSortableTable(document.getElementById("wwtw-top-dwf-table")!, {
    rows: nat.top_dwf_spillers_2025,
    initialSort: { key: "ea_latest_hours", dir: "desc" },
    columns: [
      {
        key: "site_name",
        label: "Monitor",
        sortValue: (r) => r.site_name ?? "",
        render: (r) =>
          `<button type="button" class="popover-link wwtw-outfall-jump" data-uid="${escapeHtml(r.asset_uid)}">${escapeHtml(r.site_name ?? r.asset_uid)}</button>`,
      },
      {
        key: "company",
        label: "Water company",
        sortValue: (r) => COMPANY_LABELS[r.company] ?? r.company,
        render: (r) => escapeHtml(COMPANY_LABELS[r.company] ?? r.company),
      },
      {
        key: "ea_permit_id",
        label: "Permit",
        sortValue: (r) => r.ea_permit_id ?? "",
        render: (r) => `<code>${escapeHtml(r.ea_permit_id ?? "—")}</code>`,
      },
      {
        key: "dwf_consent_m3d",
        label: "DWF permit (m³/d)",
        align: "right",
        sortValue: (r) => r.dwf_consent_m3d ?? -1,
        render: (r) => (r.dwf_consent_m3d !== null ? r.dwf_consent_m3d.toLocaleString() : "&mdash;"),
      },
      {
        key: "ea_latest_spills",
        label: "Latest spills",
        align: "right",
        sortValue: (r) => r.ea_latest_spills ?? -1,
        render: (r) => (r.ea_latest_spills !== null ? r.ea_latest_spills.toLocaleString() : "&mdash;"),
      },
      {
        key: "ea_latest_hours",
        label: "Latest hours (h)",
        align: "right",
        sortValue: (r) => r.ea_latest_hours ?? -1,
        render: (r) => (r.ea_latest_hours !== null ? r.ea_latest_hours.toLocaleString() : "&mdash;"),
      },
    ],
  });

  root.querySelectorAll<HTMLButtonElement>(".wwtw-outfall-jump").forEach((btn) => {
    btn.addEventListener("click", () => {
      const uid = btn.dataset.uid;
      if (uid) onInspectOutfall(uid);
    });
  });
}

boot();
