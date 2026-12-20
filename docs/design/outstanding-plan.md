# Outstanding Work Plan — UK Storm Overflow Observatory

**Date:** 20 December 2026
**Baseline commit:** `23390bc` on `main` (Step 1 and Step 2 of [assessment-2026-12.md](assessment-2026-12.md) complete; Cloudflare Cron → `workflow_dispatch` poll → `workflow_run` GitHub Pages deploy chain verified end-to-end).

All remaining work is ordered by priority: front-end roadmap steps 3–5, operational follow-ups, and repo housekeeping. Every front-end item must satisfy [design-language.md](design-language.md), [content-style.md](content-style.md), [data-visualisation.md](data-visualisation.md), and [review-checklist.md](review-checklist.md).

---

## 1. Front-end Roadmap Step 3 — Control Load

**Goal:** Reduce front-surface complexity on the live view so public visitors see only plain filters while specialist controls remain one click away.

1. **Group live filters into three tiers** (`web/index.html`, `web/src/style.css`, `web/src/main.ts`):
   - **Where:** water company, receiving water type (place search + Locate me already sit above the fold).
   - **What:** monitor status chips, flags (`Dry-day`, `Bathing / Shellfish` with its River Linkage sub-panel, `≥40 spills/yr`).
   - **Map settings** (collapsed `<details>` disclosure): `Color by` (`Live Status`, `Faults <90%`, `EDM Vintage`, `Sensor (EIR)`), clustering controls with plain label *"Group nearby monitors"* (hiding pixel radius and `≤z9` zoom inside Map settings), and optional map overlays (`Rivers`, `Coastal Plumes`, `Puff Contours`, `Rain radar`, `Bathing & shellfish`, `Timeline rain`).
2. **Non-colour pressed state on filter chips** (`web/src/style.css`):
   - Add a visible tick or outline on `.chip.active` in addition to background fill so pressed state does not rely on colour alone.
3. **Verify:**
   - Check desktop (`1280px`, `1600px`) and mobile filter sheet (`375px`, `768px`) in light and dark themes; run `npm run build` and duplicate-ID check.

---

## 2. Front-end Roadmap Step 4 — Visual, Numeric & Wording Consistency

**Goal:** Eliminate remaining visual-grammar, typography, number-formatting, and neutral-voice gaps across the observatory.

1. **Remove hardcoded hex values in TypeScript** (`web/src/` — currently 189 hex matches across `web/src/` including `map.ts`, `charts.ts`, `format.ts`, `main.ts`):
   - Move colours into semantic CSS tokens in `web/src/style.css` (defined in dark, `[data-theme="light"]`, and `prefers-color-scheme: light`) and read them via `getComputedStyle` where MapLibre or Canvas/SVG requires literals.
   - Note: inline `style="color:..."` in `web/src/` is already at `0`; keep it at `0`.
2. **Neutral cluster fill** (`web/src/style.css`, `web/src/map.ts`):
   - Change `--cluster-fill` from interactive blue (`#1e3a5f` / `#1d4ed8`) to a neutral mid-grey in both themes with default text colour for the count, reserving `--accent` for interactive/selected states only.
3. **Remove `text-transform: uppercase` on labels** (`web/src/style.css`, currently 4 occurrences at lines 369, 443, 860, 1435):
   - Switch `.kpi-label`, `.filter-label`, `.dock-toggle`, and `.popover-formula > span` to sentence case with font weight / letter-spacing so units, symbols, and species names (`≤48 h`, `E. coli`, `m³/s`) are never mangled.
4. **Horizontal company table headers** (`web/src/style.css`, `web/src/main.ts`):
   - Remove `writing-mode: vertical-rl; transform: rotate(180deg)` on `.live-sidebar #company-table th.num .th-inner` and use horizontal wrapped/abbreviated headers with full names in `title` and `GLOSSARY`.
