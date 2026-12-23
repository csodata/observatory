# Design language

The rules for how the observatory looks and behaves. Read [purpose-and-audiences.md](purpose-and-audiences.md) first. Wording rules are in [content-style.md](content-style.md); chart and map rules in [data-visualisation.md](data-visualisation.md).

Where this document and the current code disagree, this document describes the target. Move code towards it when you touch that area; do not add new code that moves away from it.

## Principles

1. **Answer first, then evidence, then method.** Every view opens with the plain answer. Precision is one deliberate action away, never in the way.
2. **Never imply safety.** The site shows discharges and gaps in the record. It does not certify water as clean. No colour, icon or phrase may suggest that it does.
3. **Show the kind of evidence.** A reader must always be able to tell a measurement from a derivation, an official return or a model.
4. **Every number has a denominator, a unit and a time.** A figure without all three is incomplete.
5. **Neutral voice, exact claims.** The data carries the argument. The interface stays calm.
6. **One meaning per signal.** A colour, shape or icon means one thing everywhere on the site.
7. **Reproducible by anyone.** Every figure reaches its formula in one click and its raw data in two.

## Progressive disclosure ladder

Every figure, chart and layer sits on this ladder. Each rung must exist before the next is added.

| Rung | What the reader sees | Where it lives today |
| --- | --- | --- |
| 0. Answer | One plain sentence or status ("Discharging for 6 h 20 m") | Card heading, drawer title, KPI label |
| 1. Evidence | The figure with denominator, unit, time window and evidence tier | KPI value and `kpi-sub`, table cells, chart |
| 2. Explanation | Summary, rule/formula, caveat | `explainBtn(key)` popover from `glossary.ts` |
| 3. Method | Full method write-up with references | Methods tab anchors (`methodAnchor`) |
| 4. Data | Download and a query that reproduces the figure | Methods tab downloads and DuckDB block |

Rules:

- Any new metric needs a `GLOSSARY` entry with `summary`, `formula` and, if there is any known limitation, `caveat`. Add `methodAnchor` when a method section exists.
- Rung 0 never contains a formula, a threshold or an abbreviation that has not been introduced.
- Rung 2 is reached with the explain button placed directly after the label it explains. One explain button per concept per card.

## Evidence tiers

Every figure, chart, table column and map layer belongs to exactly one tier.

| Tier | Meaning | Examples | Visual treatment |
| --- | --- | --- | --- |
| **Observed** | Taken directly from a company or agency feed at a known time | Current monitor status, last event start/end, rainfall gauge readings | Solid marks, status colours allowed, no tag needed |
| **Derived** | Deterministic rule applied to observed data | Reconstructed events, EA 12/24 h counts, dry-day class, tidal cycles spanned | Solid marks, neutral or categorical colours, tag "Derived" in explain popover |
| **Reported** | Taken from an official annual return or regulator dataset | EA/NRW/SEPA annual spill hours, EDM uptime | Solid marks, tag "Annual return" with year in subtitle |
| **Modelled** | Estimated by a statistical or physical model | River load, coastal plume field, model particles, dose, ML probabilities and suspected false positive/negative hours | Dashed outlines or hatching, reduced opacity, modelled ramp only, visible tag "Model estimate" |

Rules:

- Modelled outputs never use status colours.
- Modelled values never appear as a bare number. They carry a relative unit ("relative CSO-hour index") or a probability, plus the tag.
- A chart that mixes tiers distinguishes them in the legend by both line style and label.
- The tier tag is text, not only a style, so it survives screenshots, screen readers and greyscale printing.

`tierTag(tier)` in `web/src/format.ts` writes every tag. Do not write the markup by hand. Observed and Reported are neutral grey, Derived is blue, and Modelled has the model colours and a dashed border. A tag without its own class must never fall back to the model colours.

## Colour

Colour is semantic. Pick the role first, then the token. Never write a hex value or `style="color:..."` in `main.ts`, `map.ts` or `charts.ts`; add or use a token in `style.css` and read it with `getComputedStyle` where MapLibre needs a literal.

### Status palette (observed monitor state only)

| Role | Target token | Current token | Target appearance | Notes |
| --- | --- | --- | --- | --- |
| Discharging | `--status-discharging` | `--red` | Saturated red, filled, same base radius as other monitor states | Highest visual weight comes from status colour, not circle size |
| Recent ≤48 h | `--status-recent` | `--amber` | Amber, filled | Second weight |
| Not discharging | `--status-idle` | `--status-idle`; badges `--badge-idle-*` | Neutral grey-blue, small, low contrast with the base map | Must not read as "safe". Not green, not teal |
| Offline / no data | `--status-offline` | `--purple` | Hollow ring, dashed in the key | Reads as "unknown" |

