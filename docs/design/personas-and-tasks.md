# Personas and tasks

Who uses the observatory, what they are trying to get done, and the steps each task should take. Use it alongside [purpose-and-audiences.md](purpose-and-audiences.md), which sets out the site's aims and the eight questions. This document turns those audiences into people with tasks, so a change can be judged by whether it makes a named task shorter, clearer or more trustworthy.

Cite tasks by ID in pull requests (for example "serves T1.1 and T4.2").

## The principle

The primary users are members of the public and academics who want detail. Access should be easy. The content should not be dumbed down.

In practice, every view leads with a plain answer. The precise version (formula, denominator, raw data, model limits) sits one deliberate action away. Expert detail is moved behind a disclosure when it slows the plain answer. It is never removed.

## Primary personas

### P1. Local water user

A swimmer, surfer, paddler or angler who uses one or two stretches of water. Usually on a phone, often at the water's edge. Does not know the name of the outfall, the water company's asset code or what EDM stands for.

- **Aim:** decide whether to go in today, or understand why the water looked or smelled wrong.
- **Done looks like:** a plain status for their place, how long since anything nearby discharged, and whether anything upstream is discharging. Nothing on screen suggests the water is safe.
- **Depth:** headline first. Will open an explanation if a term is unfamiliar.

| ID | Task | Target steps |
| --- | --- | --- |
| T1.1 | Find the current status for my beach, river stretch or town | Search, choose place, read status (3) |
| T1.2 | See when the nearest discharge last stopped | Visible on the place result without scrolling (0 extra) |
| T1.3 | See what is discharging upstream or into the same water | One action from the place result (1) |
| T1.4 | Come back tomorrow and get the same answer quickly | Open a saved link (1) |

### P2. Campaigner or local group volunteer

Works on one river, beach or town over months. Comfortable with spreadsheets. Builds evidence for consultations, councillors and the press. Knows some of the outfalls by name.

- **Aim:** build a defensible case about one place.
- **Done looks like:** every monitor on their river with its history, the data-quality flags that apply, and a table they can export and cite.
- **Depth:** evidence. Reads methods when a figure is challenged.

| ID | Task | Target steps |
| --- | --- | --- |
| T2.1 | List every monitor on my river or in my area | Search place, open its page (2) |
| T2.2 | See the multi-year history for each monitor | One action from the list (1) |
| T2.3 | Find offline-in-rain, dry-day and other data-quality evidence for my place | Visible on the place page (0 extra) |
| T2.4 | Export the table I am looking at | One action (1) |
| T2.5 | Compare my place with a neighbouring one | Two actions from my place page (2) |

### P3. Journalist

Works to a deadline. Needs one figure that will stand up, a chart that can be reused, and a line to attribute it. Often arrives through a link someone sent.

- **Aim:** a defensible figure and a reusable chart.
- **Done looks like:** a headline figure with its denominator and time window, a chart with title, source line and date, a citation and a permalink.
- **Depth:** headline and evidence. Checks the method before publishing.

| ID | Task | Target steps |
| --- | --- | --- |
| T3.1 | Get a headline figure with denominator and time window | On the landing page or the analysis page (0 to 1) |
| T3.2 | Rank companies or constituencies fairly | One page, per-monitor by default (1) |
| T3.3 | Copy a chart, its citation and a link to the view | One action each (3) |
| T3.4 | Check how a figure was made before publishing | Explain, then method (2) |

### P4. Academic researcher or student

Works in hydrology, environmental science, public health, data science or policy. Wants to reproduce, extend or teach from the data. Will read a schema. Will cite a version.

- **Aim:** reproduce a figure, extend the analysis, or use it as a teaching case.
- **Done looks like:** the rule and formula behind any figure, the raw and filtered data with a schema, a fixed version to cite, and a clear statement of model limits and validation.
- **Depth:** method and data.

| ID | Task | Target steps |
| --- | --- | --- |
| T4.1 | Find the rule and formula behind a figure | Explain (1); method section (2) |
| T4.2 | Download raw data, and data filtered to my selection, with a schema | Two actions (2) |
| T4.3 | Cite a fixed dataset version | Citation includes version or DOI (1) |
| T4.4 | Understand model limits and validation status | From any model layer (2) |
| T4.5 | Get a per-monitor time series | From the monitor (2) |

### P5. Councillor, MP or policy officer

Represents an area. Needs to compare it fairly with others and quote a caveat that will survive scrutiny.

- **Aim:** compare my area fairly and quote it.
- **Done looks like:** my constituency ranked per monitor, a trend that allows for more monitors being installed, and a plain caveat.
- **Depth:** headline and evidence.

| ID | Task | Target steps |
| --- | --- | --- |
| T5.1 | Compare my constituency with others, per monitor | Search, open place, see rank (3) |
| T5.2 | See the trend allowing for coverage growth | On the place page (0 extra) |
| T5.3 | Copy a plain caveat to quote | On the place page (1) |

## Secondary persona

### S1. Regulator or water company analyst

Reads the site to check or contest a claim. Will look for any figure that cannot be reproduced.

| ID | Task | Target steps |
| --- | --- | --- |
| S1.1 | Find the exact rule, threshold and timestamps behind one event | From the monitor (2) |
| S1.2 | Identify the source feed and its version for a figure | From the method or citation (2) |

## How the personas pull against each other

P1 wants fewer controls and plainer words. P4 and S1 want precision and reproducibility. These are resolved by layering, never by choosing one audience: the plain answer leads, and the expert version is one action away (see [design-language.md](design-language.md#progressive-disclosure-ladder)).

P3 and P5 often arrive by shared link and see only the page they were sent. Every deep-linked page must work on first load, without the visitor having passed through another view.

## Using this document

- Name the persona and task IDs a change serves in the PR description.
- If a change adds a step to any task, say which and why.
- When tasks change, update this document and the friction table in the latest UX review.
- The current judgement of the UI against these tasks is in [ux-review-2026-12-21.md](ux-review-2026-12-21.md).
