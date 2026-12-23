import { escapeHtml, formatCompact, formatRainDiff, formatUkDateTime, tierTag } from "./format";
import type {
  CompanyDurationEcdf,
  DiurnalBin,
  MonitorActivityRow,
  UkAnnualRainfallYear,
} from "./types";

function niceTicks(maxVal: number, targetCount = 4): { top: number; ticks: number[] } {
  if (!Number.isFinite(maxVal) || maxVal <= 0) {
    return { top: 1, ticks: [0, 1] };
  }
  const roughStep = maxVal / targetCount;
  const pow = Math.pow(10, Math.floor(Math.log10(roughStep)));
  const frac = roughStep / pow;
  let niceFrac = 10;
  if (frac <= 1) niceFrac = 1;
  else if (frac <= 2) niceFrac = 2;
  else if (frac <= 5) niceFrac = 5;
  const step = niceFrac * pow;
  const top = Math.ceil(maxVal / step) * step;
  const ticks: number[] = [];
  for (let v = 0; v <= top + step * 0.001; v += step) {
    ticks.push(Number(v.toFixed(6)));
  }
  return { top, ticks };
}

export interface CategoricalBarDatum {
  label: string;
  value: number;
  readout: string;
}

export interface BarChartOptions {
  data: CategoricalBarDatum[];
  color: string;
  /** Name for screen readers. The page shows its own heading above the chart. */
  label: string;
  yUnit: string;
  breakBeforeIndex?: number;
  breakLabel?: string;
  /** UK rainfall for each bar's year, in % above or below average. Adds a strip under the years. */
  rainDiffs?: Array<number | null>;
}

const RAIN_STRIP_H = 72;
/** Charts are drawn at the width they are shown at, between these limits. */
const CHART_MIN_W = 280;
const CHART_MAX_W = 960;
/** Downloads use one size, whatever screen they come from. */
export const CHART_DOWNLOAD_W = 760;

/** Same columns as the bars above, but its own baseline and title, so it is not a second axis. */
function rainStripSvg(diffs: Array<number | null>, padL: number, slotW: number, barW: number, top: number): string {
  const yAvg = top + 36;
  const perPct = 16 / Math.max(15, ...diffs.map((d) => Math.abs(d ?? 0)));
  const columns = diffs
    .map((d, i) => {
      const cx = padL + i * slotW + slotW / 2;
      const h = Math.max(1, Math.abs(d ?? 0) * perPct);
      const bar =
        d === null
          ? ""
          : `<rect x="${(cx - barW / 2).toFixed(1)}" y="${(d > 0 ? yAvg - h : yAvg).toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" fill="var(--muted)" />`;
      const words = d === null ? "—" : formatRainDiff(d).replace(" average", "");
      // Narrow columns have room for a sign, not a word.
      const label = d === null || slotW >= 70 ? words : `${d > 0 ? "+" : "−"}${Math.round(Math.abs(d))}%`;
      return `${bar}<text x="${cx.toFixed(1)}" y="${top + 67}" fill="var(--text)" font-size="11" text-anchor="middle">${label}</text>`;
    })
    .join("");
  return `
    <g class="chart-rain-strip">
      <text x="0" y="${top + 13}" fill="var(--muted)" font-size="11">UK rainfall against the 1991–2020 average</text>
      <line x1="${padL}" y1="${yAvg}" x2="${(padL + slotW * diffs.length).toFixed(1)}" y2="${yAvg}" stroke="var(--border)" />
      ${columns}
    </g>`;
}

const chartObservers = new WeakMap<HTMLElement, ResizeObserver>();

/** Draws a chart to fit its box, and again when the box changes width, so its text stays one size. */
export function drawToFit(box: HTMLElement, draw: (width: number) => void): void {
  let drawnAt = 0;
  const fit = () => {
    // A box in a hidden view has no width yet. The observer runs again when it is shown.
    if (!box.clientWidth) return;
    const width = Math.min(CHART_MAX_W, Math.max(CHART_MIN_W, box.clientWidth));
    if (width === drawnAt) return;
    drawnAt = width;
    draw(width);
  };
  fit();
  chartObservers.get(box)?.disconnect();
  const observer = new ResizeObserver(() => requestAnimationFrame(fit));
  observer.observe(box);
  chartObservers.set(box, observer);
}

export function mountBarChart(box: HTMLElement, opts: BarChartOptions): void {
  drawToFit(box, (width) => {
    box.innerHTML = renderBarChartSvg(opts, width);
    wireChartInteractivity(box);
  });
}

/** A copy off the page, for downloadSvgChartAsPng. */
export function barChartForDownload(opts: BarChartOptions): HTMLElement {
  const box = document.createElement("div");
  box.innerHTML = renderBarChartSvg(opts, CHART_DOWNLOAD_W);
  return box;
}

