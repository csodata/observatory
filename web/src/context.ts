// Context that belongs beside a figure: how wet each year was, and what the record leaves out.
// Schellart et al. 2025 (doi.org/10.2166/wst.2025.105) advise both wherever spill figures are shown.

import { formatRainDiff } from "./format";
import { explainBtn } from "./popover";
import type { UkAnnualRainfallYear } from "./types";

/** UK rainfall in % above (+) or below (-) the 1991–2020 average. Null when there is no figure. */
export function ukRainDiff(rows: UkAnnualRainfallYear[] | undefined, year: number): number | null {
  const pct = rows?.find((r) => r.year === year)?.pct_of_lta_1991_2020;
  return pct === null || pct === undefined ? null : pct - 100;
}

/** Sentence under an annual chart. It repeats the chart's rainfall strip in text that stays readable on a phone. */
export function rainNoteHtml(rows: UkAnnualRainfallYear[] | undefined, years: number[]): string {
  const newestFirst = [...years].sort((a, b) => b - a);
  const said = newestFirst
    .map((year) => ({ year, diff: ukRainDiff(rows, year) }))
    .flatMap((r) => (r.diff === null ? [] : [`${formatRainDiff(r.diff)} in ${r.year}`]))
    .slice(0, 2)
    .join(" and ");
  if (!said) return "";
  const pending =
    ukRainDiff(rows, newestFirst[0]) === null ? ` There is no figure for ${newestFirst[0]} yet.` : "";
  return `<p class="footnote rain-note">UK rainfall was ${said}, against 1991 to 2020 (Met Office).${pending} This is one figure for the whole UK, not local rain. ${explainBtn("uk_annual_rainfall")} <span class="tier-tag tier-tag-reported">Reported</span></p>`;
}

/** The limits a reader needs before relying on a monitor or place page. */
export function limitsCardHtml(): string {
  return `
    <section class="info-card limits-card" aria-label="What this can't tell you">
      <h2 class="profile-h2">What this can't tell you</h2>
      <dl class="limits-list">
        <dt>How much was discharged</dt>
        <dd>Monitors record when an overflow runs. They do not record how much came out or what was in it.</dd>
        <dt>Whether the water is safe</dt>
        <dd>Monitors do not sample the water.</dd>
        <dt>What came from elsewhere</dt>
        <dd>Farms, road runoff, treated sewage and surface water pipes can also carry pollution. None of it is counted here.</dd>
        <dt>How long the effects last</dt>
        <dd>In the worst case modelled for the Conwy estuary, norovirus stayed at infectious levels for up to 12 days (<a href="https://doi.org/10.1016/j.onehlt.2026.101656" target="_blank" rel="noreferrer">Li et al. 2026</a>).</dd>
      </dl>
    </section>`;
}
