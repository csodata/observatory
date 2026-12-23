// One search for the whole site (docs/design/ux-review-2026-12-21.md, finding 2).
//
// Results are grouped by what they are. Choosing one opens that thing's page:
// a place, a water company or a monitor. Towns and postcodes have no page, so
// they open the live map at that point with the 3 km summary.

import { COMPANY_LABELS, escapeHtml } from "./format";
import type { SearchSuggestion } from "./search";
import type { EntityIndexBundle, EntityKind, OutfallGeoJSON } from "./types";

export type GlobalResult =
  | { type: "entity"; kind: EntityKind; slug: string; label: string; sub: string }
  | { type: "company"; company: string; label: string; sub: string }
  | { type: "monitor"; uid: string; label: string; sub: string }
  | { type: "location"; lat: number; lon: number; label: string; sub: string };

const ENTITY_LABELS: Record<EntityKind, string> = {
  beach: "Bathing water",
  shellfish: "Shellfish water",
  river: "River",
  constituency: "Constituency",
  aonb: "National Landscape",
  senedd: "Senedd constituency",
};

const GROUPS: Array<{ key: string; label: string; limit: number }> = [
  { key: "place", label: "Places", limit: 6 },
  { key: "location", label: "Towns and postcodes", limit: 3 },
  { key: "company", label: "Water companies", limit: 3 },
  { key: "monitor", label: "Monitors", limit: 5 },
];

function groupOf(r: GlobalResult): string {
  return r.type === "entity" ? "place" : r.type;
}

/** 0 exact, 1 starts with, 2 word starts with, 3 contains; -1 no match. */
function matchRank(label: string, q: string): number {
  const l = label.toLowerCase();
  if (l === q) return 0;
  if (l.startsWith(q)) return 1;
  if (l.includes(` ${q}`) || l.includes(`(${q}`)) return 2;
  if (l.includes(q)) return 3;
  return -1;
}

export function searchSources(
  q: string,
  entities: EntityIndexBundle | null,
  outfalls: OutfallGeoJSON | null
): GlobalResult[] {
  const query = q.trim().toLowerCase();
  if (query.length < 2) return [];
  const scored: Array<{ r: GlobalResult; score: number }> = [];

  if (entities) {
    const kindOrder: EntityKind[] = ["beach", "shellfish", "river", "constituency", "aonb", "senedd"];
    kindOrder.forEach((kind, ki) => {
      for (const e of entities.entities[kind] ?? []) {
        const otherName = e.other_names?.find((n) => matchRank(n, query) >= 0);
        let rank = matchRank(e.name, query);
        if (rank < 0 && otherName) rank = matchRank(otherName, query);
        if (rank < 0) continue;
        scored.push({
          r: {
            type: "entity",
            kind,
            slug: e.slug,
            label: e.name,
            sub: `${ENTITY_LABELS[kind]} · ${e.assets.toLocaleString()} ${e.assets === 1 ? "monitor" : "monitors"}${e.boundary === "pre-2024" ? " · pre-2024 boundary" : ""}${otherName ? ` · also called ${otherName}` : ""}`,
          },
          score: rank * 10 + ki + (e.boundary === "pre-2024" ? 5 : 0),
        });
      }
    });
  }

  for (const [slug, label] of Object.entries(COMPANY_LABELS)) {
    const rank = Math.min(
      ...[matchRank(label, query), matchRank(slug.replace(/_/g, " "), query)].map((x) => (x < 0 ? 99 : x))
    );
    if (rank === 99) continue;
    scored.push({ r: { type: "company", company: slug, label, sub: "Water company" }, score: rank * 10 });
  }

  if (outfalls) {
    for (const f of outfalls.features) {
      const p = f.properties;
      let rank = matchRank(p.n, query);
      if (rank < 0 && p.id.toLowerCase() === query) rank = 0;
      if (rank < 0) continue;
      scored.push({
        r: {
          type: "monitor",
          uid: p.u,
          label: p.n,
          sub: `${COMPANY_LABELS[p.c] ?? p.c}${p.w ? ` · ${p.w}` : ""}`,
        },
        score: rank * 10,
      });
    }
  }

  scored.sort((a, b) => a.score - b.score || a.r.label.localeCompare(b.r.label));
  return scored.map((s) => s.r);
}

