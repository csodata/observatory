# Information design and usability assessment, December 2026

Reviewed against the working tree on 20 December 2026 (commit `ff0a2ef` plus uncommitted river-routing work), in the local Vite build at desktop (1600 px, 1211 px) and mobile (375 px) widths, light theme. Read alongside [purpose-and-audiences.md](purpose-and-audiences.md).

Each finding gives what was seen, why it matters and what to do. The design rules behind each proposal are in [design-language.md](design-language.md), [content-style.md](content-style.md) and [data-visualisation.md](data-visualisation.md).

## What already works

Keep these and build on them.

- **The explain pattern.** `glossary.ts` and `popover.ts` give every metric a title, a plain summary, a formula ("Rule / denominator"), a caveat and a link to the method. That is the right structure for a forensic site and is rarer than it should be. It becomes the backbone of the progressive disclosure ladder.
- **Freshness is visible.** The snapshot pill shows the build time and age, and opens per-company timestamps.
- **Deep links.** Hash routing (`#live`, `#forensics`, company and outfall parameters) makes views shareable.
- **The coverage annotation on the trend chart.** Marking the 2023 coverage expansion (+27% assets) on the chart is exactly the kind of context journalists miss.
- **Open data path.** Every JSON and GeoJSON export is linked, with a working DuckDB query.
- **Theme handling.** System, light and dark, with no flash on load.

## Findings

Priority: **P1** blocks the core aims or risks misreading. **P2** adds avoidable effort. **P3** is polish.

### P1. The page never says what it is or what to do first

*Seen.* The header reads "csodata v2" over "UK Forensic & Coastal Storm Overflow Observatory". Below it sit six tabs named after analyses ("Forensics & ML", "2020–23 Re-Audit"). There is no sentence that tells a visitor what they are looking at, and no route for the commonest public question, "what about my beach or river?".

*Why it matters.* "csodata v2" is a repository name. "Forensic", "ML" and "Re-Audit" describe our work, not the visitor's question. Public visitors leave; journalists have to guess which tab holds the figure they need.

*Do.*
- Lead with the plain name ("UK Storm Overflow Observatory") and move "csodata v2" to the footer and citation line.
- Add a one-sentence purpose line under the title and a place search ("Postcode, beach, river or town") as the first control.
- Rename tabs as questions or plain topics. Suggested set: **Right now** (live map), **Trends 2021–25**, **Can the data be trusted?** (forensics and ML), **Coastal waters**, **Southern Water 2020–23 audit**, **Methods and data**.

### P1. Modelled outputs look the same as measurements

*Seen.* River load, coastal plumes, puff contours, the "72h Dose" column and ML false-positive/negative hours share the same visual weight, colours and table styling as observed monitor status. River load uses a gradient that runs through the same red and amber that mean "discharging" and "recent" on the status layer.

*Why it matters.* This is the largest credibility risk on the site. A plume drawn in red over a beach will be screenshotted as "sewage here", when it is a screening-level estimate built from binary duration data. One misread figure in the press undoes the care in the methods.

