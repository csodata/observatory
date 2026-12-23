import { countCell, countPhrase, workingCell } from "./annualCounts";
import { barChartForDownload, mountBarChart, type BarChartOptions } from "./charts";
import { COMPARE_MAX, compareHash, readCompareList, toggleCompare } from "./compare";
import { limitsCardHtml, rainNoteHtml, ukRainDiff } from "./context";
import {
  copyCitation,
  downloadEntitySummaryCardPng,
  downloadOutfallsCsv,
  downloadSvgChartAsPng,
} from "./exportUtils";
import { COMPANY_LABELS, STATUS_META, escapeHtml, formatRelativeAge, formatUkDateTime, tierTag } from "./format";
import { explainBtn } from "./popover";
import { ensureRiverHours, mountRiverHours } from "./riverHours";
import { renderSortableTable } from "./table";
import type {
  EntityIndexBundle,
  EntityKind,
  EntitySummary,
  OutfallFeature,
  OutfallGeoJSON,
  UkAnnualRainfallYear,
} from "./types";
import {
  renderUpstreamTable,
  upstreamCardHtml,
  upstreamLineHtml,
  upstreamOfRiver,
  upstreamOfWater,
  wireUpstreamLinks,
  type UpstreamIndex,
  type UpstreamKind,
  type UpstreamRow,
} from "./upstream";

export interface PlacesViewState {
  kind: EntityKind;
  slug?: string;
  norm: "per_monitor" | "totals";
}

const KIND_LABELS: Record<EntityKind, string> = {
  constituency: "Constituencies",
  beach: "Beaches",
  shellfish: "Shellfish waters",
  river: "Rivers",
  aonb: "AONBs",
  senedd: "Senedd",
};

const KIND_SINGULAR: Record<EntityKind, string> = {
  constituency: "Westminster constituency",
  beach: "Designated bathing water",
  shellfish: "Shellfish water",
  river: "River catchment",
  aonb: "AONB / National Landscape",
  senedd: "Welsh Senedd constituency",
};

const kindLabel = (e: EntitySummary): string =>
  e.designated === false ? "Bathing water, not designated" : KIND_SINGULAR[e.kind];

/** Smallest monitor count for an area to enter the default per-monitor ranking. */
/** For rivers, keep in step with RIVER_PAGE_MIN_MONITORS in entity_index.py. */
const RANK_MIN_MONITORS: Partial<Record<EntityKind, number>> = {
  constituency: 5,
  senedd: 5,
  aonb: 5,
  river: 3,
};

function matchOutfallsForEntity(
  entity: EntitySummary,
  outfalls: OutfallGeoJSON | null
): OutfallFeature[] {
  if (!outfalls) return [];
  const target = entity.name.trim().toLowerCase();
  return outfalls.features.filter((f) => {
    const p = f.properties;
    if (entity.kind === "constituency") return (p.co ?? "").trim().toLowerCase() === target;
    if (entity.kind === "senedd") return (p.scn ?? "").trim().toLowerCase() === target;
    // Designated-water fields can list several waters ("A; B").
    const inList = (v: string | undefined | null) =>
      (v ?? "").split(";").some((n) => n.trim().toLowerCase() === target);
    if (entity.kind === "beach") return inList(p.bw);
    if (entity.kind === "shellfish") return inList(p.sf);
    if (entity.kind === "river") return (p.rn ?? "").trim().toLowerCase() === target;
    if (entity.kind === "aonb") {
      return (p.ao ?? []).some((a) => a.trim().toLowerCase() === target);
    }
    return false;
  });
}

/** Place pages that say what is upstream, and how. */
const UPSTREAM_KIND: Partial<Record<EntityKind, UpstreamKind>> = {
  river: "river",
  beach: "water",
  shellfish: "water",
};