export function locationsFromExternal(items: SearchSuggestion[]): GlobalResult[] {
  return items.map((s) => ({
    type: "location" as const,
    lat: s.lat,
    lon: s.lon,
    label: s.label,
    sub: `${s.kindLabel} · shown on the live map`,
  }));
}

export interface GlobalSearchOptions {
  input: HTMLInputElement;
  list: HTMLUListElement;
  /** Cheap prefetch on focus (the place index). */
  prefetch?: () => void;
  /** Load everything searched, including the monitor list; called on first input. */
  ensureSources: () => Promise<void>;
  getEntities: () => EntityIndexBundle | null;
  getOutfalls: () => OutfallGeoJSON | null;
  lookupExternal: (q: string) => Promise<SearchSuggestion[]>;
  onPick: (r: GlobalResult) => void;
}

export function mountGlobalSearch(opts: GlobalSearchOptions): void {
  const { input, list } = opts;
  let flat: GlobalResult[] = [];
  let external: GlobalResult[] = [];
  let active = -1;
  let externalTimer: number | null = null;
  let loading = false;

  const close = () => {
    list.classList.add("hidden");
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    active = -1;
  };

  const render = () => {
    const q = input.value.trim();
    if (q.length < 2) {
      close();
      return;
    }
    const local = searchSources(q, opts.getEntities(), opts.getOutfalls());
    const byGroup = new Map<string, GlobalResult[]>();
    for (const r of [...local, ...external]) {
      const g = groupOf(r);
      const arr = byGroup.get(g) ?? [];
      arr.push(r);
      byGroup.set(g, arr);
    }
    flat = [];
    const parts: string[] = [];
    for (const g of GROUPS) {
      const rows = (byGroup.get(g.key) ?? []).slice(0, g.limit);
      if (!rows.length) continue;
      parts.push(`<li class="gsearch-group" role="presentation">${escapeHtml(g.label)}</li>`);
      for (const r of rows) {
        const i = flat.length;
        flat.push(r);
        parts.push(
          `<li class="place-search-opt" role="option" id="${input.id}-opt-${i}" aria-selected="${i === active}" data-gidx="${i}">
            <span>${escapeHtml(r.label)}</span>
            <span class="place-search-kind">${escapeHtml(r.sub)}</span>
          </li>`
        );
      }
    }
    if (!flat.length) {
      parts.push(
        `<li class="place-search-opt" aria-disabled="true"><span>${loading ? "Loading places and monitors…" : `No matches for "${escapeHtml(q)}"`}</span></li>`
      );
    }
    list.innerHTML = parts.join("");
    list.classList.remove("hidden");
    input.setAttribute("aria-expanded", "true");
    if (active >= 0) input.setAttribute("aria-activedescendant", `${input.id}-opt-${active}`);
    else input.removeAttribute("aria-activedescendant");
  };

  const pick = (r: GlobalResult | undefined) => {
    if (!r) return;
    close();
    input.value = "";
    input.blur();
    opts.onPick(r);
  };

  const load = () => {
    if (loading) return;
    loading = true;
    void opts
      .ensureSources()
      .catch(() => undefined)
      .finally(() => {
        loading = false;
        if (input.value.trim().length >= 2) render();
      });
  };

  input.addEventListener("focus", () => opts.prefetch?.());
  input.addEventListener("input", () => {
    active = -1;
    external = [];
    load();
    render();
    if (externalTimer !== null) window.clearTimeout(externalTimer);
    const q = input.value.trim();
    if (q.length < 2) return;
    externalTimer = window.setTimeout(async () => {
      const ext = locationsFromExternal(await opts.lookupExternal(q));
      if (input.value.trim() === q) {
        external = ext;
        render();
      }
    }, 260);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      close();
      return;
    }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!flat.length) return;
      e.preventDefault();
      active = e.key === "ArrowDown" ? (active + 1) % flat.length : (active - 1 + flat.length) % flat.length;
      render();
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      pick(flat[active >= 0 ? active : 0]);
    }
  });
  input.addEventListener("blur", () => window.setTimeout(close, 150));
  list.addEventListener("mousedown", (e) => {
    const li = (e.target as HTMLElement).closest<HTMLLIElement>("[data-gidx]");
    if (!li) return;
    e.preventDefault();
    pick(flat[Number(li.dataset.gidx)]);
  });
}
