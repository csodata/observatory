# Purpose and audiences

This is the foundation for every other design document. If a proposed change does not serve one of the questions below, it needs a reason to exist.

## What the observatory is for

The observatory makes storm overflow (CSO) discharges across the UK visible, checkable and comparable. It grew out of a peer-reviewed study of Southern Water's coastal discharges (Ford, Boakes, Richardson & Owens, 2025). The site inherits that study's standard of evidence: every number on screen should be traceable to a rule, a source and a download.

Three aims follow from that:

1. **Show what is happening now.** Which overflows are discharging, which stopped recently, which monitors are offline.
2. **Show what the official record leaves out or distorts.** Missed short spills, offline blackouts in rain, dry-weather spills, double counting, timestamp edits, claims of "non-impacting" coastal discharges.
3. **Let anyone verify it.** Open methods, formulae on demand, raw exports and a DuckDB query path.

The second aim is the one no other public site does well. It deserves the most design care, because it is the part most likely to be quoted, challenged and cited.

## Audiences

| Audience | What they arrive wanting | What they need from us | Typical depth |
| --- | --- | --- | --- |
| Swimmers, surfers, paddlers, shellfish gatherers | "Is my stretch of water affected right now?" | A place search, a plain status, a time since the last spill, upstream context | Headline only |
| Journalists | A defensible figure and a chart they can reuse | Declarative headlines, denominators, a citation line, a permalink | Headline and evidence |
| Campaigners and local groups | Patterns for their river, beach or constituency | Filters by place, per-monitor comparisons, exportable tables | Evidence |
| Councillors and MPs | Their constituency compared with others | Constituency ranking, trend, plain caveats | Headline and evidence |
| Researchers | Method, data lineage, reproducibility | Formulae, model limits, raw files, schema | Method and data |
| Regulators and water companies | To check or contest a claim | Exact rules, thresholds, timestamps, source feed versions | Method and data |

The two ends of this table pull in opposite directions. The public needs fewer controls and plainer words. Researchers and regulators need precision and the ability to reproduce. The design resolves this with **progressive disclosure** (see [design-language.md](design-language.md#progressive-disclosure-ladder)): every view leads with a plain answer, and the precise version sits one deliberate action away.

Each audience is developed into personas with numbered tasks in [personas-and-tasks.md](personas-and-tasks.md).

## The questions the site must answer

Each section of the site should be able to name the question it answers. These are the core ones.

1. Is anything discharging near me right now?
2. How long has it been going, and when did it last stop?
3. Which water body does it reach, and is that a bathing or shellfish water?
4. Can I trust this monitor? Is it offline, and was it offline when it rained?
5. Is my area getting better or worse over time, allowing for more monitors being installed?
6. How does my company, river or constituency compare with others, per monitor?
7. Where does the official record undercount or overcount, and by how much?
8. How was this number made, and can I reproduce it?

## Success measures

A design change is an improvement when it makes one of these easier to observe:

- A first-time visitor can answer question 1 for a named place within 30 seconds, on a phone.
- Every headline figure shows its denominator and its time window without opening anything.
- Every figure can reach its formula in one click and its raw data in two.
- A journalist can copy a chart with its title, source line and date intact.
- Nobody mistakes a modelled output (plume, dose, ML score) for a measurement.
