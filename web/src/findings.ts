// Findings-first openings for the Evidence analyses
// (docs/design/ux-review-2026-12-21.md, finding 7).
//
// Each analysis opens with up to five plain statements built from its data,
// a scope line saying what it covers, and an evidence tier. The charts and
// tables below are the evidence for these statements.

import { escapeHtml, type LedgerCoverage } from "./format";
import type { CoastalStudy, EATrends, ForensicAuditSummary, LegacyReaudit } from "./types";

export interface Finding {
  text: string;
  tier: "Observed" | "Derived" | "Reported" | "Modelled";
}

const pct = (n: number, d: number) => (d > 0 ? `${((n / d) * 100).toFixed(1)}%` : "—");
const num = (n: number) => Math.round(n).toLocaleString();

export function findingsBlockHtml(opts: { scope: string; findings: Finding[]; partial?: string }): string {
  const items = opts.findings
    .slice(0, 5)
    .map(
      (f) =>
        `<li><span class="tier-tag${f.tier === "Reported" ? " tier-tag-reported" : ""}">${f.tier === "Modelled" ? "Model estimate" : f.tier}</span> ${escapeHtml(f.text)}</li>`
    )
    .join("");
  return `<section class="findings-block" aria-label="Key findings">
      <p class="findings-scope"><strong>Scope:</strong> ${escapeHtml(opts.scope)}${opts.partial ? ` <span class="scope-badge scope-badge-partial">${escapeHtml(opts.partial)}</span>` : ""}</p>
      <ul class="findings-list">${items}</ul>
    </section>`;
}

export function dataQualityFindings(fa: ForensicAuditSummary, ledger: LedgerCoverage): Finding[] {
  const unknown = fa.weather_breakdown["unknown"] ?? 0;
  const matched = Math.max(0, fa.live_events_analyzed - unknown);
  const dry = fa.weather_breakdown["dry_day"] ?? 0;
  return [
    {
      text: `${num(fa.ea_crosswalk_matched)} of ${num(fa.total_live_assets)} live monitors (${pct(fa.ea_crosswalk_matched, fa.total_live_assets)}) match a record in the regulators' annual returns.`,
      tier: "Derived",
    },
    {
      text: `${num(dry)} of ${num(matched)} discharge events with matched rainfall (${pct(dry, matched)}) started on a dry day.`,
      tier: "Derived",
    },
    {
      text: `${num(unknown)} of ${num(fa.live_events_analyzed)} events (${pct(unknown, fa.live_events_analyzed)}) have no rainfall match, so their weather is unknown.`,
      tier: "Derived",
    },
    {
      text: `${num(fa.coastal_events_spanning_full_tidal_cycle)} of ${num(fa.coastal_events_analyzed)} coastal discharge events (${pct(fa.coastal_events_spanning_full_tidal_cycle, fa.coastal_events_analyzed)}) lasted at least one full tidal cycle of about 12.4 h.`,
      tier: "Derived",
    },
    ledger.sufficient
      ? {
          text: `${num(fa.storm_blackouts_detected)} monitor readings were offline in an hour with at least 2 mm of rain, when a discharge is more likely.`,
          tier: "Derived",
        }
      : {
          text: `Offline readings in rain are not reported yet. ${ledger.reason}`,
          tier: "Derived",
        },
  ];
}

export function trendsFindings(data: EATrends): Finding[] {
  const rows = [...(data.by_year ?? [])].sort((a, b) => a.year - b.year);
  if (rows.length < 2) return [];
  const first = rows[0];
  const prev = rows[rows.length - 2];
  const last = rows[rows.length - 1];
  const per = (r: { total_hours: number; assets: number }) => (r.assets ? r.total_hours / r.assets : 0);
  const peak = rows.reduce((a, b) => (per(b) > per(a) ? b : a));
  const out: Finding[] = [
    {
      text: `Spill hours per monitor were ${per(last).toFixed(1)} h in ${last.year}, ${per(last) < per(prev) ? "down" : "up"} from ${per(prev).toFixed(1)} h in ${prev.year}.`,
      tier: "Reported",
    },
    {
      text: `The highest year from ${first.year} to ${last.year} was ${peak.year}, at ${per(peak).toFixed(1)} h per monitor.`,
      tier: "Reported",
    },
    {
      text: `Monitors reporting grew from ${num(first.assets)} in ${first.year} to ${num(last.assets)} in ${last.year}, so totals are not comparable across years. Use hours per monitor.`,
      tier: "Reported",
    },
  ];
  if (last.mean_edm_pct !== null) {
    out.push({
      text: `In ${last.year} monitors were working for ${last.mean_edm_pct}% of the year on average.`,
      tier: "Reported",
    });
  }
  return out;
}

export function coastalFindings(data: CoastalStudy): Finding[] {
  return [
    {
      text: `${num(data.genuine_dry_day_count)} of ${num(data.genuine_events)} discharge events after de-duplication (${data.genuine_dry_day_pct}%) started on a dry day.`,
      tier: "Derived",
    },
    {
      text: `${num(data.non_impacting_ge_1_tidal_cycle)} of ${num(data.non_impacting_total)} discharges classed as non-impacting by the company (${data.non_impacting_ge_1_tidal_cycle_pct}%) lasted at least one full tidal cycle.`,
      tier: "Derived",
    },
    {
      text: `${num(data.non_impacting_ge_2_tidal_cycles)} of those lasted at least two tidal cycles (about 24.8 h).`,
      tier: "Derived",
    },
    {
      text: `Short dry-day discharges peaked at ${data.dry_day_genuine_u24_peak_hour_uk} UK time; short storm discharges peaked at ${data.storm_genuine_u24_peak_hour_uk}.`,
      tier: "Derived",
    },
  ];
}

export function reauditFindings(data: LegacyReaudit): Finding[] {
  const inflation = data.original_cso_all_meta_minutes - data.corrected_total_outfall_minutes;
  return [
    {
      text: `After removing duplicate records, the 2020–23 Beachbuoy record holds ${num(data.unique_events)} discharge events.`,
      tier: "Derived",
    },
    {
      text: `The original file totals ${num(data.original_cso_all_meta_minutes)} outfall minutes; after de-duplication the total is ${num(data.corrected_total_outfall_minutes)} (${num(inflation)} fewer).`,
      tier: "Derived",
    },
    {
      text: `${num(data.corrected_not_genuine_outfall_minutes)} outfall minutes come from events the company marked as not genuine, and ${num(data.corrected_under_review_outfall_minutes)} from events under review.`,
      tier: "Reported",
    },
    {
      text: `At ${num(data.hundred_pct_false_alarm_outfalls_count)} outfalls every recorded event was marked as a telemetry artefact.`,
      tier: "Reported",
    },
  ];
}
