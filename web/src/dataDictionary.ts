// Data dictionary for the published files (docs/design/ux-review-2026-12-21.md,
// finding 8). Field descriptions mirror the comments on OutfallProps in types.ts.

import { buildCitationText, getDatasetVersion } from "./exportUtils";
import { escapeHtml } from "./format";

interface FileEntry {
  file: string;
  what: string;
  tier: string;
}

const FILES: FileEntry[] = [
  { file: "uk_outfalls.geojson", what: "Every monitored storm overflow with its latest status, location, receiving water and latest annual return. Fields below.", tier: "Observed, Reported" },
  { file: "river_paths.json", what: "Order of the monitors down each river. Each monitor is followed by everything upstream of it; 'next' gives the position of the next monitor downstream, 'rivers' the river each one flows into, 'mouths' where they reach the sea (lon, lat).", tier: "Derived" },
  { file: "summary_stats.json", what: "UK and per-company status counts, observation time, polling history span and dataset version.", tier: "Observed" },
  { file: "history/<company>.json", what: "Per monitor: annual returns (year, 12/24 h spills, hours, % working; then events and days with data for Scottish Water), reconstructed events, offline periods and daily rain.", tier: "Reported, Derived" },
  { file: "entity_index.json", what: "Constituencies, bathing and shellfish waters, rivers and landscapes with monitor counts and yearly totals.", tier: "Reported, Observed" },
  { file: "ea_trends.json", what: "UK and company annual returns 2021 onwards, top constituencies and monitors, UK rainfall context.", tier: "Reported" },
  { file: "data_checks.json", what: "What each data check found in this build: annual-return records by year and source, annual-return matching, constituency corrections, polling history, plume land check.", tier: "Derived" },
  { file: "timestamp_revisions.json, timestamp_revisions.csv", what: "Discharge times a feed changed after first reporting them: monitor, company, location, first and revised times, when the change was seen, and whether it was changed back. The JSON also has counts and rates by company.", tier: "Derived" },
  { file: "forensic_audit.json", what: "Data-quality audit: annual-return cross-walk, weather attribution, tidal persistence, offline checks.", tier: "Derived" },
  { file: "anomaly_report.json", what: "Sensor-health model scores (Thames Water only).", tier: "Modelled" },
  { file: "legacy_reaudit.json", what: "Re-audit of Southern Water's 2020–23 Beachbuoy record.", tier: "Derived" },
  { file: "coastal_study.json", what: "Solent coastal case study, 2020–23.", tier: "Derived" },
  { file: "river_hours.json", what: "Discharges, and modelled load by hour and distance from the sea, on each river of 5 km or more with a page. 'load' has one string per stretch from the lower end up and one character per hour: 'first' times 'ratio' to the power of its position in 'digits'. A space is too little to draw.", tier: "Modelled" },
  { file: "transport_timeline.json, plume_field*.bin", what: "River and coastal spread estimates by hour for the last 72 h, with contributors and rankings for those hours.", tier: "Modelled" },
  { file: "transport_earlier.json, plume_*_earlier.bin, rain_radar_earlier.bin", what: "The same layers for the hours before those 72, up to 8 days in all and no earlier than the first poll (19 Dec 2026). 'reach_totals' is the load that had passed each river stretch by the end of them.", tier: "Modelled" },
  { file: "rain_radar.bin", what: "Rain in each hour of the timeline on a grid of about 5 km, averaged from the Met Office 1 km radar. Deflate-compressed: a 4-byte header length, a JSON header that gives the grid and the value scale, then one byte per cell per hour. CC BY-SA 4.0, British Crown copyright, the Met Office.", tier: "Observed" },
  { file: "rainfall_timeline.json", what: "Hourly model rainfall at whole-degree points (Open-Meteo), as used for the weather class of each discharge. Not drawn on the map.", tier: "Modelled" },
  { file: "protected_waters.geojson", what: "Bathing waters on the Environment Agency and Natural Resources Wales lists, with annual classification and its year ('classification_year'), and shellfish waters. A bathing water that only company records name is marked 'Not designated'.", tier: "Reported" },
];

