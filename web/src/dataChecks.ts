// "How the data is checked" panel and corrections log for the
// "Can the data be trusted?" page. Counts come from data_checks.json, written
// by each build (src/csodata/export/data_checks.py), so they change with the data.

import { formatUkDateTime, ledgerCoverage, escapeHtml, tierTag, type EvidenceTier } from "./format";
import { explainBtn } from "./popover";

export interface DataChecks {
  generated_at_utc: string;
  monitors: number;
  /** Records held, by year then source dataset. */
  annual_return_records: Record<string, Record<string, number>>;
  annual_return_matching: {
    by_feed_id: number;
    by_unique_permit: number;
    not_matched_shared_permit: number;
    not_matched_shared_permit_by_company: Record<string, number>;
    not_matched_other: number;
  };
  constituencies: {
    ons_suffix_removed: number;
    plain_name_in_england: number;
    pre_2024_name_monitors: number;
    pre_2024_names: number;
    senedd_2026_assigned: number;
  };
  designated_waters: {
    monitors_listing_several_waters: number;
    official_lists_held?: boolean;
    bathing_names?: number;
    bathing_names_unlisted?: string[];
  };
  observation: {
    first_poll_utc: string | null;
    latest_poll_utc: string | null;
    polls: number;
    monitors_missing?: number;
    monitors_missing_by_company?: Record<string, number>;
  };
  plume_model: {
    land_cells_nonzero?: number;
    forcing_tier?: string;
    mask_source?: string;
    shoreline_contacts?: number;
    unplaceable_sources?: number;
  };
}

