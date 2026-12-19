import "./style.css";
import { renderDiurnalSvg } from "./charts";
import { ObservatoryMap } from "./map";
import type {
  AnomalyReport,
  CoastalStudy,
  DisplayState,
  EATrends,
  ForensicAuditSummary,
  LegacyReaudit,
  OutfallGeoJSON,
  OutfallProps,
  SummaryStats,
} from "./types";

const COMPANY_LABELS: Record<string, string> = {
  southern_water: "Southern Water",
  thames_water: "Thames Water",
  wessex_water: "Wessex Water",
  southwest_water: "South West Water",
  anglian_water: "Anglian Water",
  united_utilities: "United Utilities",
  severn_trent: "Severn Trent",
  yorkshire_water: "Yorkshire Water",
  northumbrian_water: "Northumbrian Water",
  welsh_water: "Welsh Water (Dŵr Cymru)",
  scottish_water: "Scottish Water",
};

function setupTabs(): void {
  const buttons = document.querySelectorAll<HTMLButtonElement>(".tab");
  const panels = document.querySelectorAll<HTMLElement>(".panel");
  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      buttons.forEach((b) => b.classList.toggle("active", b === btn));
      panels.forEach((p) => p.classList.toggle("active", p.id === `tab-${target}`));
    });
  });
}

function renderDrawer(props: OutfallProps): void {
  const drawer = document.getElementById("drawer")!;
  drawer.classList.remove("hidden");
  const eaBlock =
    props.ey !== undefined && props.ey !== null
      ? `<tr><th>EA ${props.ey} Return</th><td>${props.es ?? "—"} spills (${props.eh ?? "—"} hrs, ${props.eu ?? "—"}% uptime)</td></tr>`
      : "";
  const receptorRows = [
    props.bw ? `<tr><th>Bathing Water</th><td>${props.bw}</td></tr>` : "",
    props.sf ? `<tr><th>Shellfish Water</th><td>${props.sf}</td></tr>` : "",
    props.wc ? `<tr><th>Weather Attribution</th><td><code>${props.wc}</code></td></tr>` : "",
    props.tc !== undefined && props.tc !== null
      ? `<tr><th>M2 Tidal Cycles</th><td>${props.tc} cycles (~12.42h ea)</td></tr>`
      : "",
  ].join("");

  drawer.innerHTML = `
    <button class="drawer-close" id="drawer-close" aria-label="Close">&times;</button>
    <span class="badge ${props.s}">${props.s.replace("_", " ")}</span>
    <h3 style="margin:0.5rem 0 0.25rem">${props.n}</h3>
    <p style="margin:0 0 0.75rem;color:#93a4bf;font-size:0.85rem">
      ${COMPANY_LABELS[props.c] ?? props.c} · ID: <code>${props.id}</code>
    </p>
    <table>
      <tr><th>Receiving Water</th><td>${props.w}</td></tr>
      <tr><th>Permit</th><td>${props.p ?? "Not matched"}</td></tr>
      ${props.at ? `<tr><th>Asset Type</th><td>${props.at}</td></tr>` : ""}
      ${props.co ? `<tr><th>Constituency</th><td>${props.co}</td></tr>` : ""}
      ${eaBlock}
      ${receptorRows}
      <tr><th>Latest Start (UTC)</th><td>${props.ls ?? "—"}</td></tr>
      <tr><th>Latest Stop (UTC)</th><td>${props.le ?? "—"}</td></tr>
      <tr><th>Status Since (UTC)</th><td>${props.ss ?? "—"}</td></tr>
    </table>
  `;
  document.getElementById("drawer-close")?.addEventListener("click", () => {
    drawer.classList.add("hidden");
  });
}

