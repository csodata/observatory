# Content style

How the observatory writes: labels, headlines, explanations, numbers and claims. Visual rules are in [design-language.md](design-language.md).

## Voice

- **Plain.** Write for a reader who swims in the sea, not for a reviewer. Introduce every technical term the first time it appears in a view, or link it to the glossary.
- **Neutral.** State what the data shows. Do not characterise intent. "Southern Water classed 121 discharges as non-impacting; each lasted at least one full tidal cycle" is stronger than any adjective.
- **Exact.** Name the measure, the scope and the period. "Spill hours per monitor, England, 2025 annual return" rather than "spills last year".
- **Calm.** No exclamation marks, no alarm words ("shocking", "massive"), no emoji in data views.

## Naming

| Use | Avoid | Why |
| --- | --- | --- |
| Storm overflow | CSO (unless defined on the page) | Public term used by government and press |
| Discharge, spill | Dump, release | "Discharge" is the regulatory term; "spill" is accepted shorthand |
| Monitor, outfall | Asset, EDM (unless defined) | What a member of the public would call it |
| Water company | WaSC | Abbreviation only after first use |
| Not discharging | OK, clear, safe | No implication about water quality |
| Offline, no data | Down, broken | Neutral, does not assign fault |
| Model estimate | Prediction, forecast (for transport and plume layers) | These are screening estimates of past and present, not forecasts |
| Outfalls where every event was a telemetry artefact | 100% false-alarm outfalls | Describes the rule, not a verdict |
| Minutes after de-duplication | True genuine minutes | Describes the operation applied |
| Data quality | Forensics | The question a reader has, not the activity we perform |

Product name: **UK Storm Overflow Observatory**. "csodata" is the software and dataset name; use it in citations, downloads and on the Credits and sources page (`#credits`). The site has no footer.

## Labels and headings

- Sentence case everywhere: "Recent discharges (last 48 h)", not "Recent Discharges (Last 48H)".
- Tabs and section titles name a question or a plain topic ("Right now", "Can the data be trusted?").
- Chart titles are declarative and state the finding the chart supports: "Spill hours per monitor fell in 2025 after three years of growth". The subtitle carries measure, unit, scope and period. The source line names the dataset and its date.
- Control labels are nouns for filters ("Water type"), verbs for actions ("Reset filters", "Copy link").
- Placeholder text is never the only label.

## Explanations (glossary entries)

Every entry in `web/src/glossary.ts` has:

| Field | Content | Length |
| --- | --- | --- |
| `title` | The term as it appears on screen, in sentence case | 2 to 6 words |
| `summary` | What it means for the reader, in plain words, no formula | 1 to 2 sentences |
| `formula` | The exact rule, with thresholds, units and the field names a researcher would query | As long as needed |
| `caveat` | Known limits, exclusions, what it does not show | 1 to 2 sentences, omit only if there are none |
| `methodAnchor` | ID of the methods section | Required once the section exists |

Summaries do not repeat the title. Formulas use the same field names as the exports (`status_code`, `latest_event_end_utc`). Caveats name the direction of any bias ("undercounts short spills between polls").

## Numbers, units and time

### Numbers

- Thousands separator always: 18,664.
- Large values in words with one decimal place in headings: "2.4 million hours". In tables, full figures with separators.
- Never invent unit prefixes. Write "2.38 million hours" or "2,380,000 h", never "2.38Mh" or "186kh".
- Percentages to one decimal place at most; whole numbers when above 10% and the precision adds nothing. Always with the denominator nearby: "81 dry-day events (1.2% of 6,915 weather-matched events)".
- Model scores to two decimal places (ROC-AUC 0.82, Brier 0.07) unless the comparison needs more.
- One figure per KPI. Split "6,192 / 640 / 2" into a small chart or three labelled values.
- Show "—" for unavailable values, with the reason in the explain popover. Never show 0 for "not loaded" or "not measured".

### Units

- A space between number and unit: "12 h", "5.0 km", "0.25 mm", "cfu/100 ml".
- Hours "h", minutes "min" in tables; "hours" and "minutes" in prose.
- Durations use `formatDurationMs` style: "6 h 20 min", "2 d 3 h".
- Relative model units are named on first use in each view: "relative CSO-hour index (no physical unit)".

### Time

- All times in UK local time with the zone shown: "20 Dec 2026, 09:04 GMT". Use `formatUkDateTime`.
- Relative age next to absolute time where recency matters: "09:04 GMT (2 h ago)".
- Periods are explicit: "2021–2025 annual returns", "last 72 h to 19 Dec 2026, 13:00 GMT". Avoid "recently", "this year" without a date.
- Each layer or dataset shows its own data time. Never let one timestamp imply freshness for another dataset.

## Claims and caveats

- A claim on screen must be reproducible from the downloads on the Methods page with the method described there.
- Comparisons across years use per-monitor figures unless the claim is explicitly about totals, and say so.
- When coverage changed during a period, the chart says so on the chart, not only in the methods.
- Quote a company's or regulator's term only when quoting, and attribute it: Southern Water classed these as "non-impacting".
- Modelled outputs are introduced as estimates every time they headline a view: "Model estimate: where discharges from the last 72 h may have travelled".
- Do not state causes the data cannot show. "Dry-weather discharge" is a classification; "caused by blockage" is not something the data shows.

## Accessibility of language

- Link text names its destination ("Read the dry-day method"), never "click here".
- `aria-label` text matches the visible label plus context ("Explain recent discharges").
- Avoid directional instructions that depend on layout ("on the right"); name the control.