/** Corrections to how the data is processed or shown, newest first. */
export const CORRECTIONS_LOG: Array<{ date: string; text: string }> = [
  {
    date: "23 Dec 2026",
    text: "Annual classifications of bathing waters now show on the published site. The entries below say that they did, but both official sources refused the requests from the site's build, so no water had one. Monitors were also not linked to a bathing water within 2 km. The build now has its own copy of both lists, fetched on 23 Dec 2026, for when a source refuses. Each classification now shows its year.",
  },
  {
    date: "23 Dec 2026",
    text: "The coastal model used to start each run with an empty sea, so the first hours of the map timeline left out sewage discharged before them. It now starts 72 hours earlier. River mouths also receive discharges that were still on their way downstream when the timeline starts. Estimates for bathing and shellfish waters are higher as a result, by about a quarter at a typical water on 23 Dec 2026, and are not comparable with those shown before.",
  },
  {
    date: "23 Dec 2026",
    text: "Annual returns now hold every record the regulators publish. The 2021 and 2022 returns for England have no overflow ID, and records that shared a permit overwrote one another. For the nine English companies, 2021 goes from 12,988 to 14,346 records and 2022 from 13,038 to 14,454. Total UK hours go from 2,426,033 to 2,709,992 in 2021 and from 1,661,021 to 1,823,616 in 2022, so the rise in total hours into 2023 is smaller than the site had shown. Hours per monitor change little: 184.2 to 186.5 in 2021, and 125.0 to 124.0 in 2022.",
  },
  {
    date: "23 Dec 2026",
    text: "The same fault affected Welsh returns, where the inlet and the storm tanks of one works could share a key. Records for Wales go from 2,100 to 2,180 in 2023, 2,159 to 2,341 in 2024 and 2,105 to 2,198 in 2025. Monitors matched by permit go from 2,119 to 2,292. 18 Scottish monitors marked 'Unlicensed' no longer show another overflow's figures.",
  },
  {
    date: "23 Dec 2026",
    text: "Scottish Water reports events and days with data. The site had treated these as 12/24 h spill counts and time working, and added or ranked them with England and Wales. They are now separate and labelled. The UK spill count for 2025 becomes 387,094 for England and Wales, from 483,810, which included 100,041 Scottish events. The map's filter for 40 or more spills a year no longer counts 564 Scottish monitors. With the Welsh changes above, it goes from 3,962 monitors to 3,399.",
  },
  {
    date: "23 Dec 2026",
    text: "Some Thames Water discharges were shown under the wrong monitor. The company's published history gives a permit and a location name, not a monitor ID. Nine permits cover 36 monitors, and each permit's history was filed under one of them, sometimes with one monitor's start paired with another's stop. Each location is now paired separately and placed with the monitor whose start and stop times in the site's polls match it best. Where times do not settle it, the location name in the company's status feed does. A location that neither can place is left out; none was in this data. In data to 23 Dec 2026, 10:28 GMT, 80 of the 130 events shown for these monitors had the wrong monitor or stop time. The corrected total is 159.",
  },
  {
    date: "23 Dec 2026",
    text: "Alerts could be missed when reading Thames Water's published history, which comes in pages. Alerts that share a minute change order between requests, so one at the edge of a page could be read twice and another not at all. In one read of 9,000 alerts on 23 Dec 2026, 4 were missed, 3 of them stops. A missed stop can make a finished discharge look as if it is still running. Pages now overlap by the whole of that minute, and repeated alerts are removed.",
  },
  {
    date: "23 Dec 2026",
    text: "Some Thames Water discharges were counted twice: once from the site's own polls and once from the company's published history. Records with the same monitor and start time are now one discharge, with the company's stop time where it gives one. In the build of 23 Dec 2026, 09:27 GMT, 572 of 4,563 Thames Water events were repeats. Event totals and monitor pages included them, as did modelled river load. In the 19 Dec 2026 data, that load falls on 69 rivers in the Thames basin, by up to half.",
  },
  {
    date: "23 Dec 2026",
    text: "Bathing waters in Wales now show their annual classification, from Natural Resources Wales. Welsh Water's feed can name several waters in one field, separated by commas. These lists were shown as single waters, and each water is now separate. Names are matched to the official lists, so Eastoke is now Hayling Eastoke and Sandgate is now Seabrook. In the 23 Dec 2026 data, 443 of 449 bathing waters have a classification, up from 337 of 446.",
  },
  {
    date: "23 Dec 2026",
    text: "Six bathing waters are no longer called designated, because they are on neither official list: Burnham Jetty North, Silloth, Lower Dee, Upper Dee, River Tawe and River Usk. The last four are named only in Welsh Water's feed, which also covers popular swimming places. River links no longer lead to them. Monitors within 2 km of a designated Welsh water are now linked to it when their records name none, which adds 79 monitors. Five in Chester are now also linked to Sandy Lane, Chester.",
  },
  {
    date: "23 Dec 2026",
    text: "Bathing waters in England now show their annual classification, from the Environment Agency. The site's build had not been fetching it. The build also now links coastal, estuary and Welsh Water monitors to the nearest English bathing water within 2 km when no record names one, as the Methods page already said. In the 23 Dec 2026 data that links 182 monitors. It adds 23 bathing waters and raises the monitor count of 63 others.",
  },
  {
    date: "23 Dec 2026",
    text: "On the map, a monitor whose record names several waters now counts towards each of them. Before, it was drawn as one extra water with the names joined together. In the 23 Dec 2026 data, 51 of 423 bathing waters showed too few monitors on the map and 88 were missing. Of 74 shellfish waters, 23 showed too few and 20 were missing.",
  },
  {
    date: "23 Dec 2026",
    text: "A poll could lose monitors without saying so. Some companies empty and reload their feed at each update, and a poll that caught one part way listed some monitors twice and missed others, which left them off the map. One Yorkshire Water poll on 23 Dec 2026 missed 548 of 2,177. Such a poll is now read again. A monitor that is still missing stays on the map as offline / no data, with the time its feed last listed it.",
  },
  {
    date: "23 Dec 2026",
    text: "Monitor pages named the wrong bathing or shellfish water for thousands of overflows. Every overflow in a river basin was given one designated water from anywhere in that basin. In the 19 Dec 2026 data, 2,883 were said to feed the Nidd at Knaresborough; the corrected rule finds 37. The name now follows the river downstream. The map's bathing and shellfish filter uses the same link, so its results have changed too.",
  },
  {
    date: "22 Dec 2026",
    text: "Rain on the map timeline now comes from Met Office radar on a grid of about 5 km. It replaces model rainfall at points one degree apart, drawn as rectangles of about 110 by 70 km. Weather classes for each discharge still use the model rainfall.",
  },
  {
    date: "22 Dec 2026",
    text: "Discharges that followed one another between polls were sometimes merged into one, which lost the earlier discharge. In polls from 19 to 22 Dec 2026 the corrected rule finds 32,336 discharges where the old rule found 28,754. Where the feed moved on before showing a stop time, the stop is estimated from the last poll that still showed the discharge.",
  },
  {
    date: "22 Dec 2026",
    text: "Changes to reported times are now listed as 'Revised times'. The earlier internal count treated late first values and new discharges as changes, so the monthly report's old 'Silent Edits' column should not be used.",
  },
  {
    date: "21 Dec 2026",
    text: "Annual returns are matched to monitors by feed ID, or by a permit only when it names exactly one annual-return record. Previously a shared permit took whichever record came first, which could give two monitors the same figures and count them twice in place totals.",
  },
  {
    date: "21 Dec 2026",
    text: "Welsh Water places now show every year of annual returns, not only the latest; the place index had matched by feed ID only.",
  },
  {
    date: "21 Dec 2026",
    text: "Senedd constituencies use the May 2026 boundaries, derived from the pair of 2024 Westminster seats each one joins (ONS lookups). The 2022 boundary service was withdrawn.",
  },
  {
    date: "21 Dec 2026",
    text: "Bathing and shellfish water fields that list several waters are split, so each water is its own place.",
  },
  {
    date: "21 Dec 2026",
    text: "The rainfall grid no longer shades cells with no rain, and shows only with the model timeline.",
  },
  {
    date: "21 Dec 2026",
    text: "The re-audit card 'Outfall minutes after de-duplication' showed minutes excluding events marked not genuine; it is relabelled to say so.",
  },
  {
    date: "21 Dec 2026",
    text: "Constituency nations come from the constituency, not the water company (Welsh Water serves parts of England). ONS 'Co Const' and 'Boro Const' suffixes are removed and duplicate places merged. Pre-2024 constituency names are labelled and left out of rankings.",
  },
  {
    date: "21 Dec 2026",
    text: "'Observed' times use the latest poll, not the time the site was built. Figures that need a longer polling history say so instead of showing 0.",
  },
  {
    date: "21 Dec 2026",
    text: "Coastal plumes are kept off land: particles reflect at a 100 m OpenStreetMap shoreline and the plume field is masked to water (plume model v2).",
  },
];