/** Plain current-status summary that leads a place page (T1.1, T1.2). */
function renderPlaceNow(e: EntitySummary, observedAtIso: string | null, upstreamHtml = ""): string {
  const n = e.assets;
  const monitors = (k: number) => `${k.toLocaleString()} ${k === 1 ? "monitor" : "monitors"}`;
  // Monitors with no data say nothing about whether they are discharging.
  const known = n - e.offline;
  const none =
    known === n
      ? `None of ${monitors(n)} discharging`
      : known > 1
        ? `None of the ${monitors(known)} with data discharging`
        : known === 1
          ? "The 1 monitor with data is not discharging"
          : `No data from any of its ${monitors(n)}`;
  const tone =
    e.discharging > 0
      ? "discharging"
      : e.recent_48h > 0
        ? "recent_48h"
        : known > 0
          ? "not_discharging"
          : "offline";
  const lead =
    n === 1
      ? e.discharging > 0
        ? "Its one monitor is discharging"
        : e.recent_48h > 0
          ? "Its one monitor stopped discharging in the last 48 h"
          : e.offline > 0
            ? "No data from its one monitor"
            : "Its one monitor is not discharging"
      : e.discharging > 0
      ? `${e.discharging.toLocaleString()} of ${monitors(n)} discharging`
      : e.recent_48h > 0
        ? `${none}; ${e.recent_48h.toLocaleString()} stopped in the last 48 h`
        : none;
  const parts: string[] = [];
  if (n > 1 && e.discharging > 0 && e.recent_48h > 0) {
    parts.push(`${e.recent_48h.toLocaleString()} more stopped in the last 48 h.`);
  }
  if (n > 1 && e.offline > 0) {
    parts.push(`${e.offline.toLocaleString()} offline / no data, status unknown.`);
  }
  if (e.discharging < n) {
    parts.push("Not discharging does not mean the water is safe.");
  }
  // Only waters on an official list have a grade, or monitors linked by distance.
  const byDistance = e.kind === "beach" && Boolean(e.classification);
  if (byDistance) {
    parts.push(
      "Counts monitors whose records name this water, and some within 2 km whose records name no designated bathing water. Monitors upstream are not counted."
    );
  } else if (e.kind === "beach") {
    parts.push("Counts monitors whose records name this water. Monitors upstream are not counted.");
  } else if (e.kind === "shellfish") {
    parts.push("Counts monitors that discharge directly to this water, not those upstream.");
  }
  const when = observedAtIso
    ? `<span class="place-now-when">${tierTag("Observed")} At the latest observation, ${escapeHtml(formatUkDateTime(observedAtIso))} (${escapeHtml(formatRelativeAge(observedAtIso))}).</span>`
    : "";
  return `<section class="drawer-now drawer-now-${tone} place-now" aria-label="Right now">
      <p class="drawer-now-lead">${escapeHtml(lead)}</p>
      <p class="drawer-now-sub">${escapeHtml(parts.join(" "))}${byDistance ? ` ${explainBtn("flag_coastal")}` : ""}</p>
      ${upstreamHtml ? `<p class="drawer-now-sub upstream-line">${upstreamHtml}</p>` : ""}
      ${when ? `<p class="drawer-now-sub">${when}</p>` : ""}
    </section>`;
}

