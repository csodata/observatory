# Review checklist

Run this before merging any change to `web/`. Each item points at the rule it checks. A change can ship with an item unticked only if the pull request says which and why.

## Purpose

- [ ] The change serves one of the questions in [purpose-and-audiences.md](purpose-and-audiences.md#the-questions-the-site-must-answer), named in the PR description.
- [ ] The PR names the persona and task IDs it serves from [personas-and-tasks.md](personas-and-tasks.md), and says if any task gains a step.
- [ ] Nothing new implies that water is safe or clean.

## Evidence and disclosure

- [ ] Every new figure, column, chart or layer has an evidence tier (Observed, Derived, Reported, Modelled). [design-language](design-language.md#evidence-tiers)
- [ ] Modelled outputs use the modelled ramp, a dashed or hatched style, and a visible "Model estimate" tag. No status colours.
- [ ] Every new metric has a `GLOSSARY` entry with `summary`, `formula`, `caveat` (if any limit exists) and `methodAnchor` (if a method section exists). [content-style](content-style.md#explanations-glossary-entries)
- [ ] Every new figure shows its denominator, unit and time window on screen without opening a popover.
- [ ] Any claim on screen can be reproduced from the published downloads.

## Colour and visuals

- [ ] No hex values or inline `style="color:..."` added to TypeScript. Colours come from tokens in `style.css`.
- [ ] Status colours used only for monitor status.
- [ ] New tokens defined for dark, `[data-theme="light"]` and `prefers-color-scheme: light`.
- [ ] Contrast checked in both themes (4.5:1 text, 3:1 marks).
- [ ] No information carried by colour alone.

## Words and numbers

- [ ] Sentence case labels. No `text-transform: uppercase` on labels with units, symbols or species names.
- [ ] Numbers follow the rules in [content-style](content-style.md#numbers-units-and-time): separators, spaced units, no invented prefixes, one figure per KPI, "—" for unavailable.
- [ ] Times in UK local time with zone, via `formatUkDateTime`.
- [ ] Chart titles are declarative; subtitle names measure, unit, scope and period; source line present.
- [ ] Wording is neutral and describes rules, not verdicts. [content-style](content-style.md#naming)

## Layout and interaction

- [ ] `#overview` shows the intro, place search, headline stats and "Open live map" action above the fold at 375 px and 1600 px, and does not eagerly fetch the map GeoJSON or timeline bundles.
- [ ] The map is visible at load on `#live` at 375 px, 768 px, 1280 px and 1600 px.
- [ ] New live map controls sit with the question they answer: filter bar, key and layers, or timeline. No general settings group. [design-language](design-language.md#live-view-live)
- [ ] Targets at least 24 × 24 px (44 px on touch).
- [ ] Toggle state shown by a mark as well as fill; `aria-pressed` or `aria-checked` set.
- [ ] Loading and empty states name what is loading or missing.

## Accessibility and correctness

- [ ] No duplicate IDs: in the browser console, `[...document.querySelectorAll('[id]')].map(e=>e.id).filter((v,i,a)=>a.indexOf(v)!==i)` returns `[]`.
- [ ] Keyboard: every new control reachable, visible focus, Escape closes popovers and drawers.
- [ ] Charts have a summary sentence and a data table equivalent.
- [ ] `prefers-reduced-motion` respected for any new motion.
- [ ] `npm run build` passes in `web/` (type check and build).

## Visual check

- [ ] Screenshots of the changed view in light and dark at 375 px and 1600 px attached to the PR.