5. **Neutral, operational wording pass** (`web/src/main.ts`, `web/index.html`):
   - `True Genuine Outfall Mins` (`main.ts:1747`) → `Outfall minutes after de-duplication`.
   - `100% False-Alarm Outfalls` (`main.ts:1755, 1779`) → `Outfalls where every recorded event was a telemetry artefact`.
   - `False-Alarm Events` (`main.ts:1910`) → `Telemetry artefact events`.
   - `“Non-Impacting” ≥1 Tidal Cycle` / `≥2 Cycles` (`main.ts:1960, 1965`) → attribute explicitly (e.g., `Classed "non-impacting" by company (≥1 tidal cycle)`).
   - Replace remaining public-facing `Forensics` headings with `Data quality` where appropriate per [content-style.md](content-style.md#naming).
6. **Number & unit formatting audit** (`web/src/main.ts`, `web/src/format.ts`):
   - Ensure one figure per KPI (split any compound `a / b / c` KPI values).
   - Round ML model scores (ROC-AUC, Brier) to 2 decimal places unless higher precision is needed for comparison.
   - Ensure consistent spaces between numbers and units (`12 h`, `5.0 km`, `≤48 h`) and no invented prefixes (`Mh`, `kh`).
7. **Declarative chart titles & single-title plots** (`web/src/charts.ts`, `web/src/main.ts`):
   - Give every chart a declarative finding title, a subtitle naming measure/unit/scope/period, and a source line with tier and build date; remove any duplicate title rendered inside the SVG.
8. **MapLibre dark-mode control polish** (`web/src/style.css`):
   - Style MapLibre's zoom (`+`/`-`/compass) buttons and attribution control with `--surface`, `--border`, and `--text` tokens in dark mode (noticed during Step 2 visual verification).

---

## 3. Front-end Roadmap Step 5 — Reuse & Freshness Transparency

**Goal:** Make every chart, outfall, and place view independently citable, exportable, and transparent about dataset timestamps.

1. **Per-layer freshness timestamps** (`web/index.html`, `web/src/main.ts`):
   - Display each layer's own data timestamp (snapshot vs. transport timeline vs. radar) and explain any lag between the 15-minute poll snapshot and the hourly rounded transport timeline in the dock's `map_dock_controls` glossary popover.
2. **Consistent copy & export actions** (`web/src/charts.ts`, `web/src/main.ts`, `web/src/exportUtils.ts`):
   - Verify every chart and the outfall drawer offer:
     - **Copy link** (hash route with active filters/selection)
     - **Copy citation** (product name `UK Storm Overflow Observatory`, dataset name, build date, URL, and paper DOI `10.1039/D4EW00693C`)
     - **Download PNG** (charts only, with title, subtitle, source line, tier, and build date)
   - Verify every chart has a visually hidden summary sentence and a working **Show data** table toggle.
3. **Per-place summary pages** (`web/src/entities.ts`, `web/src/main.ts`):
   - Audit deep-linked place/area views (`#places`) against [design-language.md](design-language.md#analysis-views-trends-data-quality-coastal-audit) section order (declarative title + scope → ≤5 KPI cards → primary chart → supporting tables → methods & download link).

---

## 4. Operations & Scheduler Follow-ups

1. **Monitor duplicate poll frequency (optional cleanup):**
   - Both the Cloudflare Worker (`csodata-cron-trigger`, cron `7,22,37,52 * * * *`) and GitHub's own `schedule` in `.github/workflows/poll.yml` are active. Keep GitHub's `schedule` as a fallback unless duplicate runs in the same 15-minute slot become noisy; remove it only after confirming with the owner.
2. **Fine-grained PAT expiry tracking:**
   - The `GITHUB_TOKEN` secret on `csodata-cron-trigger` (fine-grained PAT for `csodata/observatory`, `Actions: Read and write` only) has a finite expiry date. Rotate it before expiry using `npx wrangler secret put GITHUB_TOKEN` in `ops/cron-trigger/`.

---

## 5. Repository Housekeeping

1. **Untracked local/tool directories:**
   - `.claude/` (contains `launch.json`) and `.licenses/` (contains `literature_search_openalex_LICENSE.txt`) remain untracked in the working tree. Decide whether to add them to `.gitignore` or remove them locally.
2. **Update [assessment-2026-12.md](assessment-2026-12.md) Progress section** as each roadmap step (3, 4, 5) lands, with light/dark screenshots at `375px` and `1600px` and the [review-checklist.md](review-checklist.md) completed.
