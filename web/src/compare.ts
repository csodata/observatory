// Compare places side by side (docs/design/ux-review-2026-12-21.md, finding 10;
// question 6: "How does my area compare with others, per monitor?").
//
// Readers pick up to four places with "Add to compare". The list lives in the
// URL of the compare page (#compare?p=kind:slug,…) so a comparison can be shared,
// and in localStorage so it survives moving between pages.

import { copyCitation } from "./exportUtils";
import { escapeHtml } from "./format";
import type { EntityIndexBundle, EntityKind, EntitySummary } from "./types";

export const COMPARE_MAX = 4;
const STORAGE_KEY = "csodata-compare";
const KIND_LABEL: Record<EntityKind, string> = {
  constituency: "Constituency",
  senedd: "Senedd constituency",
  beach: "Bathing water",
  shellfish: "Shellfish water",
  river: "River",
  aonb: "National Landscape",
};

export type CompareRef = `${EntityKind}:${string}`;

export function readCompareList(): CompareRef[] {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]");
    return Array.isArray(raw) ? (raw.filter((x) => typeof x === "string") as CompareRef[]).slice(0, COMPARE_MAX) : [];
  } catch {
    return [];
  }
}

export function writeCompareList(list: CompareRef[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(list.slice(0, COMPARE_MAX)));
  } catch {
    // storage unavailable: comparison still works through the URL
  }
  window.dispatchEvent(new CustomEvent("compare-change"));
}

export function toggleCompare(ref: CompareRef): { list: CompareRef[]; added: boolean; full: boolean } {
  const list = readCompareList();
  const i = list.indexOf(ref);
  if (i >= 0) {
    list.splice(i, 1);
    writeCompareList(list);
    return { list, added: false, full: false };
  }
  if (list.length >= COMPARE_MAX) return { list, added: false, full: true };
  list.push(ref);
  writeCompareList(list);
  return { list, added: true, full: false };
}

export function compareHash(list: CompareRef[]): string {
  return `#compare?p=${list.map(encodeURIComponent).join(",")}`;
}

function resolve(bundle: EntityIndexBundle, ref: string): EntitySummary | null {
  const [kind, slug] = ref.split(":") as [EntityKind, string];
  return bundle.entities[kind]?.find((e) => e.slug === slug) ?? null;
}

export function renderComparePage(opts: {
  root: HTMLElement;
  bundle: EntityIndexBundle;
  refs: string[];
  onOpenPlace: (e: EntitySummary) => void;
  onChange: (refs: string[]) => void;
  buildIso: string | null;
}): void {
  const { root, bundle, refs } = opts;
  const items = refs.map((r) => ({ ref: r, e: resolve(bundle, r) })).filter((x) => x.e) as Array<{
    ref: string;
    e: EntitySummary;
  }>;

  if (!items.length) {
    root.innerHTML = `<div class="info-card">No places to compare yet. Open a place and choose <strong>Add to compare</strong>, then come back here. <a href="#places">Browse places</a>.</div>`;
    return;
  }

  const years = Array.from(new Set(items.flatMap(({ e }) => e.years.map((y) => y.year)))).sort();
  const kinds = new Set(items.map(({ e }) => e.kind));
  const missing = refs.length - items.length;
  const missingNote =
    missing > 0
      ? `<p class="footnote">${missing} ${missing === 1 ? "place" : "places"} in this link could not be found in the current data and ${missing === 1 ? "is" : "are"} not shown.</p>`
      : "";
  const mixedNote =
    kinds.size > 1
      ? `<p class="footnote">These places are of different kinds. Per-monitor figures are comparable; the areas themselves are not like for like.</p>`
      : "";
  const cell = (e: EntitySummary, y: number) => {
    const row = e.years.find((r) => r.year === y);
    return row ? `${row.hours_per_monitor.toLocaleString()} <span class="muted-inline">(${row.assets})</span>` : "&mdash;";
  };

  root.innerHTML = `
    <div class="table-card">
      <div class="card-head">
        <div>
          <h2 class="profile-h2">Comparing ${items.length} ${items.length === 1 ? "place" : "places"}: spill hours per monitor</h2>
          <p class="footnote">Annual returns, hours per monitor, with the number of monitors in brackets. <span class="tier-tag tier-tag-reported">Reported</span> Current status is observed at the latest poll. <span class="tier-tag">Observed</span></p>
          ${mixedNote}
          ${missingNote}
        </div>
        <div class="trends-controls">
          <button type="button" class="btn-ghost btn-sm" id="compare-copy-cite">Copy citation</button>
          <button type="button" class="btn-ghost btn-sm" id="compare-clear">Clear all</button>
        </div>
      </div>
      <div class="table-scroll">
        <table class="mini-table compare-table">
          <thead>
            <tr>
              <th>Place</th>
              <th class="num">Monitors</th>
              <th class="num">Discharging now</th>
              ${years.map((y) => `<th class="num">${y}</th>`).join("")}
              <th><span class="sr-only">Remove</span></th>
            </tr>
          </thead>
          <tbody>
            ${items
              .map(
                ({ ref, e }) => `<tr>
                  <td><button type="button" class="popover-link compare-open" data-ref="${escapeHtml(ref)}">${escapeHtml(e.name)}</button><br><span class="muted-inline">${escapeHtml(KIND_LABEL[e.kind])} · ${escapeHtml(e.country)}</span></td>
                  <td class="num">${e.assets.toLocaleString()}</td>
                  <td class="num">${e.discharging.toLocaleString()}</td>
                  ${years.map((y) => `<td class="num">${cell(e, y)}</td>`).join("")}
                  <td><button type="button" class="btn-ghost btn-xs compare-remove" data-ref="${escapeHtml(ref)}" aria-label="Remove ${escapeHtml(e.name)} from comparison">Remove</button></td>
                </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
      <p class="footnote">Places with few monitors move a lot from year to year; one monitor can change the figure. A dash means no annual return is matched for that year. Constituency figures use 2024 boundaries.</p>
    </div>
  `;

  root.querySelectorAll<HTMLButtonElement>(".compare-open").forEach((b) =>
    b.addEventListener("click", () => {
      const it = items.find((x) => x.ref === b.dataset.ref);
      if (it) opts.onOpenPlace(it.e);
    })
  );
  root.querySelectorAll<HTMLButtonElement>(".compare-remove").forEach((b) =>
    b.addEventListener("click", () => opts.onChange(refs.filter((r) => r !== b.dataset.ref)))
  );
  document.getElementById("compare-clear")?.addEventListener("click", () => opts.onChange([]));
  const cite = document.getElementById("compare-copy-cite") as HTMLButtonElement | null;
  cite?.addEventListener("click", () => {
    void copyCitation(
      {
        title: `Spill hours per monitor: ${items.map(({ e }) => e.name).join(", ")}`,
        source: "EA, NRW and SEPA annual returns; water company storm overflow feeds",
        tier: "Reported",
        buildDateIso: opts.buildIso,
      },
      cite
    );
  });
}