function renderBarChartSvg(opts: BarChartOptions, width: number): string {
  const { color, label: chartLabel, yUnit, breakBeforeIndex, breakLabel } = opts;
  const rainDiffs = opts.rainDiffs?.some((d) => d !== null) ? opts.rainDiffs : null;
  const data = opts.data.map((d, i) => {
    const rain = rainDiffs?.[i] ?? null;
    return rain === null ? d : { ...d, readout: `${d.readout} · UK rainfall ${formatRainDiff(rain)}` };
  });
  const hasBreak =
    breakBeforeIndex !== undefined && breakBeforeIndex > 0 && breakBeforeIndex < data.length;
  const padL = 44;
  const padR = 8;
  const padT = hasBreak ? 44 : 28;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = 172;
  const height = padT + plotH + padB;

  const maxRaw = Math.max(0, ...data.map((d) => d.value));
  const { top, ticks } = niceTicks(maxRaw, 4);
  const slotW = plotW / Math.max(1, data.length);
  const barW = Math.min(72, Math.max(18, slotW * 0.56));

  const gridLines = ticks
    .map((t) => {
      const y = padT + plotH - (t / top) * plotH;
      return `
        <line x1="${padL}" y1="${y.toFixed(1)}" x2="${width - padR}" y2="${y.toFixed(1)}"
              stroke="var(--border)" stroke-dasharray="${t === 0 ? "none" : "3 3"}" />
        <text x="${padL - 8}" y="${(y + 4).toFixed(1)}" fill="var(--muted)" font-size="11" text-anchor="end">${escapeHtml(formatCompact(t))}</text>
      `;
    })
    .join("");

  let breakOverlay = "";
  if (hasBreak) {
    const bx = padL + breakBeforeIndex * slotW;
    const lbl = breakLabel ?? "Coverage change";
    // Beside the line, but moved left if it would run past the edge.
    const lblW = lbl.length * 6.3;
    breakOverlay = `
      <line x1="${bx.toFixed(1)}" y1="${padT - 26}" x2="${bx.toFixed(1)}" y2="${padT + plotH}"
            stroke="var(--muted)" stroke-width="1.4" stroke-dasharray="4 3" />
      <text x="${Math.max(0, Math.min(bx + 5, width - lblW)).toFixed(1)}" y="${padT - 32}" fill="var(--text)" font-size="11" font-weight="600">${escapeHtml(lbl)}</text>
    `;
  }

  const bars = data
    .map((d, i) => {
      const h = (d.value / top) * plotH;
      const cx = padL + i * slotW + slotW / 2;
      const x = cx - barW / 2;
      const y = padT + plotH - h;
      return `
        <g class="chart-bar" tabindex="0" role="button" aria-label="${escapeHtml(d.readout)}" data-readout="${escapeHtml(d.readout)}">
          <rect x="${(padL + i * slotW).toFixed(1)}" y="${padT}" width="${slotW.toFixed(1)}" height="${plotH}" fill="transparent" />
          <rect class="chart-bar-shape" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}"
                height="${Math.max(2, h).toFixed(1)}" fill="${color}" rx="3">
            <title>${escapeHtml(d.readout)}</title>
          </rect>
          <text x="${cx.toFixed(1)}" y="${Math.max(padT - 2, y - 6).toFixed(1)}"
                stroke="var(--surface)" stroke-width="3" paint-order="stroke"
                fill="var(--text)" font-size="11.5" font-weight="600" text-anchor="middle">${escapeHtml(formatCompact(d.value))}</text>
          <text x="${cx.toFixed(1)}" y="${height - 10}"
                fill="var(--muted)" font-size="12" font-weight="600" text-anchor="middle">${escapeHtml(d.label)}</text>
        </g>
      `;
    })
    .join("");

  return `
    <div class="chart-wrap">
      <div class="chart-readout" aria-live="polite">Hover or focus any bar for exact figures</div>
      <svg class="fitted-chart" viewBox="0 0 ${width} ${height + (rainDiffs ? RAIN_STRIP_H : 0)}" width="${width}" role="img" aria-label="${escapeHtml(chartLabel)}">
        <text x="0" y="${padT - 16}" fill="var(--muted)" font-size="11" text-anchor="start">${escapeHtml(yUnit)}</text>
        ${gridLines}
        ${bars}
        ${breakOverlay}
        ${rainDiffs ? rainStripSvg(rainDiffs, padL, slotW, barW, height) : ""}
      </svg>
    </div>
  `;
}

export interface DiurnalChartOptions {
  bins: DiurnalBin[];
  metric: "onset_count" | "active_minutes";
  color: string;
  title: string;
  yUnit: string;
}

export function renderDiurnalChartSvg(opts: DiurnalChartOptions): string {
  const { bins, metric, color, title, yUnit } = opts;
  const width = 760;
  const height = 236;
  const padL = 62;
  const padR = 16;
  const padT = 26;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const total = bins.reduce((acc, b) => acc + b[metric], 0);
  const maxRaw = Math.max(1, ...bins.map((b) => b[metric]));
  const { top, ticks } = niceTicks(maxRaw, 4);
  const barW = plotW / Math.max(1, bins.length);

  let peakIdx = 0;
  for (let i = 1; i < bins.length; i++) {
    if (bins[i][metric] > bins[peakIdx][metric]) peakIdx = i;
  }

  const gridLines = ticks
    .map((t) => {
      const y = padT + plotH - (t / top) * plotH;
      return `
        <line x1="${padL}" y1="${y.toFixed(1)}" x2="${width - padR}" y2="${y.toFixed(1)}"
              stroke="var(--border)" stroke-dasharray="${t === 0 ? "none" : "3 3"}" />
        <text x="${padL - 8}" y="${(y + 4).toFixed(1)}" fill="var(--muted)" font-size="11" text-anchor="end">${escapeHtml(formatCompact(t))}</text>
      `;
    })
    .join("");

  const bars = bins
    .map((b, i) => {
      const v = b[metric];
      const pct = total > 0 ? ((v / total) * 100).toFixed(1) : "0.0";
      const h = (v / top) * plotH;
      const x = padL + i * barW + 2;
      const y = padT + plotH - h;
      const isPeak = i === peakIdx && v > 0;
      const hourLabel = `${b.label.slice(0, 2)}:00`;
      const unitTxt = metric === "onset_count" ? "onsets" : "min";
      const readout = `${hourLabel} UK · ${Math.round(v).toLocaleString()} ${unitTxt} (${pct}% of day)`;
      const showTick = i % 3 === 0;
      return `
        <g class="chart-bar" tabindex="0" role="button" aria-label="${escapeHtml(readout)}" data-readout="${escapeHtml(readout)}">
          <rect x="${(padL + i * barW).toFixed(1)}" y="${padT}" width="${barW.toFixed(1)}" height="${plotH}" fill="transparent" />
          <rect class="chart-bar-shape" x="${x.toFixed(1)}" y="${y.toFixed(1)}"
                width="${Math.max(2, barW - 4).toFixed(1)}" height="${Math.max(1, h).toFixed(1)}"
                fill="${color}" fill-opacity="${isPeak ? "1" : "0.75"}" rx="2">
            <title>${escapeHtml(readout)}</title>
          </rect>
          ${
            isPeak
              ? `<text x="${(x + (barW - 4) / 2).toFixed(1)}" y="${Math.max(padT + 10, y - 5).toFixed(1)}"
                       fill="var(--text)" font-size="10.5" font-weight="700" text-anchor="middle">Peak ${hourLabel}</text>`
              : ""
          }
          ${
            showTick
              ? `<text x="${(padL + i * barW + barW / 2).toFixed(1)}" y="${height - 10}"
                       fill="var(--muted)" font-size="11" text-anchor="middle">${escapeHtml(hourLabel)}</text>`
              : ""
          }
        </g>
      `;
    })
    .join("");

  return `
    <div class="chart-wrap">
      ${title ? `<h4 class="chart-plot-title">${escapeHtml(title)}</h4>` : ""}
      <div class="chart-readout" aria-live="polite">Hover or focus any hour for count &amp; % share</div>
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="${escapeHtml(title || yUnit)}">
        <text x="${padL}" y="${padT - 10}" fill="var(--muted)" font-size="10.5" text-anchor="start">${escapeHtml(yUnit)}</text>
        ${gridLines}
        ${bars}
      </svg>
    </div>
  `;
}