const OUTFALL_FIELDS: Array<[string, string]> = [
  ["u", "Monitor ID used by this site (company:feed ID)"],
  ["c", "Water company"],
  ["id", "ID in the company feed"],
  ["n", "Site name"],
  ["p", "Environmental permit number"],
  ["w", "Receiving water"],
  ["s", "Status: discharging, recent_48h, not_discharging, offline"],
  ["ss", "Time the current status began (UTC)"],
  ["lo / los", "Only if the latest poll left the monitor out: when its feed last listed it (UTC), and its status then. s is then offline"],
  ["ls / le", "Latest discharge start / stop (UTC)"],
  ["co", "Westminster constituency (2024 boundaries unless marked)"],
  ["bw / sf", "Bathing / shellfish water; several are separated by ';'. bw uses the names on the official lists. Where no record names a designated bathing water, it includes the nearest one within 2 km"],
  ["ey / es / eh / eu", "Latest annual return: year, counted spills (12/24 h rule), hours, % of year the monitor worked"],
  ["ee / ed", "Scottish Water only: events and days with data in the latest annual return. Not comparable with es and eu"],
  ["wc / tc", "Latest event: weather class, M2 tidal cycles spanned"],
  ["rc", "Receiving water type"],
  ["rn / rk / th", "Routed river, distance to sea (km), travel time to sea (h) (model estimate)"],
  ["off_h / pp_h", "Hours offline, and hours offline straight after a discharge, in the polling history"],
  ["rv / rvk", "Revised discharge times on record; effect of the latest (shorter, longer, moved, withdrawn)"],
  ["cl / st", "Monitor installation period; sensor type where disclosed"],
  ["dwf / fft / stk", "Permitted dry weather flow (m³/d), flow to full treatment (L/s), storm tank (m³)"],
  ["cdm", "Distance from the permit's grid reference (m)"],
];

export function renderDataDictionary(root: HTMLElement): void {
  const version = getDatasetVersion();
  const citation = buildCitationText({
    title: "Storm overflow monitoring data",
    source: "Water company storm overflow feeds; EA, NRW and SEPA annual returns",
    tier: "Observed",
  });
  root.innerHTML = `
    <h3 id="cite-dataset">Cite this dataset</h3>
    <p>Every figure on the site comes from one data build. ${
      version ? `This build is version <code>${escapeHtml(version)}</code>.` : ""
    } Citations copied from any page include it.</p>
    <p>A copy of the data is archived on the 2nd of each month as a release named <code>data-YYYY-MM</code> on the project's GitHub page, with a DOI on Zenodo once that is set up. Builds between archives are identified by version but not kept, so keep a copy of files you rely on, or cite the monthly archive.</p>
    <pre class="code-block"><code>${escapeHtml(citation)}</code></pre>

    <h3 id="data-dictionary-files">Data dictionary: files</h3>
    <div class="table-scroll">
      <table class="mini-table">
        <thead><tr><th>File</th><th>What it holds</th><th>Evidence tier</th></tr></thead>
        <tbody>${FILES.map(
          (f) =>
            `<tr><td><code>${escapeHtml(f.file)}</code></td><td>${escapeHtml(f.what)}</td><td>${escapeHtml(f.tier)}</td></tr>`
        ).join("")}</tbody>
      </table>
    </div>

    <h3 id="data-dictionary-outfalls">Data dictionary: monitor fields in uk_outfalls.geojson</h3>
    <p>CSV downloads on the map, place and monitor pages use plain column names for the same fields.</p>
    <div class="table-scroll">
      <table class="mini-table">
        <thead><tr><th>Field</th><th>Meaning</th></tr></thead>
        <tbody>${OUTFALL_FIELDS.map(
          ([k, v]) => `<tr><td><code>${escapeHtml(k)}</code></td><td>${escapeHtml(v)}</td></tr>`
        ).join("")}</tbody>
      </table>
    </div>
  `;
}