const n = (v: number | undefined | null) => (v ?? 0).toLocaleString();
const COMPANY = (slug: string) => slug.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

function bathingNamesFound(w: DataChecks["designated_waters"]): string {
  if (!w.official_lists_held || !w.bathing_names) return "The official lists were not both available.";
  const unlisted = w.bathing_names_unlisted ?? [];
  return `${n(w.bathing_names - unlisted.length)} of ${n(w.bathing_names)} names are on a list.${unlisted.length ? ` Not on one: ${escapeHtml(unlisted.join(", "))}.` : ""}`;
}

export function renderDataChecksPanel(
  root: HTMLElement,
  c: DataChecks,
  summary: { ledger_start_utc?: string | null; observed_at_utc?: string | null; ledger_poll_count?: number } | null
): void {
  const m = c.annual_return_matching;
  const shared = Object.entries(m.not_matched_shared_permit_by_company)
    .map(([k, v]) => `${COMPANY(k)} ${n(v)}`)
    .join(", ");
  const ledger = ledgerCoverage(summary);
  const missing = Object.entries(c.observation.monitors_missing_by_company ?? {})
    .map(([k, v]) => `${COMPANY(k)} ${n(v)}`)
    .join(", ");
  const pm = c.plume_model;

  const recordYears = Object.entries(c.annual_return_records)
    .map(([y, bySource]) => `${escapeHtml(y)}: ${n(Object.values(bySource).reduce((a, b) => a + b, 0))}`)
    .join(", ");

  const rows: Array<[string, string, string, EvidenceTier]> = [
    [
      "Annual-return records",
      "Every record a source publishes is kept under a key of its own. The sync stops if two records share a key.",
      `${recordYears}. Counts by source are in data_checks.json.`,
      "Reported",
    ],
    [
      "Matching monitors to annual returns",
      "By feed ID; otherwise by a permit that no year lists on more than one annual-return record. Look-alike IDs are never matched.",
      `${n(m.by_feed_id)} by ID, ${n(m.by_unique_permit)} by permit, ${n(m.not_matched_shared_permit)} left unmatched because their permit is shared${shared ? ` (${shared})` : ""}, ${n(m.not_matched_other)} with no record, of ${n(c.monitors)} monitors.`,
      "Derived",
    ],
    [
      "Constituency names and nations",
      "Nation comes from the constituency. ONS suffixes removed. Pre-2024 names labelled and left out of rankings.",
      `${n(c.constituencies.ons_suffix_removed)} names cleaned; ${n(c.constituencies.plain_name_in_england)} monitors recorded without the English suffix placed in English seats; ${n(c.constituencies.pre_2024_name_monitors)} monitors carry ${n(c.constituencies.pre_2024_names)} pre-2024 names.`,
      "Derived",
    ],
    [
      "Senedd constituencies (May 2026)",
      "Each joins two 2024 Westminster seats; assigned from the monitor's Westminster seat.",
      `${n(c.constituencies.senedd_2026_assigned)} monitors assigned to 16 constituencies.`,
      "Derived",
    ],
    [
      "Designated waters listed together",
      "A field naming several bathing or shellfish waters counts towards each.",
      `${n(c.designated_waters.monitors_listing_several_waters)} monitors list more than one water.`,
      "Derived",
    ],
    [
      "Bathing water names",
      "Matched to the official lists for England and Wales. Joined names are separated and older names updated. A name on neither list is not called designated.",
      bathingNamesFound(c.designated_waters),
      "Derived",
    ],
    [
      "Observation time and polling history",
      "Times shown as observed are the latest poll. Figures needing at least 24 h of polls say so until there is enough.",
      `${n(c.observation.polls)} polls from ${escapeHtml(formatUkDateTime(c.observation.first_poll_utc))} to ${escapeHtml(formatUkDateTime(c.observation.latest_poll_utc))}. ${ledger.sufficient ? "Enough for offline-after-spill figures." : escapeHtml(ledger.reason)}`,
      "Observed",
    ],
    [
      "Monitors missing from the latest poll",
      "A feed that leaves out monitors from the poll before is read up to three times. Those still missing are shown as offline / no data, with their last known status, for 48 h.",
      `${n(c.observation.monitors_missing)} of ${n(c.monitors)} monitors${missing ? ` (${missing})` : ""}.`,
      "Observed",
    ],
  ];
  if (pm.land_cells_nonzero !== undefined) {
    rows.push([
      "Coastal plume stays on water",
      "Plume cells on land must be zero; particles reflect at the shoreline.",
      `${n(pm.land_cells_nonzero)} land cells with plume${pm.unplaceable_sources !== undefined ? `; ${n(pm.unplaceable_sources)} sources could not be placed in water` : ""}${pm.forcing_tier ? `; currents: ${escapeHtml(pm.forcing_tier)}` : ""}.`,
      "Modelled",
    ]);
  }

  root.innerHTML = `
    <div class="table-card" id="data-checks">
      <div class="card-head">
        <div>
          <h2 class="profile-h2">How the data is checked ${explainBtn("ea_crosswalk")}</h2>
          <p class="footnote">Rules applied while building the site, and what each found in this build (${escapeHtml(formatUkDateTime(c.generated_at_utc))}). Counts are in <a href="./data/data_checks.json" download>data_checks.json</a>.</p>
        </div>
      </div>
      <div class="table-scroll">
        <table class="mini-table data-checks-table">
          <thead><tr><th>Check</th><th>Rule</th><th>This build</th><th>Tier</th></tr></thead>
          <tbody>${rows
            .map(
              ([check, rule, found, tier]) =>
                `<tr><th scope="row">${escapeHtml(check)}</th><td>${escapeHtml(rule)}</td><td>${found}</td><td>${tierTag(tier)}</td></tr>`
            )
            .join("")}</tbody>
        </table>
      </div>

      <h3 class="profile-section-head" id="corrections-log">Corrections log</h3>
      <ul class="corrections-log">
        ${CORRECTIONS_LOG.map((e) => `<li><strong>${escapeHtml(e.date)}</strong> ${escapeHtml(e.text)}</li>`).join("")}
      </ul>
    </div>
  `;
}