export interface DiurnalComparisonOptions {
  binsA: DiurnalBin[];
  labelA: string;
  colorA: string;
  binsB: DiurnalBin[];
  labelB: string;
  colorB: string;
  title: string;
}

export function renderDiurnalComparisonSvg(opts: DiurnalComparisonOptions): string {
  const { binsA, labelA, colorA, binsB, labelB, colorB, title } = opts;
  const width = 760;
  const height = 244;
  const padL = 56;
  const padR = 16;
  const padT = 26;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const totalA = Math.max(1, binsA.reduce((acc, b) => acc + b.onset_count, 0));
  const totalB = Math.max(1, binsB.reduce((acc, b) => acc + b.onset_count, 0));

  const pctA = binsA.map((b) => (b.onset_count / totalA) * 100);
  const pctB = binsB.map((b) => (b.onset_count / totalB) * 100);
  const maxPct = Math.max(1, ...pctA, ...pctB);
  const { top, ticks } = niceTicks(maxPct, 4);

  const n = Math.max(binsA.length, binsB.length, 1);
  const slotW = plotW / n;
  const subW = Math.max(2, (slotW - 6) / 2);

  const gridLines = ticks
    .map((t) => {
      const y = padT + plotH - (t / top) * plotH;
      return `
        <line x1="${padL}" y1="${y.toFixed(1)}" x2="${width - padR}" y2="${y.toFixed(1)}"
              stroke="var(--border)" stroke-dasharray="${t === 0 ? "none" : "3 3"}" />
        <text x="${padL - 8}" y="${(y + 4).toFixed(1)}" fill="var(--muted)" font-size="11" text-anchor="end">${t.toFixed(1)}%</text>
      `;
    })
    .join("");

  const bars = Array.from({ length: n }, (_, i) => {
    const a = binsA[i];
    const b = binsB[i];
    const pA = pctA[i] ?? 0;
    const pB = pctB[i] ?? 0;
    const hA = (pA / top) * plotH;
    const hB = (pB / top) * plotH;
    const x0 = padL + i * slotW + 2;
    const hourLabel = `${(a?.label ?? b?.label ?? String(i).padStart(2, "0")).slice(0, 2)}:00`;
    const readout = `${hourLabel} UK · ${labelA}: ${pA.toFixed(1)}% (${a?.onset_count ?? 0}) · ${labelB}: ${pB.toFixed(1)}% (${b?.onset_count ?? 0})`;
    const showTick = i % 3 === 0;

    return `
      <g class="chart-bar" tabindex="0" role="button" aria-label="${escapeHtml(readout)}" data-readout="${escapeHtml(readout)}">
        <rect x="${(padL + i * slotW).toFixed(1)}" y="${padT}" width="${slotW.toFixed(1)}" height="${plotH}" fill="transparent" />
        <rect class="chart-bar-shape" x="${x0.toFixed(1)}" y="${(padT + plotH - hA).toFixed(1)}"
              width="${subW.toFixed(1)}" height="${Math.max(1, hA).toFixed(1)}" fill="${colorA}" rx="1.5">
          <title>${escapeHtml(readout)}</title>
        </rect>
        <rect class="chart-bar-shape" x="${(x0 + subW + 1).toFixed(1)}" y="${(padT + plotH - hB).toFixed(1)}"
              width="${subW.toFixed(1)}" height="${Math.max(1, hB).toFixed(1)}" fill="${colorB}" rx="1.5">
          <title>${escapeHtml(readout)}</title>
        </rect>
        ${
          showTick
            ? `<text x="${(padL + i * slotW + slotW / 2).toFixed(1)}" y="${height - 10}"
                     fill="var(--muted)" font-size="11" text-anchor="middle">${escapeHtml(hourLabel)}</text>`
            : ""
        }
      </g>
    `;
  }).join("");

  return `
    <div class="chart-wrap">
      <h4 class="chart-plot-title">${escapeHtml(title)}</h4>
      <div class="chart-readout-row">
        <span class="chart-readout" aria-live="polite">Normalized to % of daily onsets (shared Y-axis) — hover or focus any hour</span>
        <span class="chart-legend-inline">
          <span><i class="legend-swatch" style="background:${colorA}"></i>${escapeHtml(labelA)}</span>
          <span><i class="legend-swatch" style="background:${colorB}"></i>${escapeHtml(labelB)}</span>
        </span>
      </div>
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="${escapeHtml(title)}">
        <text x="8" y="${padT - 10}" fill="var(--muted)" font-size="10.5" text-anchor="start">% of day</text>
        ${gridLines}
        ${bars}
      </svg>
    </div>
  `;
}