function renderForensicHighlights(fa: ForensicAuditSummary): void {
  const card = document.getElementById("forensic-card")!;
  card.style.display = "block";
  const dry = fa.weather_breakdown["dry_day"] ?? 0;
  const storm = fa.weather_breakdown["storm"] ?? 0;
  const lowRain = fa.weather_breakdown["low_rain"] ?? 0;
  const infTail = fa.weather_breakdown["infiltration_tail"] ?? 0;
  card.innerHTML = `
    <h2>Live Forensic Audit &amp; UK Annual Return Cross-Walk</h2>
    <div class="kpi-strip" style="margin-bottom:0">
      <div class="kpi"><div class="kpi-label">UK Cross-Walk Matched</div><div class="kpi-value">${fa.ea_crosswalk_matched.toLocaleString()} (${fa.ea_crosswalk_pct}%)</div></div>
      <div class="kpi"><div class="kpi-label">Bathing / Shellfish Assets</div><div class="kpi-value">${fa.coastal_protected_assets.toLocaleString()}</div></div>
      <div class="kpi"><div class="kpi-label">Dry-Day Spills</div><div class="kpi-value" style="color:var(--red)">${dry.toLocaleString()}</div></div>
      <div class="kpi"><div class="kpi-label">Storm / Low-Rain / Infil.</div><div class="kpi-value" style="color:var(--accent)">${storm} / ${lowRain} / ${infTail}</div></div>
      <div class="kpi"><div class="kpi-label">Coastal &ge;1 Tidal Cycle</div><div class="kpi-value" style="color:var(--amber)">${fa.coastal_events_spanning_full_tidal_cycle.toLocaleString()} / ${fa.coastal_events_analyzed.toLocaleString()}</div></div>
      <div class="kpi"><div class="kpi-label">Storm Blackouts (-1 in Rain)</div><div class="kpi-value" style="color:var(--purple)">${fa.storm_blackouts_detected.toLocaleString()}</div></div>
    </div>
  `;
}

function renderAnomalyScorecard(report: AnomalyReport): void {
  const card = document.getElementById("anomaly-card")!;
  card.style.display = "block";
  const roc = report.validation_metrics?.roc_auc;
  const brier = report.validation_metrics?.brier;
  const titleCo = COMPANY_LABELS[report.company] ?? report.company;

  const renderOutfallRows = (
    rows: Array<{ site_name: string; flagged_hours: number }>,
    emptyMsg: string
  ) =>
    rows.length > 0
      ? rows
          .map(
            (r) =>
              `<tr><td>${r.site_name}</td><td class="num">${r.flagged_hours.toLocaleString()} h</td></tr>`
          )
          .join("")
      : `<tr><td colspan="2" style="color:var(--muted)">${emptyMsg}</td></tr>`;

  card.innerHTML = `
    <h2>ML Sensor-Health Scorecard (${titleCo} ${report.days}-Day Temporal Validation)</h2>
    <div class="kpi-strip">
      <div class="kpi"><div class="kpi-label">Held-Out ROC-AUC</div><div class="kpi-value" style="color:var(--teal)">${roc !== undefined ? roc.toFixed(4) : "—"}</div></div>
      <div class="kpi"><div class="kpi-label">Brier Score</div><div class="kpi-value">${brier !== undefined ? brier.toFixed(4) : "—"}</div></div>
      <div class="kpi"><div class="kpi-label">Assets Modeled</div><div class="kpi-value">${report.assets_modeled.toLocaleString()}</div></div>
      <div class="kpi"><div class="kpi-label">Hourly Panel Rows</div><div class="kpi-value">${report.panel_rows.toLocaleString()}</div></div>
      <div class="kpi"><div class="kpi-label">Suspected False-Positive Hrs</div><div class="kpi-value" style="color:var(--amber)">${report.suspected_false_positive_hours.toLocaleString()}</div></div>
      <div class="kpi"><div class="kpi-label">Suspected False-Negative Hrs</div><div class="kpi-value" style="color:var(--red)">${report.suspected_false_negative_hours.toLocaleString()}</div></div>
    </div>
    <div class="card-grid" style="margin:0">
      <div class="info-card" style="margin-bottom:0">
        <h3 style="margin-top:0">Top Suspected False-Positive Outfalls</h3>
        <p class="footnote" style="margin:0 0 0.5rem">Reported discharging in dry weather (&lt;0.25mm/24h) when model P(spill) &lt; 0.15.</p>
        <table>
          <thead><tr><th>Outfall</th><th class="num">Flagged Hrs</th></tr></thead>
          <tbody>${renderOutfallRows(report.top_suspected_false_positives, "No dry-weather false-positive hours flagged.")}</tbody>
        </table>
      </div>
      <div class="info-card" style="margin-bottom:0">
        <h3 style="margin-top:0">Top Suspected False-Negative Outfalls</h3>
        <p class="footnote" style="margin:0 0 0.5rem">Silent when &ge;50% of neighbours spill and model P(spill) &gt; 0.80 (or offline in &ge;5mm/24h rain).</p>
        <table>
          <thead><tr><th>Outfall</th><th class="num">Flagged Hrs</th></tr></thead>
          <tbody>${renderOutfallRows(report.top_suspected_false_negatives, "No storm false-negative hours flagged.")}</tbody>
        </table>
      </div>
    </div>
  `;
}