export function renderPlacesView(opts: {
  root: HTMLElement;
  bundle: EntityIndexBundle;
  outfalls: OutfallGeoJSON | null;
  outfallsStatus?: "ready" | "loading" | "failed";
  /** Null when river_paths.json failed to load, undefined while it is loading. */
  upstreamIndex?: UpstreamIndex | null;
  /** Time of the latest poll, for the "Right now" block. Read at render time. */
  getObservedAtIso?: () => string | null;
  getRainfall?: () => UkAnnualRainfallYear[] | undefined;
  state: PlacesViewState;
  onChange: (next: PlacesViewState) => void;
  onShowOnMap: (entity: EntitySummary) => void;
  onInspectOutfall: (uid: string) => void;
}): void {
  const { root, bundle, outfalls, onChange, onShowOnMap, onInspectOutfall } = opts;
  const outfallsStatus = opts.outfallsStatus ?? (outfalls ? "ready" : "loading");
  let state: PlacesViewState = { ...opts.state };
  let searchQuery = "";
  let showSuperseded = false;
  let showSmall = false;

  // Area types with no entries are hidden rather than shown as "(0)".
  const kinds: EntityKind[] = (
    ["constituency", "beach", "shellfish", "river", "aonb", "senedd"] as EntityKind[]
  ).filter((k) => (bundle.counts[k] ?? 0) > 0 || k === state.kind);

  // Older links used ONS slugs such as "forest-of-dean-co-const"; names are now
  // published without that suffix.
  const findBySlug = (list: EntitySummary[], slug: string): EntitySummary | null =>
    list.find((e) => e.slug === slug) ??
    list.find((e) => e.slug === slug.replace(/-(co|boro)-const$/, "")) ??
    // Bathing waters had pages under the older names that records use.
    list.find((e) =>
      e.other_names?.some((n) => n.toLowerCase().replace(/[^a-z0-9]+/g, "-") === slug)
    ) ??
    null;

  const latestYearOverall = Math.max(
    0,
    ...Object.values(bundle.entities).flatMap((l) => l.map((e) => e.latest_year ?? 0))
  );

  const render = () => {
    const list = bundle.entities[state.kind] ?? [];
    const selected = state.slug ? findBySlug(list, state.slug) : null;

    const kindPillsHtml = kinds
      .map((k) => {
        const cnt = bundle.counts[k] ?? 0;
        const active = state.kind === k;
        return `<button type="button" class="seg-btn${active ? " active" : ""}" role="radio" aria-checked="${active}" data-ekind="${k}">${escapeHtml(KIND_LABELS[k])} (${cnt.toLocaleString()})</button>`;
      })
      .join("");

    if (selected) {
      const entityOutfalls = matchOutfallsForEntity(selected, outfalls);
      const upstreamKind = UPSTREAM_KIND[selected.kind];
      let upstreamRows: UpstreamRow[] = [];
      let upstreamHtml = "";
      if (upstreamKind) {
        if (outfalls && opts.upstreamIndex) {
          upstreamRows =
            upstreamKind === "river"
              ? upstreamOfRiver(opts.upstreamIndex, outfalls, selected.name)
              : upstreamOfWater(opts.upstreamIndex, outfalls, entityOutfalls);
          upstreamHtml = upstreamLineHtml(upstreamKind, upstreamRows);
        } else {
          upstreamHtml =
            outfallsStatus === "failed" || opts.upstreamIndex === null
              ? "Upstream could not be loaded. Refresh to try again."
              : "Upstream: loading&hellip;";
        }
      }
      const isPerMon = state.norm === "per_monitor";
      const externalLinksHtml =
        selected.kind === "constituency"
          ? `<a class="btn-ghost btn-sm" href="https://members.parliament.uk/constituencies?SearchText=${encodeURIComponent(selected.name)}" target="_blank" rel="noreferrer">UK Parliament record</a>
             <a class="btn-ghost btn-sm" href="https://www.theyworkforyou.com/search/?q=${encodeURIComponent(selected.name)}" target="_blank" rel="noreferrer">TheyWorkForYou search</a>`
          : selected.kind === "senedd"
            ? `<a class="btn-ghost btn-sm" href="https://senedd.wales/find-a-member-of-the-senedd/" target="_blank" rel="noreferrer">Senedd members directory</a>`
            : "";

      const chartData = selected.years.map((y) => {
        const val = isPerMon ? y.hours_per_monitor : y.hours;
        return {
          label: String(y.year),
          value: val,
          readout: `${y.year} · ${y.hours.toLocaleString()} h across ${y.assets.toLocaleString()} monitors (${y.hours_per_monitor} h/monitor, ${countPhrase(y.spills, y.events)})`,
        };
      });

      const rainfall = opts.getRainfall?.();
      const rainDiffs = selected.years.map((y) => ukRainDiff(rainfall, y.year));
      const chartSource = `EA, NRW & SEPA annual returns${rainDiffs.some((d) => d !== null) ? "; UK rainfall: Met Office HadUK-Grid" : ""}`;

      const firstYear = selected.years[0]?.year ?? selected.latest_year ?? 2025;
      const lastYear = selected.latest_year ?? firstYear;
      const yearSpan = firstYear === lastYear ? `${lastYear}` : `${firstYear}–${lastYear}`;
      const chartTitle = isPerMon
        ? `${selected.name}: annual spill hours per monitor (${yearSpan})`
        : `${selected.name}: total annual spill hours (${yearSpan})`;
      const chartOpts: BarChartOptions = {
        data: chartData,
        color: "var(--accent)",
        label: chartTitle,
        yUnit: isPerMon ? "Hours / monitor" : "Total hours",
        rainDiffs,
      };

      // Monitors are placed by their current constituency, so earlier years use
      // today's boundaries. Years with far fewer matched monitors are flagged.
      const latestAssets = selected.years[selected.years.length - 1]?.assets ?? 0;
      const thinYears = selected.years
        .filter((y) => latestAssets > 0 && y.assets < latestAssets * 0.5)
        .map((y) => `${y.year} (${y.assets.toLocaleString()} of ${latestAssets.toLocaleString()} monitors)`);
      const boundaryNote =
        selected.kind === "constituency" || selected.kind === "senedd"
          ? ` Every year is counted on ${selected.kind === "senedd" ? "the May 2026 Senedd" : "the 2024 Westminster"} boundaries, using each monitor's present constituency.`
          : "";
      const thinNote = thinYears.length
        ? ` Fewer monitors are matched to annual returns in ${thinYears.join(", ")}, so ${thinYears.length === 1 ? "that year is" : "those years are"} less comparable.`
        : "";

      const tableId = `ent-yoy-tbl-${Math.random().toString(36).slice(2, 8)}`;

      root.innerHTML = `
        <div class="table-card">
          <div class="card-head">
            <div>
              <button type="button" class="btn-ghost btn-xs" id="entity-back-btn">&larr; All ${escapeHtml(KIND_LABELS[selected.kind].toLowerCase())}</button>
              <h2 style="margin:0.4rem 0 0">${escapeHtml(selected.name)}</h2>
              <p class="footnote" style="margin:0.2rem 0 0">
                ${escapeHtml(kindLabel(selected))} &middot; ${escapeHtml(selected.country)}
                ${selected.boundary === "pre-2024" ? ` &middot; Pre-2024 boundary name, as recorded by the water company. Not comparable with current constituencies.` : ""}
                ${selected.separate_rivers ? ` &middot; ${selected.separate_rivers} separate rivers have this name, and this page adds them together` : ""}
                ${selected.classification ? ` &middot; Annual classification${selected.classification_year ? `, ${selected.classification_year}` : ""}: ${escapeHtml(selected.classification)} (regulatory grade, not live water safety)` : ""}
                ${selected.designated === false ? ` &middot; Named in company records, but not on the official list for England or Wales, so it has no annual classification ${explainBtn("protected_waters_layer")}` : ""}
                ${selected.other_names?.length ? ` &middot; Records also call it ${escapeHtml(selected.other_names.join(", "))}` : ""}
                &middot; ${selected.assets.toLocaleString()} monitored storm overflows
              </p>
            </div>
            <div class="trends-controls">
              <button type="button" class="btn-primary btn-sm" id="entity-show-map">Show on live map</button>
              <button type="button" class="btn-ghost btn-sm" id="entity-copy-link">Copy link</button>
              <button type="button" class="btn-ghost btn-sm" id="entity-download-card">Download card (PNG)</button>
              <button type="button" class="btn-ghost btn-sm" id="entity-copy-cite">Copy citation</button>
              <button type="button" class="btn-ghost btn-sm" id="entity-compare" aria-pressed="${readCompareList().includes(`${selected.kind}:${selected.slug}`)}">${readCompareList().includes(`${selected.kind}:${selected.slug}`) ? "Remove from compare" : "Add to compare"}</button>
              ${readCompareList().length ? `<a class="btn-ghost btn-sm" href="${compareHash(readCompareList())}">Compare (${readCompareList().length})</a>` : ""}
              ${externalLinksHtml}
            </div>
          </div>

          ${renderPlaceNow(selected, opts.getObservedAtIso?.() ?? null, upstreamHtml)}

          <div class="kpi-strip">
            <div class="kpi">
              <div class="kpi-label">Hours per monitor</div>
              <div class="kpi-value">${selected.latest_hours_per_monitor.toLocaleString()} h</div>
              <div class="kpi-sub">${tierTag("Reported")} ${selected.latest_year ?? "—"} across ${selected.assets.toLocaleString()} monitors</div>
            </div>
            <div class="kpi">
              <div class="kpi-label">Total spill hours</div>
              <div class="kpi-value">${selected.latest_hours.toLocaleString()} h</div>
              <div class="kpi-sub">${escapeHtml(countPhrase(selected.latest_spills, selected.latest_events))}</div>
            </div>
            <div class="kpi">
              <div class="kpi-label">Low / zero reporting ${explainBtn("entity_reporting_gaps")}</div>
              <div class="kpi-value">${selected.working_known ? (selected.low_reporting_lt50 + selected.zero_reporting).toLocaleString() : "&mdash;"}</div>
              <div class="kpi-sub">${selected.working_known ? `${selected.zero_reporting.toLocaleString()} at 0% &middot; ${selected.low_reporting_lt50.toLocaleString()} at &lt;50%, of ${selected.working_known.toLocaleString()} monitors that report it` : "No monitor here reports time working"}</div>
            </div>
          </div>
        </div>

        ${
          upstreamKind && upstreamRows.length
            ? upstreamCardHtml(
                upstreamKind,
                upstreamKind === "river"
                  ? `Overflows on rivers that flow into ${selected.name}`
                  : `Overflows upstream of ${selected.name}`,
                upstreamRows.length,
                "entity-upstream-table"
              )
            : ""
        }

        ${selected.kind === "river" ? `<div class="chart-card" id="entity-river-hours" hidden></div>` : ""}

        ${limitsCardHtml()}

        <div class="chart-card">
          <div class="card-head">
            <div>
              <h2 style="margin:0">${escapeHtml(chartTitle)}</h2>
              <p class="footnote" style="margin:0.2rem 0 0">Annual returns (${escapeHtml(yearSpan)}). Default normalisation is per monitor.${escapeHtml(boundaryNote)}${escapeHtml(thinNote)}</p>
            </div>
            <div class="segmented" id="entity-norm-pills" role="radiogroup" aria-label="Normalisation">
              <button type="button" class="seg-btn${isPerMon ? " active" : ""}" role="radio" aria-checked="${isPerMon}" data-enorm="per_monitor">Per monitor</button>
              <button type="button" class="seg-btn${!isPerMon ? " active" : ""}" role="radio" aria-checked="${!isPerMon}" data-enorm="totals">Totals</button>
            </div>
          </div>
          <div id="entity-yoy-chart">
            ${chartData.length ? "" : `<p class="muted-inline">No multi-year annual return series available for this area.</p>`}
          </div>
          ${rainNoteHtml(rainfall, selected.years.map((y) => y.year))}
          ${
            chartData.length
              ? `<div class="chart-actions">
                  <span class="muted-inline">Source: ${escapeHtml(chartSource)} (${tierTag("Reported")})</span>
                  <div class="chart-actions-btns">
                    <button type="button" class="btn-ghost btn-xs chart-data-toggle" aria-expanded="false" aria-controls="${tableId}">Show data</button>
                    <button type="button" class="btn-ghost btn-xs" id="entity-chart-png">Download PNG</button>
                    <button type="button" class="btn-ghost btn-xs" id="entity-chart-cite">Copy citation</button>
                  </div>
                </div>
                <div id="${tableId}" class="chart-data-panel hidden">
                  <table class="data-table">
                    <thead><tr><th>Year</th><th class="num">Monitors</th><th class="num">Spills</th><th class="num">Total (h)</th><th class="num">Hours / monitor</th><th class="num">UK rainfall (% of average)</th></tr></thead>
                    <tbody>${selected.years
                      .map(
                        (y, i) =>
                          `<tr><td>${y.year}</td><td class="num">${y.assets.toLocaleString()}</td><td class="num">${escapeHtml(countCell(y.spills, y.events))}</td><td class="num">${y.hours.toLocaleString()}</td><td class="num">${y.hours_per_monitor.toLocaleString()}</td><td class="num">${rainDiffs[i] === null ? "&mdash;" : (100 + rainDiffs[i]).toFixed(1)}</td></tr>`
                      )
                      .join("")}</tbody>
                  </table>
                </div>`
              : ""
          }
        </div>

        <div class="table-card">
          <div class="card-head">
            <h2>Monitors in ${escapeHtml(selected.name)}${outfallsStatus === "ready" ? ` (${entityOutfalls.length.toLocaleString()})` : ""}</h2>
            <span class="card-hint">Select a monitor to open its page</span>
          </div>
          <div id="entity-outfalls-table"></div>
        </div>

        <div class="chart-actions" style="border-top:none;padding-top:0">
          <span class="muted-inline">How this was made: <a href="#methods">Methods &amp; data</a></span>
          ${outfallsStatus === "ready" && entityOutfalls.length ? `<button type="button" class="btn-ghost btn-xs" id="entity-monitors-csv">Download these monitors (CSV)</button>` : ""}
          <a class="btn-ghost btn-xs" href="./data/entity_index.json" download>Download entity_index.json</a>
        </div>
      `;

      document.getElementById("entity-compare")?.addEventListener("click", () => {
        const res = toggleCompare(`${selected.kind}:${selected.slug}`);
        if (res.full) {
          const b = document.getElementById("entity-compare");
          if (b) b.textContent = `Compare holds ${COMPARE_MAX} places; remove one first`;
          return;
        }
        render();
      });
      document.getElementById("entity-monitors-csv")?.addEventListener("click", () => {
        downloadOutfallsCsv(`${selected.slug}-monitors.csv`, entityOutfalls);
      });

      const upstreamTable = document.getElementById("entity-upstream-table");
      if (upstreamTable && upstreamKind) {
        renderUpstreamTable(upstreamTable, upstreamKind, upstreamRows, onInspectOutfall);
      }
      wireUpstreamLinks(root, onInspectOutfall);

      const hoursCard = document.getElementById("entity-river-hours");
      if (hoursCard && outfallsStatus === "ready") {
        void ensureRiverHours().then((file) => {
          if (!file || !hoursCard.isConnected) return;
          mountRiverHours(hoursCard, file, {
            slug: selected.slug,
            name: selected.name,
            monitors: entityOutfalls.map((f) => f.properties),
            buildIso: bundle.generated_at_utc,
            onOpenMonitor: onInspectOutfall,
          });
        });
      }

      const chartEl = document.getElementById("entity-yoy-chart");
      if (chartEl && chartData.length) mountBarChart(chartEl, chartOpts);

      document.getElementById("entity-back-btn")?.addEventListener("click", () => {
        state = { ...state, slug: undefined };
        onChange(state);
        render();
      });
      document.getElementById("entity-show-map")?.addEventListener("click", () => onShowOnMap(selected));
      document.getElementById("entity-copy-link")?.addEventListener("click", async (ev) => {
        const btn = ev.currentTarget as HTMLButtonElement;
        try {
          await navigator.clipboard.writeText(window.location.href);
          const prev = btn.textContent;
          btn.textContent = "Copied link";
          window.setTimeout(() => {
            if (prev) btn.textContent = prev;
          }, 1800);
        } catch {
          btn.textContent = "Copy failed";
        }
      });
      document.getElementById("entity-download-card")?.addEventListener("click", () => {
        downloadEntitySummaryCardPng(selected, bundle.generated_at_utc, window.location.href);
      });
      document.getElementById("entity-copy-cite")?.addEventListener("click", (ev) => {
        void copyCitation(
          {
            title: `${selected.name} (${kindLabel(selected)}) storm overflow summary`,
            source: "EA, NRW & SEPA annual returns and live feeds",
            tier: "Reported",
            buildDateIso: bundle.generated_at_utc,
          },
          ev.currentTarget as HTMLButtonElement
        );
      });
      document.getElementById("entity-chart-png")?.addEventListener("click", () => {
        void downloadSvgChartAsPng(barChartForDownload(chartOpts), {
          title: chartTitle,
          subtitle: `${kindLabel(selected)} · ${selected.assets.toLocaleString()} monitors`,
          source: chartSource,
          tier: "Reported",
          buildDateIso: bundle.generated_at_utc,
          filename: `${selected.kind}-${selected.slug}-trend`,
        });
      });
      document.getElementById("entity-chart-cite")?.addEventListener("click", (ev) => {
        void copyCitation(
          {
            title: chartTitle,
            source: chartSource,
            tier: "Reported",
            buildDateIso: bundle.generated_at_utc,
          },
          ev.currentTarget as HTMLButtonElement
        );
      });
      document.querySelectorAll<HTMLButtonElement>("#entity-norm-pills .seg-btn").forEach((b) => {
        b.addEventListener("click", () => {
          state = { ...state, norm: (b.dataset.enorm as "per_monitor" | "totals") ?? "per_monitor" };
          onChange(state);
          render();
        });
      });

      const outTbl = document.getElementById("entity-outfalls-table");
      if (outTbl) {
        renderSortableTable(outTbl, {
          rows: entityOutfalls,
          initialSort: { key: "hours", dir: "desc" },
          emptyMessage:
            outfallsStatus === "loading"
              ? "Loading monitors…"
              : outfallsStatus === "failed"
                ? "Monitor list could not be loaded. Refresh to try again."
                : "No live monitors matched for this area.",
          onRowClick: (f) => onInspectOutfall(f.properties.u),
          rowTitle: (f) => `Open the ${f.properties.n} monitor page`,
          columns: [
            {
              key: "name",
              label: "Outfall",
              sortValue: (f) => f.properties.n,
              render: (f) => `<span class="row-link">${escapeHtml(f.properties.n)}</span>`,
            },
            {
              key: "company",
              label: "Company",
              sortValue: (f) => COMPANY_LABELS[f.properties.c] ?? f.properties.c,
              render: (f) => escapeHtml(COMPANY_LABELS[f.properties.c] ?? f.properties.c),
            },
            {
              key: "status",
              label: "Live status",
              sortValue: (f) => f.properties.s,
              render: (f) =>
                `<span class="badge ${escapeHtml(f.properties.s)}">${escapeHtml(STATUS_META[f.properties.s].label)}</span>`,
            },
            {
              key: "spills",
              label: "Spills (latest)",
              align: "right",
              explainKey: "spills_12_24h",
              sortValue: (f) => f.properties.es ?? -1,
              render: (f) =>
                escapeHtml(countCell(f.properties.es, f.properties.ee)),
            },
            {
              key: "hours",
              label: "Hours (latest)",
              align: "right",
              sortValue: (f) => f.properties.eh ?? -1,
              render: (f) =>
                f.properties.eh !== null && f.properties.eh !== undefined
                  ? f.properties.eh.toLocaleString()
                  : "&mdash;",
            },
            {
              key: "uptime",
              label: "Monitor working",
              align: "right",
              sortValue: (f) => f.properties.eu ?? -1,
              render: (f) =>
                escapeHtml(workingCell(f.properties.eu, f.properties.ed)),
            },
          ],
        });
      }
      return;
    }

    // Index / ranked directory view
    const q = searchQuery.trim().toLowerCase();
    const supersededCount = list.filter((e) => e.boundary === "pre-2024").length;
    // Per-monitor rankings of areas with one or two monitors are dominated by
    // single sites. Areas are ranked from a minimum count unless asked.
    const minMonitors = RANK_MIN_MONITORS[state.kind] ?? 0;
    const smallCount =
      minMonitors > 0 ? list.filter((e) => e.assets < minMonitors && (showSuperseded || e.boundary !== "pre-2024")).length : 0;
    const visible = list.filter(
      (e) =>
        (showSuperseded || e.boundary !== "pre-2024") &&
        (showSmall || q || e.assets >= minMonitors)
    );
    const filtered = q
      ? visible.filter((e) =>
          [e.name, e.country, ...(e.other_names ?? [])].some((v) => v.toLowerCase().includes(q))
        )
      : visible;
    const supersededNote =
      supersededCount > 0
        ? `<p class="footnote" style="margin:0.5rem 0 0">
            ${supersededCount.toLocaleString()} ${supersededCount === 1 ? "area uses a pre-2024 constituency name" : "areas use pre-2024 constituency names"} from water company records. ${showSuperseded ? "They are shown with a label." : "They are left out of this ranking."}
            <button type="button" class="btn-ghost btn-xs" id="places-toggle-superseded" aria-pressed="${showSuperseded}">${showSuperseded ? "Hide them" : "Show them"}</button>
          </p>`
        : "";

    const smallNote =
      smallCount > 0
        ? `<p class="footnote" style="margin:0.5rem 0 0">
            ${smallCount.toLocaleString()} ${smallCount === 1 ? "area has" : "areas have"} fewer than ${minMonitors} monitors. ${showSmall ? "They are included; one monitor can put an area at the top." : "They are left out of this ranking because one monitor would decide the result. A name filter still finds them."}
            <button type="button" class="btn-ghost btn-xs" id="places-toggle-small" aria-pressed="${showSmall}">${showSmall ? "Leave them out" : "Include them"}</button>
          </p>`
        : "";

    const riverNote =
      state.kind === "river"
        ? `<p class="footnote" style="margin:0.5rem 0 0">Names that separate rivers share, such as River Avon, have no page yet. The live map finds them by name.</p>`
        : "";

    const emptyHint =
      state.kind === "aonb" || state.kind === "senedd"
        ? `No ${KIND_LABELS[state.kind]} boundaries are loaded yet. Run \`uv run csodata sync-boundaries\` then \`uv run csodata export-web\` to populate this view.`
        : `No ${KIND_LABELS[state.kind].toLowerCase()} match "${searchQuery}".`;

    root.innerHTML = `
      <div class="table-card">
        <div class="card-head">
          <div>
            <h2 style="margin:0">Places &amp; areas ranked by spill hours per monitor</h2>
            <p class="footnote" style="margin:0.25rem 0 0">
              Explore Westminster constituencies, bathing waters, shellfish waters, rivers, AONBs, and Welsh Senedd constituencies. Select any row for multi-year trends and shareable summary cards.
              ${explainBtn("entity_reporting_gaps")}
            </p>
          </div>
        </div>
        <div class="trends-controls" style="margin-bottom:0.75rem">
          <div class="segmented" id="places-kind-pills" role="radiogroup" aria-label="Area type">
            ${kindPillsHtml}
          </div>
          <label class="sr-only" for="places-search">Filter areas</label>
          <input id="places-search" type="search" value="${escapeHtml(searchQuery)}" placeholder="Filter ${escapeHtml(KIND_LABELS[state.kind].toLowerCase())}..." />
          ${readCompareList().length ? `<a class="btn-ghost btn-sm" href="${compareHash(readCompareList())}">Compare (${readCompareList().length})</a>` : ""}
        </div>
        <div id="places-index-table"></div>
        ${smallNote}
        ${riverNote}
        ${supersededNote}
      </div>
    `;

    document.getElementById("places-toggle-small")?.addEventListener("click", () => {
      showSmall = !showSmall;
      render();
    });
    document.getElementById("places-toggle-superseded")?.addEventListener("click", () => {
      showSuperseded = !showSuperseded;
      render();
    });

    document.querySelectorAll<HTMLButtonElement>("#places-kind-pills .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state = { ...state, kind: btn.dataset.ekind as EntityKind, slug: undefined };
        onChange(state);
        render();
      });
    });

    const searchEl = document.getElementById("places-search") as HTMLInputElement | null;
    searchEl?.addEventListener("input", () => {
      searchQuery = searchEl.value;
      render();
      const refocused = document.getElementById("places-search") as HTMLInputElement | null;
      refocused?.focus();
      refocused?.setSelectionRange(searchQuery.length, searchQuery.length);
    });

    renderSortableTable<EntitySummary>(document.getElementById("places-index-table")!, {
      rows: filtered,
      limit: 250,
      limitNoun: KIND_LABELS[state.kind].toLowerCase(),
      initialSort: { key: "hours_per_monitor", dir: "desc" },
      emptyMessage: emptyHint,
      onRowClick: (e) => {
        state = { ...state, slug: e.slug };
        onChange(state);
        render();
      },
      rowTitle: (e) => `Open ${e.name} summary page`,
      columns: [
        {
          key: "name",
          label: KIND_SINGULAR[state.kind],
          sortValue: (e) => e.name,
          render: (e) =>
            `<span class="row-link">${escapeHtml(e.name)}</span> <span class="muted-inline">(${escapeHtml(e.country)}${e.boundary === "pre-2024" ? ", pre-2024 boundary" : ""}${e.designated === false ? ", not designated" : ""})</span>`,
        },
        {
          key: "assets",
          label: "Monitors",
          align: "right",
          sortValue: (e) => e.assets,
          render: (e) => e.assets.toLocaleString(),
        },
        {
          key: "hours_per_monitor",
          label: "Hours / monitor",
          align: "right",
          sortValue: (e) => e.latest_hours_per_monitor,
          render: (e) =>
            e.latest_year && e.latest_year !== latestYearOverall
              ? `${e.latest_hours_per_monitor.toLocaleString()} <span class="muted-inline">(${e.latest_year})</span>`
              : e.latest_hours_per_monitor.toLocaleString(),
        },
        {
          key: "latest_hours",
          label: "Total hours",
          align: "right",
          sortValue: (e) => e.latest_hours,
          render: (e) => e.latest_hours.toLocaleString(),
        },
        {
          key: "discharging",
          label: "Discharging",
          align: "right",
          sortValue: (e) => e.discharging,
          render: (e) => e.discharging.toLocaleString(),
        },
        {
          key: "gaps",
          label: "Monitors working <50% of year",
          explainKey: "entity_reporting_gaps",
          align: "right",
          sortValue: (e) => (e.working_known ? e.low_reporting_lt50 + e.zero_reporting : -1),
          render: (e) => (e.working_known ? `${e.low_reporting_lt50 + e.zero_reporting}` : "&mdash;"),
        },
      ],
    });
  };

  render();
}