export function wireChartInteractivity(container: HTMLElement): void {
  const readoutEl = container.querySelector<HTMLElement>(".chart-readout");
  if (!readoutEl) return;
  const defaultText = readoutEl.textContent ?? "";
  const bars = container.querySelectorAll<SVGGElement>(".chart-bar");

  // The readout sits above the bars, so a change in its line count would move them under the
  // pointer. An invisible copy of the longest text (.chart-readout::after) reserves the space.
  const textEl = document.createElement("span");
  textEl.textContent = defaultText;
  readoutEl.replaceChildren(textEl);
  readoutEl.dataset.longest = Array.from(bars, (b) => b.dataset.readout ?? "").reduce(
    (a, b) => (b.length > a.length ? b : a),
    defaultText
  );

  bars.forEach((bar) => {
    const show = () => {
      const txt = bar.dataset.readout;
      if (txt) {
        textEl.textContent = txt;
        readoutEl.classList.add("active");
      }
    };
    const clear = () => {
      textEl.textContent = defaultText;
      readoutEl.classList.remove("active");
    };
    bar.addEventListener("mouseenter", show);
    bar.addEventListener("focus", show);
    bar.addEventListener("click", show);
    bar.addEventListener("mouseleave", clear);
    bar.addEventListener("blur", clear);
  });
}

export interface ModelSeriesOptions {
  timestamps: string[];
  values: number[];
  activeIdx: number;
  title: string;
  yUnit: string;
}

/** Hourly model output. Always in the model colours, dashed and tagged, so it cannot pass for a measurement. */
export function renderModelSeriesSvg(opts: ModelSeriesOptions): string {
  const { timestamps, values, activeIdx, title, yUnit } = opts;
  // The popup is about 308 px wide inside, so the text shows at its own size.
  const width = 308;
  const height = 138;
  const padL = 36;
  const padR = 8;
  const padT = 32;
  const padB = 22;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const n = Math.max(1, values.length);
  const { top, ticks } = niceTicks(Math.max(0.01, ...values), 3);
  const counts = values.every((v) => Number.isInteger(v));
  const show = (v: number) => (counts ? String(v) : v.toFixed(2));

  const pts = values.map((v, i) => {
    const x = padL + (n > 1 ? (i / (n - 1)) * plotW : plotW / 2);
    const y = padT + plotH - (v / top) * plotH;
    return [x, y] as const;
  });
  const linePath = pts.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const base = (padT + plotH).toFixed(1);
  const areaPath = pts.length
    ? `${linePath} L${pts[pts.length - 1][0].toFixed(1)},${base} L${pts[0][0].toFixed(1)},${base} Z`
    : "";

  const grid = ticks
    .map((t) => {
      const y = padT + plotH - (t / top) * plotH;
      return `
        <line x1="${padL}" y1="${y.toFixed(1)}" x2="${width - padR}" y2="${y.toFixed(1)}"
              stroke="var(--border)" stroke-dasharray="${t === 0 ? "none" : "3 3"}" />
        <text x="${padL - 5}" y="${(y + 3).toFixed(1)}" fill="var(--muted)" font-size="10" text-anchor="end">${escapeHtml(t < 10 && !Number.isInteger(t) ? t.toFixed(2) : formatCompact(t))}</text>
      `;
    })
    .join("");

  const cur = Math.max(0, Math.min(n - 1, activeIdx));
  const curPt = pts[cur];
  const curText = `${formatUkDateTime(timestamps[cur])}: ${show(values[cur] ?? 0)}`;
  const peak = values.indexOf(Math.max(...values));
  // Centred on the marker, but kept inside the chart.
  const curHalfW = curText.length * 2.9;
  const curLabelX = curPt ? Math.max(curHalfW, Math.min(width - curHalfW, curPt[0])) : 0;

  return `
    <div class="chart-wrap">
      <h4 class="model-series-title">${escapeHtml(title)} ${tierTag("Modelled")}</h4>
      <p class="sr-only">Highest value ${show(values[peak] ?? 0)} at ${escapeHtml(formatUkDateTime(timestamps[peak]))}. At the hour shown on the timeline, ${escapeHtml(curText)}. ${escapeHtml(yUnit)}.</p>
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="${escapeHtml(title)}, model estimate">
        <text x="0" y="10" fill="var(--muted)" font-size="10" text-anchor="start">${escapeHtml(yUnit)}</text>
        ${grid}
        ${areaPath ? `<path d="${areaPath}" fill="var(--model-3-solid)" fill-opacity="0.16" />` : ""}
        ${linePath ? `<path d="${linePath}" fill="none" stroke="var(--model-3-solid)" stroke-width="2" stroke-dasharray="5 3" />` : ""}
        ${
          curPt
            ? `<line x1="${curPt[0].toFixed(1)}" y1="${padT - 6}" x2="${curPt[0].toFixed(1)}" y2="${base}" stroke="var(--text)" stroke-width="1" stroke-dasharray="2 2" />
               <circle cx="${curPt[0].toFixed(1)}" cy="${curPt[1].toFixed(1)}" r="3.5" fill="var(--model-3-solid)" stroke="var(--bg)" stroke-width="1.2" />
               <text x="${curLabelX.toFixed(1)}" y="${padT - 9}" fill="var(--text)" font-size="10" font-weight="600" text-anchor="middle">${escapeHtml(curText)}</text>`
            : ""
        }
        <text x="${padL}" y="${height - 6}" fill="var(--muted)" font-size="10" text-anchor="start">${escapeHtml(formatUkDateTime(timestamps[0]))}</text>
        <text x="${width - padR}" y="${height - 6}" fill="var(--muted)" font-size="10" text-anchor="end">${escapeHtml(formatUkDateTime(timestamps[n - 1]))}</text>
      </svg>
    </div>
  `;
}