Status hues are used only for monitor status: map points, status chips, status badges, status count KPIs and status count table cells. They are not used for other KPIs, chart series or model layers.

A monitor missing from the latest poll of its company has no current status, whether the feed left it out or could not be read.

- Show it as Offline / no data, with the time its feed last listed it and its status then (`lo`, `los`). Never show it as not discharging, and never drop it without saying so.
- Where offline monitors are counted for a company or the UK, say how many of them were missing from the poll. The gap may be ours and not the company's.
- "None discharging" covers only monitors with data: "None of the 14 monitors with data discharging".

*Why (23 Dec 2026):* a Yorkshire Water poll missed 548 of 2,177 monitors, and they vanished from the map without a message.

### Interaction palette

| Role | Token | Use |
| --- | --- | --- |
| Accent | `--accent`, `--accent-fg` | Links, focused and selected controls, active tab, primary button |
| Focus ring | `--focus` (to add) | 2 px outline, 2 px offset, on every focusable element |

Clusters are not interactive in the "selected" sense and should use a neutral fill (`--cluster-fill` set to a mid grey in both themes) with the count in default text colour.

### Categorical palette (receptor types, companies, sectors)

Use `RECEPTOR_COLORS` and future categorical maps from one source module. Categorical palettes must not contain the status red or amber. Check them for colour-vision deficiency (deuteranopia and protanopia) before merging. Do not exceed eight categories in one view; group the remainder as "Other".

Weather classes use `--wx-*` (`WEATHER_COLORS` in `format.ts`): blues for rain, sand for dry, violet for the infiltration tail. Both theme sets pass the lightness, colour-blindness and contrast checks, and sit apart from the status colours.

### Modelled ramp

One sequential ramp for all modelled intensity (river load, plume concentration, dose). Suggested: a perceptually uniform single-hue-family ramp such as a blue-to-violet or cividis-like sequence. It shares no hue with the status palette. Add tokens `--model-0` to `--model-4` and use them in `map.ts` paint expressions and in the key.

### Theme parity

Every token is defined in the dark root, the `[data-theme="light"]` block and the `prefers-color-scheme: light` block. Today these blocks are hand-copied; when adding tokens, add them to all three, or refactor to a single light definition shared by both selectors.

Contrast: body text and figures at least 4.5:1 against their surface; large figures and non-text marks at least 3:1. Check both themes. Small status-coloured text, such as counts in a table, uses `--status-recent-text` and `--status-offline-text`, because the map colours fall short of 4.5:1 in one theme each.

## Typography

- System font stack, as now. Tabular figures (`font-variant-numeric: tabular-nums`) on every KPI value, table cell and axis label.
- Scale (rem): 0.8125 caption, 0.875 small, 1 body, 1.125 card title, 1.375 section title, 1.75 KPI value, 2.25 page title. Do not add sizes between these.
- Labels use sentence case. Do not apply `text-transform: uppercase` to any label that can contain units, symbols, species names or abbreviations ("≤48h", "E. coli", "m³/s"). If small caps are wanted for KPI labels, use letter spacing and weight, not case transformation.
- Line length for prose 60 to 80 characters (`max-width: 70ch`).

## Layout

### Header and navigation

- Keep the persistent top bar to a single slim row (~52–56 px tall). Never repeat read-once introductory prose on every tab.
- Group primary tasks (`Overview`, `Live map`, `Places`) directly in the bar. Put analytical studies and reference docs (`Trends 2021–25`, `Can the data be trusted?`, `Coastal waters`, `Southern Water 2020–23 audit`, `Methods and data`) under a single `Research` disclosure menu, and utilities (theme, copy citation, downloads) under a compact `Menu` disclosure.
- On narrow viewports (`<900 px`), collapse navigation and utilities into a slide-down menu so no tabs hide off-screen in a horizontal scroll strip.
- Opening another view adds a history entry, so Back returns to the last one. Changing a setting within a view replaces the entry.

### Overview / landing view (`#overview`, default route)

- Bare `/` loads `#overview` with a lightweight bundle (~110 KB) so first-time visitors get an answer fast without downloading the ~34 MB map and transport timeline up front.
- Sections in order: one sentence on what a storm overflow is and why it exists, concise one-sentence purpose line (both `max-width: 65ch`), place search + "Locate me", primary "Open live map" action, four Observed status KPI cards (never implying safety), full 11-company coverage table (clicking jumps to `#live?company=...`), two-column national context (5-year per-monitor trend headline + receiving-water breakdown), notable events strip, and cards linking into `Places` and `Research`.
- Existing deep links (`#live?...`, `#places?...`, `#trends`, `#forensics`, `#coastal`, `#reaudit`, `#methods`, `#entity/...`) keep resolving straight to their target view.

