# Data visualisation

Rules for maps, charts and tables. Colour roles and tokens are defined in [design-language.md](design-language.md#colour); wording in [content-style.md](content-style.md).

## Choosing a form

| Question | Form |
| --- | --- |
| Where is it happening? | Map, with a table equivalent |
| How has it changed over years? | Column chart for annual values (one bar per year); line only for continuous time |
| How do places compare? | Sorted horizontal bar chart or sorted table, per-monitor by default |
| What share of a whole? | Single stacked bar with labelled segments. No pies or donuts |
| When in the day? | Column chart by hour, shared y-axis when comparing groups, as percentage of each group's daily total |
| When, day after day? | Day-by-hour strip: one row per day, midnight to midnight in UK time |
| How did it move down a river? | Time across and distance from the sea up, with recorded discharges as solid bars over modelled shading |
| How good is a model? | Calibration plot or a small table of metrics with plain-language interpretation. Not a lone AUC figure |

## Charts

### Anatomy

Every chart has, in this order:

1. **Title**: declarative, states the finding.
2. **Subtitle**: measure, unit, scope, period, normalisation ("Spill hours per monitor, England, Wales and Scotland, 2021–2025 annual returns").
3. **Plot** with direct labels where possible instead of a separate legend.
4. **Annotations** for anything that changes interpretation (coverage expansions, method changes, missing years).
5. **Source line**: dataset name, tier, build date. Example: "Source: EA, NRW and SEPA annual returns (Reported). Built 20 Dec 2026."
6. **Explain button** after the subtitle linking to the glossary entry.

The title appears once. Do not repeat the card heading inside the plot.

### Rules

- Column and bar charts start at zero. Line charts may not, if the axis is labelled clearly.
- Default normalisation is the one the methods recommend. For multi-year UK comparisons that is per monitor.
- Highlight the series the title is about; render context series in muted neutral.
- Label values directly when there are 12 or fewer marks. Otherwise rely on axis and hover.
- Hover and keyboard focus show the exact value with unit and denominator (already in `charts.ts`; keep it).
- Every chart has a visually hidden summary sentence and a "Show data" toggle revealing the table it was drawn from.
- Status colours appear in charts only when the series *is* a monitor status count.
- Modelled series use the modelled ramp and a dashed or hatched style, with "Model estimate" in the legend label.
- Draw a chart at the width it is shown at, so its text stays 11 px or more on a phone and does not balloon on a desktop. `mountBarChart` in `charts.ts` does this for bar charts. Do not scale a drawing of fixed size.

### Counts that use different methods

English and Welsh annual returns count spills with the 12/24 h method and give the share of the year each monitor worked. Scottish Water gives the number of events and the days with data. This serves T3.2, T4.1 and T5.1.

- Never add the two counts, rank them in one order or test Scottish events against the 40-spills threshold. They are separate fields in every export.
- Say "events" or "days with data" beside each Scottish figure (`countCell`, `countPhrase` and `workingCell` in `annualCounts.ts`).
- A UK total of spill counts covers England and Wales, and its label says so. Hours cover all three nations.
- Where no monitor reported a measure, show "—", never 0.

### Rainfall beside annual figures

Annual discharge charts on monitor, place and company pages carry a strip of UK rainfall under the years (`rainDiffs` in `mountBarChart`). Hours fall in dry years and rise in wet ones, and [Schellart et al. 2025](https://doi.org/10.2166/wst.2025.105) advise showing rainfall wherever spill figures appear.

- The strip has its own title and baseline. It is never a second y-axis on the discharge plot.
- It is drawn in muted neutral, because it is context and not the subject.
- Labels say "9% above" where there is room, and "+9%" in narrow columns.
- A sentence under the chart gives the latest two years in words, says the figure covers the whole UK, and credits the Met Office.
- A year with no figure shows "—".

### Charts read by pointing at a place in them

The river time-and-distance chart (`riverHours.ts`) and the day-by-hour strip (`dayStrip.ts`) hold too many marks to give each one a tab stop.

- The whole plot is one tab stop. Arrow keys move the reading, Escape clears it, and a line above the plot says it in words.
- What was recorded is drawn in solid text colour or the accent. What a model works out is shaded in the model colours, in the same steps as the live map.
- Time with no data is hatched. A blank never stands for "not known".
- Tables below hold the same data.

## Map

### Layers and hierarchy

Draw order, top to bottom, and the weight each gets:

1. Selected outfall (accent ring)
2. Discharging monitors: same base circle size as other monitor states, status red, never clustered
3. Recent ≤48 h: amber, medium
4. Offline: hollow ring
5. Not discharging: small, neutral, low contrast. Clustered
6. Clusters: neutral fill, count label in default text
7. Modelled layers (river load, coastal plume field, model particles): modelled ramp, below all observed points, reduced opacity, dashed outlines where shapes are drawn. The coastal plume field is a hatched raster drawn only on water cells of the 100 m shoreline mask (see [plume-model.md](plume-model.md)). Zoomed out, where a cell covers less than two screen pixels, the hatch cannot be made out and is left off at the same average strength. No modelled layer may draw on land
8. Rain (observed, Met Office radar): a smoothed picture of the 5 km grid, below the modelled layers. Rain may cover land
9. Base map

Observed points always draw above modelled layers, so a model estimate never hides a measurement.

### Encoding

- Monitor-state points use a shared circle radius. Size may encode a separately keyed measure only when the control and key explicitly state that measure; do not use size to imply that a discharging monitor is more spatially extensive.
- Do not encode by size and colour at once for the same variable.
- Base map labels must remain legible above model layers; reduce model opacity rather than hide labels.

### Timeline length

The timeline opens on the last 8 days. "Last 72 h" leaves out the hours before those (`span=recent` in the URL).

- The earlier hours are a second set of files, fetched only once the spread estimate is on. The map shows the last 72 hours first and stays usable, with the size shown, while they load. An hour that the reader has moved to is kept. Monitors (observed) does not fetch them.
- The timeline never starts before the first poll (19 December 2026). Most discharges before it are unknown, and an empty map would read as a quiet one. Until eight days have been polled the option names its start: "Since 19 Dec".
- Contributors, rankings, reach peaks and the exposure of bathing waters always cover the last 72 hours, and say so. Changing the timeline does not change them.
- Cumulative mode adds up from the first hour shown, and the hover text names that hour.
- If the earlier files are missing or come from another build, the timeline stays at 72 hours and says that they could not be loaded. Never show an hour with another hour's plume.

### Rain

Rain is drawn only in model mode, for the hour on the timeline.

- Draw it as a smooth image. Do not draw grid cells: hard edges that switch each hour read as events.
- Cross-fade between hours for no longer than the gap between them, and not at all under `prefers-reduced-motion`. The fade is visual only. Never show an in-between value as a figure.
- Dry areas are clear. Hours without radar are clear too, and the key says "No radar data for this hour". Missing is never shown or worded as dry.
- Rain uses the `--rain-*` ramp, never a status colour. The key gives the scale in mm, the grid size and the Met Office credit.

### Revised times colour mode

"Colour by: Revised times" marks monitors whose feed changed a discharge time after first reporting it (derived, `timestamp_revisions` in the glossary). It serves T2.3, T3.4 and S1.1.

- Colour shows the effect of the latest change: `--rev-shorter`, `--rev-longer`, `--rev-moved`, `--rev-withdrawn`. None is a status colour. Shorter and withdrawn are rings and the others are filled, so the effect does not depend on colour alone.
- Affected monitors are never clustered. All others are muted, and "None found" is never drawn or worded as good.
- The key states the period and the count out of the monitors shown. The list on "Can the data be trusted?" is the table equivalent.
- Describe the change and never a motive. Do not use "edited", "silent" or "tampered".
- Start times that move later are not shown. In 159 polls from 19 to 22 Dec 2026 they were mostly the next discharge, published late.

### Key (legend)

- The key is also the layer control ("Key and layers"). Each layer that can be switched has one row with its symbol, name, tick box and explain button. A layer that is off keeps its row, so it can be found.
- Rows that do not apply are not shown: spread estimate rows and rain appear only in model mode.
- "Colour shows" heads the key, with the colour rows for the chosen mode under it. In live status the status buttons above the map are the colour key, and the key says so.
- Fault reason and monitor age rows can be selected to show only those monitors.
- States the evidence tier of each group: "Model estimate", "(observed)", "(reported)".
- Shows the modelled ramp with its relative unit and the time window it covers.
- What the estimate shows (persistent, E. coli, spill count, 2025 annual) sits above the ramp, because it changes what the ramp means.

### Defaults

- The live map has two modes: **Monitors (observed)** and **Spread estimate (model)**. It opens in observed mode with all statuses visible and no model layers. Model layers (river load, coastal plumes, particles) and the transport timeline appear only in model mode, and their controls are shown only there. The URL records the mode (`mode=model`).
  - *Why (21 Dec 2026, replacing the 20 Dec decision to show model layers at first load):* separating evidence tiers by mode stops a screening estimate being read as a measurement more reliably than styling alone, and it removes the timeline and model controls from the first view for people who came to check a monitor. See [ux-review-2026-12-21.md](ux-review-2026-12-21.md), finding 9.
- In model mode the key must show the "Model estimates" group with its relative-index ramp, and model layers stay below observed points at reduced opacity.
- When a filter yields no monitors, the empty overlay says which filter excludes them and offers reset.
- Fly-to respects `prefers-reduced-motion`.

### Table equivalent

For any map filter, the outfall list (or company table) shows the same set. Screen reader users and anyone who prefers a list must reach the same information.

## Tables

- Sorted by the column the section is about, with the sort shown.
- Horizontal headers. Abbreviate with the full term in the glossary and in `title`.
- Numbers right-aligned, tabular figures, consistent decimals within a column.
- Units in the header, not repeated in every cell: "Spill hours (h)".
- Rows link to the map or drawer where a location exists. The affordance is stated in the card hint ("Select a row to show it on the map").
- Colour in a cell only for status counts, using the status token, and the column header names the status so colour is never the only cue.

## Copy and reuse

Every chart and the outfall drawer should offer:

- Copy link to this view (hash route with filters).
- Copy citation: product name, dataset, build date, URL, and the paper DOI.
- Download image: PNG including title, subtitle, source line and date.