export function renderRainfallContextChartSvg(rows: UkAnnualRainfallYear[]): string {
  if (!rows.length) {
    return `<p class="muted-inline">UK rainfall figures are missing from this build.</p>`;
  }

  const width = 760;
  const height = 228;
  const padL = 62;
  const padR = 20;
  const padT = 36;
  const padB = 32;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const pcts = rows.map((r) => r.pct_of_lta_1991_2020 ?? 100);
  const maxVal = Math.max(120, Math.ceil(Math.max(...pcts) / 10) * 10);
  const ticks = [0, 50, 100, maxVal].filter((v, i, a) => a.indexOf(v) === i).sort((a, b) => a - b);
  const slotW = plotW / Math.max(1, rows.length);
  const barW = Math.min(64, Math.max(18, slotW * 0.52));

  const y100 = padT + plotH - (100 / maxVal) * plotH;
  const gridLines = ticks
    .map((t) => {
      const y = padT + plotH - (t / maxVal) * plotH;
      return `
        <line x1="${padL}" y1="${y.toFixed(1)}" x2="${width - padR}" y2="${y.toFixed(1)}"
              stroke="var(--border)" stroke-dasharray="${t === 0 ? "none" : "3 3"}" />
        <text x="${padL - 8}" y="${(y + 4).toFixed(1)}" fill="var(--muted)" font-size="11" text-anchor="end">${t}%</text>
      `;
    })
    .join("");

  const bars = rows
    .map((r, i) => {
      const pct = r.pct_of_lta_1991_2020 ?? 0;
      const h = (pct / maxVal) * plotH;
      const cx = padL + i * slotW + slotW / 2;
      const x = cx - barW / 2;
      const y = padT + plotH - h;
      const readout = `${r.year} · ${pct.toFixed(1)}% of 1991–2020 average (${r.rainfall_mm.toLocaleString()} mm vs ${r.lta_mm.toLocaleString()} mm baseline)`;
      return `
        <g class="chart-bar" tabindex="0" role="button" aria-label="${escapeHtml(readout)}" data-readout="${escapeHtml(readout)}">
          <rect x="${(padL + i * slotW).toFixed(1)}" y="${padT}" width="${slotW.toFixed(1)}" height="${plotH}" fill="transparent" />
          <rect class="chart-bar-shape" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}"
                height="${Math.max(2, h).toFixed(1)}" fill="var(--accent)" fill-opacity="${pct >= 100 ? "0.9" : "0.55"}" rx="3">
            <title>${escapeHtml(readout)}</title>
          </rect>
          <text x="${cx.toFixed(1)}" y="${Math.max(padT + 10, y - 6).toFixed(1)}"
                fill="var(--text)" font-size="11" font-weight="600" text-anchor="middle">${pct.toFixed(0)}%</text>
          <text x="${cx.toFixed(1)}" y="${height - 10}"
                fill="var(--muted)" font-size="11.5" font-weight="600" text-anchor="middle">${r.year}</text>
        </g>
      `;
    })
    .join("");

  const summary = rows
    .map((r) => `${r.year}: ${(r.pct_of_lta_1991_2020 ?? 0).toFixed(1)}% (${r.rainfall_mm} mm)`)
    .join("; ");
  const tableId = `rain-ctx-table-${Math.random().toString(36).slice(2, 8)}`;

  return `
    <div class="chart-wrap">
      <p class="sr-only">Annual UK rainfall percentage of 1991 to 2020 baseline: ${escapeHtml(summary)}.</p>
      <div class="chart-readout" aria-live="polite">Hover or focus any year for rainfall mm and baseline %</div>
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="UK annual rainfall as percentage of 1991–2020 baseline">
        <text x="${padL}" y="16" fill="var(--muted)" font-size="10.5" text-anchor="start">% of 1991–2020 avg</text>
        <text x="${width - padR}" y="16" fill="var(--text)" font-size="10.5" font-weight="600" text-anchor="end">--- 100% baseline (${rows[0].lta_mm.toLocaleString()} mm)</text>
        ${gridLines}
        <line x1="${padL}" y1="${y100.toFixed(1)}" x2="${width - padR}" y2="${y100.toFixed(1)}"
              stroke="var(--text)" stroke-width="1.4" stroke-dasharray="5 3" />
        ${bars}
      </svg>
      <div class="chart-actions">
        <span class="muted-inline">Source: Met Office HadUK-Grid UK annual series (${tierTag("Reported")}, OGL v3)</span>
        <div class="chart-actions-btns">
          <button type="button" class="btn-ghost btn-xs chart-data-toggle" aria-expanded="false" aria-controls="${tableId}">Show data</button>
          <button type="button" class="btn-ghost btn-xs chart-png-btn" data-chart-title="UK annual rainfall (% of 1991-2020 baseline)" data-chart-source="Met Office HadUK-Grid UK annual series" data-chart-tier="Reported">Download PNG</button>
          <button type="button" class="btn-ghost btn-xs chart-cite-btn" data-chart-title="UK annual rainfall (% of 1991-2020 baseline)" data-chart-source="Met Office HadUK-Grid UK annual series" data-chart-tier="Reported">Copy citation</button>
        </div>
      </div>
      <div id="${tableId}" class="chart-data-panel hidden">
        <table class="data-table">
          <thead><tr><th>Year</th><th class="num">Rainfall (mm)</th><th class="num">1991&ndash;2020 Avg (mm)</th><th class="num">% of baseline</th></tr></thead>
          <tbody>
            ${rows
              .map(
                (r) =>
                  `<tr><td>${r.year}</td><td class="num">${r.rainfall_mm.toLocaleString()}</td><td class="num">${r.lta_mm.toLocaleString()}</td><td class="num">${(r.pct_of_lta_1991_2020 ?? 0).toFixed(1)}%</td></tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}