### Live view (`#live`)

- The map is the primary artefact and is visible at load at every width.
- The page never scrolls. The map fills whatever the controls leave.
- Controls answer three questions, and each has one place. Put a new control where its question is answered. Do not add a general "settings" group.

| Question | Place | Holds |
| --- | --- | --- |
| Which monitors? | Filter bar | Status buttons with counts, company, water type, name, flags |
| What am I looking at? | Key and layers | What colour shows, and a tick box on the row of each layer |
| When? | Timeline (spread estimate only) | Play, speed, hours shown, step, hour. Nothing that is not about time |

- The status buttons are the summary, the filter and the key for live status. With all shown, none is pressed. Pressing one shows only that status, and pressing others adds them. Each count respects every filter except status. Their dots are hidden when colour shows something else.
- At 1100 px and above: the filter bar is always visible above the map, the key floats on the map and is open by default, and `Lists` (companies, river basins) opens beside the map and is closed by default. Open and closed states persist in `localStorage`.
- Below 1100 px: status buttons in one row that scrolls sideways, then the map, then a bottom bar with `Filter (n)`, `Key and layers` and `Lists`. Each opens a sheet of at most half the screen with no backdrop, so the map updates in view. One sheet is open at a time, and a sheet and the monitor details never overlap.
- With the lists closed, the key and timeline together cover no more than 30% of the map at 1280 × 720 and above.
- A filter set by a link or in the key is always named in the filter bar with a way to remove it.
- The header search moves the map while this view is open. There is no second search box.

*Why (22 Dec 2026, replacing the collapsed panel and its "Map settings" group):* that group held colour, layers and grouping two clicks deep, inside the filters. On phones it opened outside the screen. See [ux-review-2026-12-21.md](ux-review-2026-12-21.md#progress).

### Analysis views (trends, data quality, coastal, audit)

Each section follows the same order:

1. Section title (declarative) and one-line scope: who, where, when, n.
2. KPI row: at most five cards, one figure each.
3. Primary chart.
4. Supporting tables.
5. "How this was made" link to the methods anchor and the relevant download.

### Spacing

Use a 4 px base and the steps 4, 8, 12, 16, 24, 32, 48. Cards have 16 px padding on mobile and 20 px from 768 px up.

## Components

| Component | Rule |
| --- | --- |
| KPI card | Label (sentence case, explain button after it), one value, one sub-line carrying denominator or time window, optional tier tag. Value colour is default text unless the value is a status count |
| Chip (toggle) | Shows pressed state by fill *and* a tick or outline. `aria-pressed` always set. Label is a noun phrase |
| Segmented control | For mutually exclusive views of the same data (Totals / Per monitor). `role="radiogroup"`, one default that matches the recommended reading |
| Explain button | At least 24 × 24 px hit area (44 px on touch) even if the glyph is smaller. Placed after the label. `aria-label="Explain <term>"` |
| Popover | Title, summary, "Rule / denominator", caveat, tier, "Read the method" link. Escape closes and returns focus |
| Drawer (outfall detail) | Status sentence first, then timings, then receiving water, then upstream/downstream context, then links (permalink, copy citation, company page) |
| Table | Horizontal headers, wrapped and abbreviated if needed, with full names in the glossary. Numbers right-aligned with tabular figures. Sortable columns show the current sort in text for screen readers. On a phone, the columns the table is about show without scrolling sideways; a lesser one can fold into the first (`wide-only`, `narrow-only`) |
| Empty state | Says what is missing, why, and what to try ("No EA samples cached for 2021–2023. Run `csodata sync-ea`" for developers, "No bathing water samples in this period" for the public) |
| Loading state | Names what is loading. Never leaves a KPI showing a zero while loading |

## Motion

- Map fly-to and timeline playback only. No decorative animation.
- Respect `prefers-reduced-motion`: jump instead of fly, step instead of animate playback.

## Accessibility baseline

WCAG 2.2 AA. In particular:

- Unique IDs in the document.
- No information by colour alone: status also by shape or label, pressed state also by mark, tiers also by text.
- Every chart has a text alternative: a summary sentence plus the data table it was drawn from.
- Keyboard: every control reachable, visible focus, Escape closes popovers and drawers.
- Map: provide the list or table equivalent of what the map shows for the current filter.