function renderLiveSummary(stats: SummaryStats): void {
  const kpi = document.getElementById("kpi-strip")!;
  kpi.innerHTML = `
    <div class="kpi"><div class="kpi-label">UK Monitors</div><div class="kpi-value">${stats.total_monitors.toLocaleString()}</div></div>
    <div class="kpi"><div class="kpi-label">Active Discharges</div><div class="kpi-value" style="color:var(--red)">${stats.total_discharging.toLocaleString()}</div></div>
    <div class="kpi"><div class="kpi-label">Recent ≤48h</div><div class="kpi-value" style="color:var(--amber)">${stats.total_recent_48h.toLocaleString()}</div></div>
    <div class="kpi"><div class="kpi-label">Offline / No Data</div><div class="kpi-value" style="color:var(--purple)">${stats.total_offline.toLocaleString()}</div></div>
    <div class="kpi"><div class="kpi-label">Companies Reporting</div><div class="kpi-value">${stats.companies.length} / 11</div></div>
  `;

  const select = document.getElementById("company-filter") as HTMLSelectElement;
  stats.companies.forEach((c) => {
    const opt = document.createElement("option");
    opt.value = c.company;
    opt.textContent = `${COMPANY_LABELS[c.company] ?? c.company} (${c.total.toLocaleString()})`;
    select.appendChild(opt);
  });

  const tbl = document.getElementById("company-table")!;
  tbl.innerHTML = `
    <table>
      <thead>
        <tr>
          <th>Water Company</th>
          <th class="num">Monitors</th>
          <th class="num">Discharging</th>
          <th class="num">Recent ≤48h</th>
          <th class="num">Offline</th>
          <th class="num">Offline %</th>
        </tr>
      </thead>
      <tbody>
        ${stats.companies
          .map(
            (c) => `
          <tr>
            <td>${COMPANY_LABELS[c.company] ?? c.company}</td>
            <td class="num">${c.total.toLocaleString()}</td>
            <td class="num" style="color:var(--red)">${c.discharging.toLocaleString()}</td>
            <td class="num" style="color:var(--amber)">${c.recent_48h.toLocaleString()}</td>
            <td class="num" style="color:var(--purple)">${c.offline.toLocaleString()}</td>
            <td class="num">${((c.offline / Math.max(1, c.total)) * 100).toFixed(1)}%</td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>
  `;
}

function renderReaudit(data: LegacyReaudit): void {
  const root = document.getElementById("reaudit-content")!;
  let currentMode: "onset" | "active_under24" | "not_genuine" = "onset";

  const drawChart = () => {
    const container = document.getElementById("diurnal-chart-box")!;
    if (currentMode === "onset") {
      container.innerHTML = renderDiurnalSvg(
        data.diurnal["Genuine"]["under_24h"],
        "onset_count",
        "#38bdf8",
        "Genuine Spills (<24h) — Onset Count by UK Local Hour (Europe/London)"
      );
    } else if (currentMode === "active_under24") {
      container.innerHTML = renderDiurnalSvg(
        data.diurnal["Genuine"]["under_24h"],
        "active_minutes",
        "#14b8a6",
        "Genuine Spills (<24h) — Active Minutes by UK Local Hour (Europe/London)"
      );
    } else {
      container.innerHTML = renderDiurnalSvg(
        data.diurnal["Not Genuine"]["all_durations"],
        "onset_count",
        "#ef4444",
        "Not Genuine (False Alarms) — Onset Count by UK Local Hour"
      );
    }
  };

  root.innerHTML = `
    <div class="kpi-strip">
      <div class="kpi"><div class="kpi-label">Original CSO-all-meta.json</div><div class="kpi-value">${data.original_cso_all_meta_minutes.toLocaleString()} min</div></div>
      <div class="kpi"><div class="kpi-label">True Genuine Outfall Mins</div><div class="kpi-value" style="color:var(--teal)">${Math.round(data.corrected_genuine_outfall_minutes).toLocaleString()} min</div></div>
      <div class="kpi"><div class="kpi-label">historicSpillsList Inflation</div><div class="kpi-value" style="color:var(--amber)">+${data.historic_spills_inflation_pct}%</div></div>
      <div class="kpi"><div class="kpi-label">100% False-Alarm Outfalls</div><div class="kpi-value" style="color:var(--red)">${data.hundred_pct_false_alarm_outfalls_count}</div></div>
    </div>

    <div class="chart-card">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.75rem">
        <h2 style="margin:0">Corrected BST/GMT-Safe Diurnal Profiles</h2>
        <div class="status-pills" id="diurnal-mode">
          <button class="pill active" data-mode="onset">Genuine Onsets (&lt;24h)</button>
          <button class="pill" data-mode="active_under24">Genuine Active Mins (&lt;24h)</button>
          <button class="pill" data-mode="not_genuine">Not Genuine Onsets</button>
        </div>
      </div>
      <div id="diurnal-chart-box"></div>
    </div>

    <div class="table-card">
      <h2>Status Breakdown (Deduplicated ${data.unique_events.toLocaleString()} Events; ${data.receptor_rows.toLocaleString()} Receptor Rows Normalized)</h2>
      <table>
        <thead>
          <tr>
            <th>Status</th>
            <th class="num">Events</th>
            <th class="num">Outfall Minutes</th>
            <th class="num">Mean (min)</th>
            <th class="num">Max (min)</th>
            <th class="num">Ongoing Truncated</th>
            <th class="num">Year-End Clipped</th>
          </tr>
        </thead>
        <tbody>
          ${data.status_summary
            .map(
              (s) => `
            <tr>
              <td>${s.status_current}</td>
              <td class="num">${s.event_count.toLocaleString()}</td>
              <td class="num">${Math.round(s.total_minutes).toLocaleString()}</td>
              <td class="num">${s.mean_minutes.toFixed(1)}</td>
              <td class="num">${Math.round(s.max_minutes).toLocaleString()}</td>
              <td class="num">${s.ongoing_truncated}</td>
              <td class="num">${s.year_end_truncated}</td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;

  drawChart();
  document.querySelectorAll<HTMLButtonElement>("#diurnal-mode .pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      currentMode = btn.dataset.mode as typeof currentMode;
      document
        .querySelectorAll("#diurnal-mode .pill")
        .forEach((b) => b.classList.toggle("active", b === btn));
      drawChart();
    });
  });
}

function renderCoastalStudy(data: CoastalStudy): void {
  const root = document.getElementById("coastal-content")!;
  let mode: "dry" | "storm" = "dry";
  const draw = () => {
    const box = document.getElementById("coastal-diurnal-box")!;
    box.innerHTML =
      mode === "dry"
        ? renderDiurnalSvg(
            data.diurnal_dry_day_u24,
            "onset_count",
            "#ef4444",
            `Dry-Day Genuine Spills (<24h) — Onset Peak at ${data.dry_day_genuine_u24_peak_hour_uk} UK`
          )
        : renderDiurnalSvg(
            data.diurnal_storm_u24,
            "onset_count",
            "#38bdf8",
            `Storm Genuine Spills (<24h) — Onset Peak at ${data.storm_genuine_u24_peak_hour_uk} UK`
          );
  };

  const bwq = data.solent_bwq_linkage;
  root.innerHTML = `
    <div class="kpi-strip">
      <div class="kpi"><div class="kpi-label">Dry-Day Genuine Spills</div><div class="kpi-value" style="color:var(--red)">${data.genuine_dry_day_count.toLocaleString()} (${data.genuine_dry_day_pct}%)</div></div>
      <div class="kpi"><div class="kpi-label">"Non-Impacting" &ge;1 Tidal Cycle</div><div class="kpi-value" style="color:var(--amber)">${data.non_impacting_ge_1_tidal_cycle.toLocaleString()} / ${data.non_impacting_total.toLocaleString()} (${data.non_impacting_ge_1_tidal_cycle_pct}%)</div></div>
      <div class="kpi"><div class="kpi-label">"Non-Impacting" &ge;2 Cycles</div><div class="kpi-value">${data.non_impacting_ge_2_tidal_cycles.toLocaleString()} (${Math.round(data.non_impacting_ge_1_cycle_hours).toLocaleString()} hrs)</div></div>
      <div class="kpi"><div class="kpi-label">Solent E. coli (&le;48h Post-Spill vs Base)</div><div class="kpi-value" style="color:var(--teal)">${bwq.post_spill_median_ecoli ?? "—"} vs ${bwq.baseline_median_ecoli ?? "—"}</div></div>
    </div>

    <div class="chart-card">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;margin-bottom:0.75rem">
        <h2 style="margin:0">Morning Behavioral Peak: Dry-Day vs. Storm Onsets (2020–2023 ERA5)</h2>
        <div class="status-pills" id="coastal-mode">
          <button class="pill active" data-cmode="dry">Dry-Day Genuine (&lt;24h)</button>
          <button class="pill" data-cmode="storm">Storm Genuine (&lt;24h)</button>
        </div>
      </div>
      <div id="coastal-diurnal-box"></div>
    </div>

    <div class="table-card">
      <h2>Southern Water Coastal Sectors (ERA5 Hourly Rainfall + M2 Tidal Persistence)</h2>
      <table>
        <thead>
          <tr>
            <th>Coastal Sector</th>
            <th class="num">Genuine Events</th>
            <th class="num">Genuine Hours</th>
            <th class="num">Dry-Day</th>
            <th class="num">Storm</th>
            <th class="num">&ge;1 Tidal Cycle</th>
          </tr>
        </thead>
        <tbody>
          ${data.sectors
            .map(
              (s) => `
            <tr>
              <td><code>${s.sector}</code></td>
              <td class="num">${s.genuine_events.toLocaleString()}</td>
              <td class="num">${s.genuine_hours.toLocaleString()}</td>
              <td class="num" style="color:var(--red)">${s.dry_day_events.toLocaleString()}</td>
              <td class="num">${s.storm_events.toLocaleString()}</td>
              <td class="num" style="color:var(--amber)">${s.ge_1_tidal_cycle.toLocaleString()}</td>
            </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;
  draw();
  document.querySelectorAll<HTMLButtonElement>("#coastal-mode .pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      mode = btn.dataset.cmode as typeof mode;
      document
        .querySelectorAll("#coastal-mode .pill")
        .forEach((b) => b.classList.toggle("active", b === btn));
      draw();
    });
  });
}

function renderEATrends(data: EATrends): void {
  const root = document.getElementById("trends-content")!;
  const companies = Array.from(
    new Set((data.by_company_year ?? []).map((r) => r.company))
  ).sort((a, b) => a.localeCompare(b));

  let selectedCompany = "all";
  let selectedMetric: "active_minutes" | "onset_count" = "active_minutes";

  root.innerHTML = `
    <div class="chart-card">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.75rem;margin-bottom:0.75rem">
        <h2 style="margin:0" id="trend-chart-heading">UK Annual Audited Storm Overflow Hours (2021–2025)</h2>
        <div class="filter-bar" style="margin-bottom:0">
          <select id="trend-company-select" aria-label="Select water company for 5-year trend">
            <option value="all">All UK (England + Wales + Scotland)</option>
            ${companies.map((c) => `<option value="${c}">${c}</option>`).join("")}
          </select>
          <div class="status-pills" id="trend-metric-pills">
            <button class="pill active" data-tmetric="active_minutes">Spill Hours</button>
            <button class="pill" data-tmetric="onset_count">12/24h Spill Counts</button>
          </div>
        </div>
      </div>
      <div id="trend-chart-box"></div>
      <p class="footnote">
        Coverage: England EA (2021–2025), Scottish Water / SEPA &amp; Rivers Trust (2021–2025), Wales NRW / Rivers Trust (2023–2025).
      </p>
    </div>

    <div class="table-card">
      <h2 id="trend-year-heading">Year-by-Year Breakdown — All UK</h2>
      <table>
        <thead>
          <tr>
            <th>Year</th>
            <th class="num">Assets</th>
            <th class="num">12/24h Spills</th>
            <th class="num">Total Hours</th>
            <th class="num">Mean EDM Uptime %</th>
          </tr>
        </thead>
        <tbody id="trend-year-tbody"></tbody>
      </table>
    </div>

    <div class="table-card">
      <h2>Top 20 Westminster Constituencies by Audited Spill Hours (2025)</h2>
      <table>
        <thead>
          <tr><th>Constituency</th><th class="num">Assets</th><th class="num">12/24h Spills</th><th class="num">Total Hours</th></tr>
        </thead>
        <tbody>
          ${data.top_constituencies_2025
            .map(
              (c) => `<tr><td>${c.constituency}</td><td class="num">${c.assets}</td><td class="num">${c.total_spills.toLocaleString()}</td><td class="num">${c.total_hours.toLocaleString()}</td></tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>

    <div class="table-card">
      <h2 id="trend-outfalls-heading">Top 20 Highest-Spilling Outfalls in UK (2025 Return)</h2>
      <table>
        <thead>
          <tr><th>Outfall</th><th>Company</th><th>Constituency</th><th class="num">Spills</th><th class="num">Hours</th></tr>
        </thead>
        <tbody id="trend-outfalls-tbody"></tbody>
      </table>
    </div>
  `;

  const redraw = () => {
    const scopeLabel =
      selectedCompany === "all" ? "All UK (England + Wales + Scotland)" : selectedCompany;
    const rows =
      selectedCompany === "all"
        ? [...data.by_year].sort((a, b) => a.year - b.year)
        : (data.by_company_year ?? [])
            .filter((r) => r.company === selectedCompany)
            .sort((a, b) => a.year - b.year);

    const bins = rows.map((r) => ({
      label: String(r.year),
      onset_count: r.total_spills,
      active_minutes: r.total_hours,
    }));

    const isHours = selectedMetric === "active_minutes";
    const metricLabel = isHours ? "Audited Spill Hours" : "Audited 12/24h Spill Counts";
    const color = isHours ? "#f59e0b" : "#38bdf8";

    document.getElementById("trend-chart-heading")!.textContent = `${scopeLabel} — ${metricLabel}`;
    document.getElementById("trend-chart-box")!.innerHTML = renderDiurnalSvg(
      bins,
      selectedMetric,
      color,
      `${scopeLabel} (${metricLabel}, 2021–2025)`
    );

    document.getElementById("trend-year-heading")!.textContent = `Year-by-Year Breakdown — ${scopeLabel}`;
    document.getElementById("trend-year-tbody")!.innerHTML = rows
      .map(
        (r) => `
        <tr>
          <td>${r.year}</td>
          <td class="num">${r.assets.toLocaleString()}</td>
          <td class="num">${r.total_spills.toLocaleString()}</td>
          <td class="num">${r.total_hours.toLocaleString()}</td>
          <td class="num">${r.mean_edm_pct !== null && r.mean_edm_pct !== undefined ? `${r.mean_edm_pct}%` : "—"}</td>
        </tr>`
      )
      .join("");

    const filteredOutfalls =
      selectedCompany === "all"
        ? data.top_outfalls_2025
        : data.top_outfalls_2025.filter((o) => o.company === selectedCompany);
    document.getElementById("trend-outfalls-heading")!.textContent =
      selectedCompany === "all"
        ? "Top 20 Highest-Spilling Outfalls in UK (2025 Return)"
        : `Top Highest-Spilling Outfalls in 2025 — ${selectedCompany}`;
    document.getElementById("trend-outfalls-tbody")!.innerHTML =
      filteredOutfalls.length > 0
        ? filteredOutfalls
            .map(
              (o) =>
                `<tr><td>${o.site_name}</td><td>${o.company}</td><td>${o.constituency ?? "—"}</td><td class="num">${o.spills ?? "—"}</td><td class="num">${o.hours.toLocaleString()}</td></tr>`
            )
            .join("")
        : `<tr><td colspan="5" style="color:var(--muted)">No outfalls from ${selectedCompany} in the national top-20 list.</td></tr>`;
  };

  redraw();

  document.getElementById("trend-company-select")?.addEventListener("change", (e) => {
    selectedCompany = (e.target as HTMLSelectElement).value;
    redraw();
  });
  document.querySelectorAll<HTMLButtonElement>("#trend-metric-pills .pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      selectedMetric = pill.dataset.tmetric as typeof selectedMetric;
      document
        .querySelectorAll("#trend-metric-pills .pill")
        .forEach((p) => p.classList.toggle("active", p === pill));
      redraw();
    });
  });
}

async function boot(): Promise<void> {
  setupTabs();
  const map = new ObservatoryMap("map", renderDrawer);

  try {
    const [statsRes, geoRes] = await Promise.all([
      fetch("./data/summary_stats.json"),
      fetch("./data/uk_outfalls.geojson"),
    ]);
    if (statsRes.ok && geoRes.ok) {
      const stats: SummaryStats = await statsRes.json();
      const geo: OutfallGeoJSON = await geoRes.json();
      renderLiveSummary(stats);
      map.setData(geo);

      let activeCompany = "all";
      let activeStatus: DisplayState | "all" = "all";
      let activeQuery = "";
      let dryDayOnly = false;
      let coastalProtectedOnly = false;
      let highSpillerOnly = false;

      const update = (fitCompany = false) =>
        map.applyFilters(
          {
            company: activeCompany,
            status: activeStatus,
            query: activeQuery,
            dryDayOnly,
            coastalProtectedOnly,
            highSpillerOnly,
          },
          fitCompany
        );

      document.getElementById("company-filter")?.addEventListener("change", (e) => {
        activeCompany = (e.target as HTMLSelectElement).value;
        update(true);
      });
      document.querySelectorAll<HTMLButtonElement>("#status-pills .pill").forEach((pill) => {
        pill.addEventListener("click", () => {
          activeStatus = (pill.dataset.status as DisplayState | "all") ?? "all";
          document
            .querySelectorAll("#status-pills .pill")
            .forEach((p) => p.classList.toggle("active", p === pill));
          update();
        });
      });
      document.getElementById("toggle-dry-day")?.addEventListener("click", (e) => {
        dryDayOnly = !dryDayOnly;
        (e.currentTarget as HTMLElement).classList.toggle("active", dryDayOnly);
        update();
      });
      document.getElementById("toggle-coastal")?.addEventListener("click", (e) => {
        coastalProtectedOnly = !coastalProtectedOnly;
        (e.currentTarget as HTMLElement).classList.toggle("active", coastalProtectedOnly);
        update();
      });
      document.getElementById("toggle-high-spiller")?.addEventListener("click", (e) => {
        highSpillerOnly = !highSpillerOnly;
        (e.currentTarget as HTMLElement).classList.toggle("active", highSpillerOnly);
        update();
      });
      document.getElementById("search-box")?.addEventListener("input", (e) => {
        activeQuery = (e.target as HTMLInputElement).value;
        update();
      });
    }
  } catch (err) {
    console.error("Failed to load live bundles:", err);
  }

  try {
    const faRes = await fetch("./data/forensic_audit.json");
    if (faRes.ok) {
      const fa: ForensicAuditSummary = await faRes.json();
      renderForensicHighlights(fa);
    }
  } catch (err) {
    console.error("Failed to load forensic audit summary:", err);
  }

  try {
    const aRes = await fetch("./data/anomaly_report.json");
    if (aRes.ok) {
      const anomaly: AnomalyReport = await aRes.json();
      renderAnomalyScorecard(anomaly);
    }
  } catch (err) {
    console.error("Failed to load anomaly report:", err);
  }

  try {
    const reRes = await fetch("./data/legacy_reaudit.json");
    if (reRes.ok) {
      const reaudit: LegacyReaudit = await reRes.json();
      renderReaudit(reaudit);
    }
  } catch (err) {
    console.error("Failed to load legacy reaudit bundle:", err);
  }

  try {
    const cRes = await fetch("./data/coastal_study.json");
    if (cRes.ok) {
      const coastal: CoastalStudy = await cRes.json();
      renderCoastalStudy(coastal);
    }
  } catch (err) {
    console.error("Failed to load coastal study bundle:", err);
  }

  try {
    const tRes = await fetch("./data/ea_trends.json");
    if (tRes.ok) {
      const trends: EATrends = await tRes.json();
      renderEATrends(trends);
    }
  } catch (err) {
    console.error("Failed to load EA trends bundle:", err);
  }
}

boot();