export function renderDailyRainSpillCalendarSvg(
  days: Array<[string, number, number | null]>
): string {
  if (!days.length) {
    return `<p class="muted-inline">No daily spill or paired rainfall records in the current observation window.</p>`;
  }

  const shown = days.slice(-42);
  const cols = Math.min(14, shown.length);
  const rows = Math.ceil(shown.length / cols);
  const cellW = 24;
  const cellH = 26;
  const gap = 3;
  const padL = 8;
  const padT = 18;
  const width = padL * 2 + cols * (cellW + gap);
  const height = padT + rows * (cellH + gap) + 14;
  const maxSpill = Math.max(1, ...shown.map((d) => d[1]));
  const maxRain = Math.max(1, ...shown.map((d) => d[2] ?? 0));

  const cells = shown
    .map(([dateStr, spillH, rainMm], i) => {
      const c = i % cols;
      const r = Math.floor(i / cols);
      const x = padL + c * (cellW + gap);
      const y = padT + r * (cellH + gap);
      const spillOp = spillH > 0 ? Math.min(0.95, 0.25 + (spillH / maxSpill) * 0.7) : 0;
      const rainH = rainMm && rainMm > 0 ? Math.max(2, Math.min(7, (rainMm / maxRain) * 7)) : 0;
      const readout = `${dateStr} · ${spillH.toFixed(1)} h discharge · ${rainMm !== null ? `${rainMm.toFixed(1)} mm modelled rain` : "rain unavailable"}`;
      return `
        <g class="chart-bar" tabindex="0" role="button" aria-label="${escapeHtml(readout)}" data-readout="${escapeHtml(readout)}">
          <rect x="${x}" y="${y}" width="${cellW}" height="${cellH}" rx="3" fill="var(--surface-2)" stroke="var(--border)" stroke-width="0.8">
            <title>${escapeHtml(readout)}</title>
          </rect>
          ${spillOp > 0 ? `<rect x="${x + 1}" y="${y + 1}" width="${cellW - 2}" height="${cellH - 9}" rx="2" fill="var(--accent)" fill-opacity="${spillOp.toFixed(2)}" />` : ""}
          ${rainH > 0 ? `<rect x="${x + 2}" y="${(y + cellH - rainH - 1).toFixed(1)}" width="${cellW - 4}" height="${rainH.toFixed(1)}" rx="1" fill="var(--muted)" />` : ""}
          <text x="${x + cellW / 2}" y="${y + 12}" fill="var(--text)" font-size="8.5" text-anchor="middle" stroke="var(--surface-2)" stroke-width="2.2" paint-order="stroke">${dateStr.slice(8, 10)}</text>
        </g>
      `;
    })
    .join("");

  const tableId = `daily-cal-tbl-${Math.random().toString(36).slice(2, 8)}`;
  return `
    <div class="chart-wrap">
      <p class="sr-only">Daily discharge hours and modelled rainfall for ${shown.length} recorded days from ${escapeHtml(shown[0][0])} to ${escapeHtml(shown[shown.length - 1][0])}.</p>
      <div class="chart-readout" aria-live="polite">Hover or focus any day. Stronger shade: more discharge hours. Grey bar: modelled rain (mm)</div>
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="Daily spill hours and rainfall calendar">
        <text x="${padL}" y="12" fill="var(--muted)" font-size="9.5">${escapeHtml(shown[0][0])} &rarr; ${escapeHtml(shown[shown.length - 1][0])}</text>
        ${cells}
      </svg>
      <div class="chart-actions">
        <span class="muted-inline">${tierTag("Derived")} Discharge hours. ${tierTag("Modelled")} Rain (Open-Meteo), for a point up to about 65 km away</span>
        <div class="chart-actions-btns">
          <button type="button" class="btn-ghost btn-xs chart-data-toggle" aria-expanded="false" aria-controls="${tableId}">Show data</button>
          <button type="button" class="btn-ghost btn-xs chart-png-btn" data-chart-title="Daily discharge hours and modelled rainfall" data-chart-source="Reconstructed discharge record; modelled rain from Open-Meteo at the nearest whole-degree point" data-chart-tier="Derived">Download PNG</button>
          <button type="button" class="btn-ghost btn-xs chart-cite-btn" data-chart-title="Daily discharge hours and modelled rainfall" data-chart-source="Reconstructed discharge record; modelled rain from Open-Meteo at the nearest whole-degree point" data-chart-tier="Derived">Copy citation</button>
        </div>
      </div>
      <div id="${tableId}" class="chart-data-panel hidden">
        <table class="data-table">
          <thead><tr><th>Date</th><th class="num">Discharge (h)</th><th class="num">Modelled rain (mm)</th></tr></thead>
          <tbody>
            ${shown
              .slice()
              .reverse()
              .map(
                ([d, sh, rm]) =>
                  `<tr><td>${escapeHtml(d)}</td><td class="num">${sh.toFixed(2)}</td><td class="num">${rm !== null ? rm.toFixed(1) : "&mdash;"}</td></tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

export function renderEcdfChartSvg(
  series: CompanyDurationEcdf[],
  highlightCompany: string
): string {
  if (!series.length) {
    return `<p class="muted-inline">No annual return distribution data available.</p>`;
  }

  const width = 760;
  const height = 264;
  const padL = 58;
  const padR = 24;
  const padT = 26;
  const padB = 36;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  // Use log1p scale on X so 0h..5000h spread is readable
  const maxHrs = Math.max(500, ...series.map((s) => s.points[s.points.length - 1]?.[1] ?? 0));
  const logMax = Math.log10(1 + maxHrs);
  const xForHrs = (h: number) => padL + (Math.log10(1 + Math.max(0, h)) / logMax) * plotW;
  const yForPct = (pct: number) => padT + plotH - (pct / 100) * plotH;

  const xTicks = [0, 10, 50, 200, 1000, 4000].filter((v) => v <= maxHrs * 1.15);
  const yTicks = [0, 25, 50, 75, 90, 100];

  const grid =
    yTicks
      .map((p) => {
        const y = yForPct(p);
        return `
          <line x1="${padL}" y1="${y.toFixed(1)}" x2="${width - padR}" y2="${y.toFixed(1)}"
                stroke="var(--border)" stroke-dasharray="${p === 0 ? "none" : "3 3"}" />
          <text x="${padL - 8}" y="${(y + 4).toFixed(1)}" fill="var(--muted)" font-size="10.5" text-anchor="end">${p}%</text>
        `;
      })
      .join("") +
    xTicks
      .map((h) => {
        const x = xForHrs(h);
        return `
          <line x1="${x.toFixed(1)}" y1="${padT}" x2="${x.toFixed(1)}" y2="${padT + plotH}"
                stroke="var(--border)" stroke-dasharray="2 3" stroke-opacity="0.6" />
          <text x="${x.toFixed(1)}" y="${height - 12}" fill="var(--muted)" font-size="10.5" text-anchor="middle">${h.toLocaleString()} h</text>
        `;
      })
      .join("");

  const ordered = [...series].sort((a, b) => {
    const aHi = a.company === highlightCompany ? 1 : 0;
    const bHi = b.company === highlightCompany ? 1 : 0;
    return aHi - bHi;
  });

  const paths = ordered
    .map((s) => {
      const isHi = highlightCompany === "all" || s.company === highlightCompany;
      const d = s.points
        .map(([pct, hrs], idx) => `${idx === 0 ? "M" : "L"}${xForHrs(hrs).toFixed(1)},${yForPct(pct).toFixed(1)}`)
        .join(" ");
      const readout = `${s.company} (${s.year}, n=${s.asset_count.toLocaleString()}): median ${s.median_hours} h, 90th pct ${s.p90_hours} h, top 10% produce ${s.top_10_pct_share_of_hours}% of total hours`;
      const stroke =
        s.company === highlightCompany
          ? "var(--accent)"
          : highlightCompany === "all"
            ? "var(--accent)"
            : "var(--muted)";
      const opacity = s.company === highlightCompany ? "1" : highlightCompany === "all" ? "0.55" : "0.28";
      const sw = s.company === highlightCompany ? "2.6" : "1.5";
      return `
        <g class="chart-bar" tabindex="0" role="button" aria-label="${escapeHtml(readout)}" data-readout="${escapeHtml(readout)}">
          <path d="${d}" fill="none" stroke="${stroke}" stroke-width="${sw}" stroke-opacity="${opacity}">
            <title>${escapeHtml(readout)}</title>
          </path>
        </g>
      `;
    })
    .join("");

  const focus = series.find((s) => s.company === highlightCompany);
  const summarySentence = focus
    ? `${focus.company} (${focus.year}, ${focus.asset_count.toLocaleString()} monitors): median ${focus.median_hours} hours, top 10% of monitors account for ${focus.top_10_pct_share_of_hours}% of spill hours.`
    : `Empirical cumulative distribution of annual spill hours across ${series.length} UK water companies (latest return year per company).`;
  const tableId = `ecdf-tbl-${Math.random().toString(36).slice(2, 8)}`;

  return `
    <div class="chart-wrap">
      <p class="sr-only">${escapeHtml(summarySentence)}</p>
      <div class="chart-readout" aria-live="polite">${escapeHtml(focus ? summarySentence : "Hover or focus any company curve for median, 90th percentile, and top-10% concentration")}</div>
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="Cross-company annual spill duration cumulative distribution">
        <text x="6" y="${padT - 10}" fill="var(--muted)" font-size="10">% of monitors &le; hours</text>
        ${grid}
        ${paths}
      </svg>
      <div class="chart-actions">
        <span class="muted-inline">Source: EA, NRW &amp; SEPA latest annual returns (${tierTag("Reported")}) &middot; log-scaled x-axis</span>
        <div class="chart-actions-btns">
          <button type="button" class="btn-ghost btn-xs chart-data-toggle" aria-expanded="false" aria-controls="${tableId}">Show data</button>
          <button type="button" class="btn-ghost btn-xs chart-png-btn" data-chart-title="Cross-company annual spill duration distribution (ECDF)" data-chart-source="EA, NRW & SEPA latest annual returns" data-chart-tier="Reported">Download PNG</button>
          <button type="button" class="btn-ghost btn-xs chart-cite-btn" data-chart-title="Cross-company annual spill duration distribution (ECDF)" data-chart-source="EA, NRW & SEPA latest annual returns" data-chart-tier="Reported">Copy citation</button>
        </div>
      </div>
      <div id="${tableId}" class="chart-data-panel hidden">
        <table class="data-table">
          <thead>
            <tr>
              <th>Company</th>
              <th class="num">Year</th>
              <th class="num">Monitors</th>
              <th class="num">Median (h)</th>
              <th class="num">90th pct (h)</th>
              <th class="num">Top 10% share</th>
            </tr>
          </thead>
          <tbody>
            ${series
              .map(
                (s) =>
                  `<tr><td>${escapeHtml(s.company)}</td><td class="num">${s.year}</td><td class="num">${s.asset_count.toLocaleString()}</td><td class="num">${s.median_hours.toLocaleString()}</td><td class="num">${s.p90_hours.toLocaleString()}</td><td class="num">${s.top_10_pct_share_of_hours.toFixed(1)}%</td></tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

export function renderDailyActivityChartSvg(rows: MonitorActivityRow[]): string {
  if (rows.length < 2) {
    const cur = rows[0];
    const msg = cur
      ? `Only 1 observation day (${cur.date}: ${cur.discharging_assets.toLocaleString()} discharging, ${cur.offline_assets.toLocaleString()} offline across ${cur.observed_assets.toLocaleString()} observed monitors) is currently cached in DuckDB. Multi-day trends appear automatically once polling spans 2+ days.`
      : "No monitor observations are cached yet. Run `uv run csodata poll` to record live telemetry.";
    return `<p class="muted-inline">${escapeHtml(msg)}</p>`;
  }

  const width = 760;
  const height = 228;
  const padL = 56;
  const padR = 20;
  const padT = 26;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const maxY = Math.max(
    10,
    ...rows.map((r) => Math.max(r.discharging_assets, r.offline_assets))
  );
  const { top, ticks } = niceTicks(maxY, 4);
  const xFor = (i: number) => padL + (i / (rows.length - 1)) * plotW;
  const yFor = (v: number) => padT + plotH - (v / top) * plotH;

  const grid = ticks
    .map((t) => {
      const y = yFor(t);
      return `
        <line x1="${padL}" y1="${y.toFixed(1)}" x2="${width - padR}" y2="${y.toFixed(1)}"
              stroke="var(--border)" stroke-dasharray="${t === 0 ? "none" : "3 3"}" />
        <text x="${padL - 8}" y="${(y + 4).toFixed(1)}" fill="var(--muted)" font-size="10.5" text-anchor="end">${escapeHtml(formatCompact(t))}</text>
      `;
    })
    .join("");

  const disPath = rows
    .map((r, i) => `${i === 0 ? "M" : "L"}${xFor(i).toFixed(1)},${yFor(r.discharging_assets).toFixed(1)}`)
    .join(" ");
  const offPath = rows
    .map((r, i) => `${i === 0 ? "M" : "L"}${xFor(i).toFixed(1)},${yFor(r.offline_assets).toFixed(1)}`)
    .join(" ");

  const markers = rows
    .map((r, i) => {
      const x = xFor(i);
      const readout = `${r.date} · ${r.discharging_assets.toLocaleString()} discharging, ${r.offline_assets.toLocaleString()} offline (of ${r.observed_assets.toLocaleString()} observed)`;
      return `
        <g class="chart-bar" tabindex="0" role="button" aria-label="${escapeHtml(readout)}" data-readout="${escapeHtml(readout)}">
          <circle cx="${x.toFixed(1)}" cy="${yFor(r.discharging_assets).toFixed(1)}" r="3.2" fill="var(--red)"><title>${escapeHtml(readout)}</title></circle>
          <circle cx="${x.toFixed(1)}" cy="${yFor(r.offline_assets).toFixed(1)}" r="3.2" fill="var(--bg)" stroke="var(--purple)" stroke-width="1.6" />
        </g>
      `;
    })
    .join("");

  const tableId = `act-tbl-${Math.random().toString(36).slice(2, 8)}`;
  return `
    <div class="chart-wrap">
      <p class="sr-only">Daily distinct UK monitors observed discharging versus offline from ${escapeHtml(rows[0].date)} to ${escapeHtml(rows[rows.length - 1].date)}.</p>
      <div class="chart-readout" aria-live="polite">Solid red = discharging monitors &middot; Dashed purple = offline monitors</div>
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="Daily active discharging versus offline monitors">
        <text x="6" y="${padT - 10}" fill="var(--muted)" font-size="10">Distinct monitors</text>
        ${grid}
        <path d="${disPath}" fill="none" stroke="var(--red)" stroke-width="2.2" />
        <path d="${offPath}" fill="none" stroke="var(--purple)" stroke-width="2" stroke-dasharray="5 3" />
        ${markers}
        <text x="${padL}" y="${height - 10}" fill="var(--muted)" font-size="10" text-anchor="start">${escapeHtml(rows[0].date)}</text>
        <text x="${width - padR}" y="${height - 10}" fill="var(--muted)" font-size="10" text-anchor="end">${escapeHtml(rows[rows.length - 1].date)}</text>
      </svg>
      <div class="chart-actions">
        <span class="muted-inline">Source: Live polling ledger (${tierTag("Observed")})</span>
        <div class="chart-actions-btns">
          <button type="button" class="btn-ghost btn-xs chart-data-toggle" aria-expanded="false" aria-controls="${tableId}">Show data</button>
          <button type="button" class="btn-ghost btn-xs chart-png-btn" data-chart-title="Daily active discharging versus offline monitors" data-chart-source="UK live polling ledger" data-chart-tier="Observed">Download PNG</button>
          <button type="button" class="btn-ghost btn-xs chart-cite-btn" data-chart-title="Daily active discharging versus offline monitors" data-chart-source="UK live polling ledger" data-chart-tier="Observed">Copy citation</button>
        </div>
      </div>
      <div id="${tableId}" class="chart-data-panel hidden">
        <table class="data-table">
          <thead><tr><th>Date</th><th class="num">Discharging</th><th class="num">Offline</th><th class="num">Observed</th></tr></thead>
          <tbody>
            ${rows
              .slice()
              .reverse()
              .map(
                (r) =>
                  `<tr><td>${escapeHtml(r.date)}</td><td class="num">${r.discharging_assets.toLocaleString()}</td><td class="num">${r.offline_assets.toLocaleString()}</td><td class="num">${r.observed_assets.toLocaleString()}</td></tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}