*Do.* Introduce the evidence-tier grammar in [design-language.md](design-language.md#evidence-tiers): every figure, layer and chart carries a tier (Observed, Derived, Reported, Modelled). Modelled layers use their own sequential colour ramp that shares no hue with status colours, a dashed or hatched treatment, and a visible "Model estimate" tag. Units for modelled quantities are always shown and always relative ("relative CSO-hour index"), never bare numbers.

### P1. The trends view defaults to the comparison the methods say not to make

*Seen.* "5-Year UK Trends" opens on **Totals**. The methods card says "Always use Per-Monitor normalization for multi-year comparisons". The chart shows 2.43M, 1.66M, 4.80M, 4.65M, 2.90M hours. The coverage note helps, but the bars still invite "sewage hours doubled in 2023".

*Do.* Default to **Per monitor**. Keep Totals one click away. Give the chart a declarative title that states the finding the normalised data supports, and keep the coverage marker.

### P1. On anything narrower than a wide screen, the map disappears

*Seen.* At 1211 px the KPI cards, filters and three tables stack above the map, which is not visible on first load. At 375 px the map starts 3,074 px down the page. The live tab is called "Live UK Map".

*Do.* The map is the primary artefact of the live view and must be on screen at load at every width. Below the two-column breakpoint, show a compact KPI line, then the map at roughly 60% of viewport height, with filters in a bottom sheet behind a "Filters (n active)" button. Tables follow the map.

### P1. "Not discharging" is coloured as if it means "clean"

*Seen.* Not discharging is teal, a colour most people read as "OK" or "safe". The KPI strip and tables reinforce that reading.

*Why it matters.* Absence of a current report says nothing about water quality: a spill may have ended an hour ago upstream, the monitor may be faulty, bacteria persist for a day or more. The design should never imply safety.

*Do.* Render "not discharging" in a neutral (grey-blue) tone with the lowest visual weight. Reserve warm colours for discharging and recent. Offline keeps a distinct hollow ring so it reads as "unknown", not "fine". See the status palette in [design-language.md](design-language.md#colour).

### P1. Duplicate River Linkage panel

*Seen.* `web/index.html` contains the `#coastal-scope-panel` block three times (lines 190, 282, 366), so ten IDs occur three times each. The same triplication is already in `HEAD`.

*Why it matters.* `getElementById` binds only the first copy, labels point at the wrong inputs, and screen readers announce duplicate regions. It is a correctness bug as well as an accessibility one.

*Do.* Keep one panel, placed directly under the Bathing / Shellfish flag it qualifies.

### P2. Too many expert controls on the front surface

*Seen.* The live sidebar exposes cluster radius in pixels, a maximum cluster zoom (`≤z9`), three model layers, AND-combined flags and the river linkage scope, all at the same level as the company filter.

*Do.* Group into three levels: **Where** (place search, company, water type), **What** (status, flags), and a collapsed **Map settings** disclosure (layers, clustering, model options). Pixel radii and zoom levels belong only in Map settings, with plain labels ("Group nearby monitors").

### P2. Colour carries several meanings at once

*Seen.* Status colours are reused for unrelated KPIs: Dry-Day events in red, ROC-AUC in teal, Brier score in default, Storm/Low-rain/Infiltration in accent blue, Storm blackouts in purple. Clusters use the accent blue that also means "selected" and "interactive". 23 KPI values set colour inline in `main.ts`.

*Do.* Status hues mean status and nothing else. KPI values are default text colour unless the number *is* a status count. Interaction blue is for interactive and selected states only; clusters become neutral. Remove inline colours in favour of semantic classes.

### P2. Numbers and units are inconsistent

*Seen.* "2.38Mh", "186kh", "5.1kh" in the receptor card; "6,192 / 640 / 2" as one KPI; ROC-AUC and Brier to four decimal places; "72h Dose 445.1" with no unit; uppercase KPI labels turn "≤48h" into "≤48H" and would mangle "E. coli".

*Do.* Apply the number rules in [content-style.md](content-style.md#numbers-units-and-time). One figure per KPI. Units always visible and never compounded into invented symbols. Uppercase transforms removed from any label that can contain units, symbols or species names.

### P2. Headlines describe instead of tell

*Seen.* Chart and card titles name the dataset ("UK Annual Audited Storm Overflow Hours (2021–2025)"), and several charts repeat the card heading inside the plot.

*Do.* Each chart gets one declarative title that states what the data shows, a subtitle naming measure, unit, scope and period, and a source line. No duplicate titles inside the plot.

### P2. Loaded wording weakens the forensic case

*Seen.* "True Genuine Outfall Mins", "100% False-Alarm Outfalls", "Forensics", scare-quoted "Non-Impacting".

*Why it matters.* The site's findings will be contested. Neutral, exact wording is harder to dismiss than emphatic wording. The numbers do the persuading.

*Do.* Use operational descriptions: "Outfall minutes after de-duplication", "Outfalls where every recorded event was a telemetry artefact", "Discharges classed as non-impacting by the company". Keep quotation marks only for verbatim terms and attribute them.

### P2. Small and hard-to-read controls

*Seen.* Explain buttons measure 16 × 16 px. Table headers on the live company table are rotated vertically. Chips rely on fill colour alone to show the pressed state.

*Do.* Minimum 24 × 24 px targets (44 px on touch). Horizontal, wrapped, abbreviated headers with full names in `title` and the glossary. Pressed chips gain a tick or outline as well as fill.

### P3. Timeline and snapshot times disagree without explanation

*Seen.* The snapshot pill read 20 Dec 2026, 09:04 GMT while the timeline's latest frame read 19 Dec 2026, 13:00 GMT. The cause was not investigated in this review.

*Do.* Show each layer's own data time next to it, and explain any lag in the dock's explain popover.

### P3. No copy-ready output for reuse

*Do.* Add "Copy chart as image", "Copy citation" and "Copy link to this view" to each chart and to the outfall drawer, including title, source line, date and permalink.

## Roadmap

The order follows risk first, then reach.

1. **Correctness and trust.** Remove duplicate panel. Evidence tiers on all modelled layers and figures. Neutral "not discharging". Per-monitor default on trends.
2. **First visit.** Plain title and purpose line. Place search. Map on screen at every width. Question-led tab names.
3. **Control load.** Where / What / Map settings grouping. Bottom sheet on mobile.
4. **Consistency.** Semantic colour tokens, number formatter rules, label casing, declarative chart titles.
5. **Reuse.** Copy chart, citation and link. Per-place summary pages.

### Future academic research: coastal dispersion validation

The land-safe screening model deliberately remains simpler than a coastal
circulation model. A future academic workstream should review published
Lagrangian and Eulerian coastal transport methods, higher-resolution coastline
and bathymetry inputs, estuarine boundary handling, and uncertainty reporting.
It should benchmark the observatory's 2D puffs against a nested hydrodynamic
model and, where available, drifter tracks, ADCP/current observations and
coastal microbial samples. Reported outcomes should include coastline-centre
violations, spatial hit rate, concentration-rank correlation, uncertainty
bands and known failure modes in harbours and narrow channels. A model upgrade
should be published only with explicit validation and a statement of the
coastal regime in which it is supported; the public layer should remain a
screening estimate until then.

### Progress

- 21 Dec 2026: strategic usability review in [ux-review-2026-12-21.md](ux-review-2026-12-21.md), judged against new personas and tasks in [personas-and-tasks.md](personas-and-tasks.md). Its roadmap (Phase 0 trust bugs first) is the next UX priority list.
- 21 Dec 2026: coastal plume model v2 ([plume-model.md](plume-model.md)). Plumes drew over land for three reasons: blurred circles of radius σ around water centres, a browser-side centroid average in cumulative mode, and a 1 km generalised coastline that classed Hayling Island as sea and Langstone Harbour and Southampton Water as land. Puffs are replaced by particles with reflecting boundaries on a 100 m OpenStreetMap shoreline mask, and the map draws a water-masked field. Exports report `land_cells_nonzero` (must be 0), `forcing_tier` and `shoreline_contacts`. Next: validation against EA bathing-water samples (phase 2 in plume-model.md).

- 20 Dec 2026: duplicate River Linkage panel removed. Trends opens on per monitor. "Not discharging" uses the neutral `--status-idle` token on the map, chips, keys and company table. The map key groups model layers under "Model estimates" with a relative-index ramp. The basins column reads "72 h model load" with an explanation. Model layers stay on at first load by decision; [data-visualisation.md](data-visualisation.md#defaults) now says so and sets the conditions that go with it. Step 1 is complete.
- 20 Dec 2026: Step 2 complete. Header now leads with "UK Storm Overflow Observatory" and a one-sentence purpose line, moving `csodata v2` to the new footer and citation line. Tabs renamed to question-led labels (Right now, Places & areas, Trends 2021–25, Can the data be trusted?, Coastal waters, Southern Water 2020–23 audit, Methods and data) while keeping all existing hash routes. Live view breakpoint aligned to 1280 px: below 1280 px the page shows a one-line count summary with a "Filters (n active)" sheet button, place search, and the live map at 58–60 dvh before the full KPI cards and tables; map key and timeline default to collapsed on mobile so the dock stays under 30% of map area. Verified in light and dark themes at 375, 768, 1280 and 1600 px with 0 duplicate IDs and 0 console errors.
- 20 Dec 2026: Steps 3–5 landed in commits `56e185c`, `cb38935` and `b3f3b84` (filter tiers, chip ticks, neutral clusters, sentence case labels, dark MapLibre controls, 0 TS hex literals, timeline freshness timestamps, and place copy/cite/methods links).
- 21 Dec 2026: Information architecture & screen-space redesign approved. Added `#overview` as the lightweight default landing route (~109 KB), consolidated navigation into a slim single-row header (`Overview`, `Live map`, `Places`, `Research ▾`, utility `Menu`), deferred ~34 MB of GeoJSON/timeline bundles until entering `#live` (with intent prefetch on hover/focus), and narrowed the `#live` desktop sidebar to a collapsible `340 px` drawer (`Filters` / `Companies` / `Basins`). Updated standing layout rules in `design-language.md`, `review-checklist.md` and `AGENTS.md` to match.

Each step should land with the checklist in [review-checklist.md](review-checklist.md) passing.
