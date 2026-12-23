# AGENTS.md

Guidance for coding agents working in this repository.

## Project

`csodata` is a Python lakehouse (`src/csodata/`) that polls UK water company storm overflow feeds, reconstructs discharge events and exports static data bundles. `web/` is the static observatory front end (Vite, TypeScript, MapLibre GL) that reads those bundles from `web/public/data/`.

## Unpublished work (mandatory)

This repository is public. Draft papers, their analysis, figures and notes live in `private/`, which git ignores here and which has its own private repository. Never commit them to this repository, and never quote their results in a commit, pull request, issue, workflow artifact or the site. When a paper is published, link to it by DOI.

## Commands

```bash
uv run ruff check src tests
uv run pytest -v
uv run csodata export-web
cd web && npm install && npm run build
cd web && npm run dev
```

## Front-end design rules (mandatory for any change under `web/`)

Before changing anything in `web/`, read the documents in [`docs/design/`](docs/design/README.md). They are the source of truth for how the site looks, reads and behaves.

1. Read [purpose-and-audiences.md](docs/design/purpose-and-audiences.md) and [personas-and-tasks.md](docs/design/personas-and-tasks.md). Name, in your summary or PR, which question and which persona task IDs the change serves.
2. Follow [design-language.md](docs/design/design-language.md) for colour roles, evidence tiers, disclosure, layout and components.
3. Follow [content-style.md](docs/design/content-style.md) for every visible string, glossary entry, number, unit and timestamp.
4. Follow [data-visualisation.md](docs/design/data-visualisation.md) for charts, map layers, the map key and tables.
5. Run through [review-checklist.md](docs/design/review-checklist.md) before finishing, and report any unticked item with the reason.

Non-negotiables, in short:

- Never imply water is safe or clean. "Not discharging" is neutral, never green or teal.
- Every figure shows its denominator, unit and time window, and has a `GLOSSARY` entry in `web/src/glossary.ts` with summary, formula and caveat.
- Every figure, chart and layer has an evidence tier. Modelled outputs use the modelled ramp, a dashed or hatched style and a "Model estimate" tag, and never use status colours.
- Status colours (`--red`, `--amber`, `--teal`, `--purple`, to become `--status-*`) are for monitor status only.
- No hex colours or inline `style="color:..."` in TypeScript. Use tokens in `web/src/style.css`, defined for dark, light and system-light.
- Neutral, exact wording. Describe the rule, not a verdict.
- No duplicate element IDs. Explain buttons and toggles have at least 24 × 24 px hit areas.
- The Overview landing page (`#overview`) shows a concise intro, place search, headline stats and a primary "Open live map" action with a lightweight payload; the Live map view (`#live`) keeps the live map visible at load at every width.

If a rule blocks a change you believe is right, propose the rule change in `docs/design/` with a reason rather than working around it.

## Known open issues

See [docs/design/assessment-2026-12.md](docs/design/assessment-2026-12.md) for the current gaps and roadmap. Prefer fixing an item on that list over adding new surface area.
