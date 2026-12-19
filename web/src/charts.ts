import { escapeHtml, formatCompact } from "./format";
import type { DiurnalBin } from "./types";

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
  title: string;
  yUnit: string;
  breakBeforeIndex?: number;
  breakLabel?: string;
}

export function renderBarChartSvg(opts: BarChartOptions): string {
  const { data, color, title, yUnit, breakBeforeIndex, breakLabel } = opts;
  const width = 760;
  const height = 248;
  const padL = 62;
  const padR = 20;
  const padT = 36;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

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
  if (
    breakBeforeIndex !== undefined &&
    breakBeforeIndex > 0 &&
    breakBeforeIndex < data.length
  ) {
    const bx = padL + breakBeforeIndex * slotW;
    const lbl = breakLabel ?? "Coverage change";
    breakOverlay = `
      <line x1="${bx.toFixed(1)}" y1="${padT - 4}" x2="${bx.toFixed(1)}" y2="${padT + plotH}"
            stroke="var(--amber)" stroke-width="1.4" stroke-dasharray="4 3" />
      <text x="${(bx + 5).toFixed(1)}" y="${padT + 10}" fill="var(--amber)" font-size="10.5" font-weight="600">${escapeHtml(lbl)}</text>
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
          <text x="${cx.toFixed(1)}" y="${Math.max(padT + 10, y - 6).toFixed(1)}"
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
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="${escapeHtml(title)}">
        <text x="${padL}" y="18" fill="var(--text)" font-size="13" font-weight="600">${escapeHtml(title)}</text>
        <text x="8" y="${padT - 10}" fill="var(--muted)" font-size="10.5" text-anchor="start">${escapeHtml(yUnit)}</text>
        ${gridLines}
        ${bars}
        ${breakOverlay}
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
  const padT = 36;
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
      <div class="chart-readout" aria-live="polite">Hover or focus any hour for count &amp; % share</div>
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="${escapeHtml(title)}">
        <text x="${padL}" y="18" fill="var(--text)" font-size="13" font-weight="600">${escapeHtml(title)}</text>
        <text x="8" y="${padT - 10}" fill="var(--muted)" font-size="10.5" text-anchor="start">${escapeHtml(yUnit)}</text>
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
  const padT = 40;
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
      <div class="chart-readout-row">
        <span class="chart-readout" aria-live="polite">Normalized to % of daily onsets (shared Y-axis) — hover or focus any hour</span>
        <span class="chart-legend-inline">
          <span><i class="legend-swatch" style="background:${colorA}"></i>${escapeHtml(labelA)}</span>
          <span><i class="legend-swatch" style="background:${colorB}"></i>${escapeHtml(labelB)}</span>
        </span>
      </div>
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="${escapeHtml(title)}">
        <text x="${padL}" y="18" fill="var(--text)" font-size="13" font-weight="600">${escapeHtml(title)}</text>
        <text x="8" y="${padT - 12}" fill="var(--muted)" font-size="10.5" text-anchor="start">% of day</text>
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

  container.querySelectorAll<SVGGElement>(".chart-bar").forEach((bar) => {
    const show = () => {
      const txt = bar.dataset.readout;
      if (txt) {
        readoutEl.textContent = txt;
        readoutEl.classList.add("active");
      }
    };
    const clear = () => {
      readoutEl.textContent = defaultText;
      readoutEl.classList.remove("active");
    };
    bar.addEventListener("mouseenter", show);
    bar.addEventListener("focus", show);
    bar.addEventListener("click", show);
    bar.addEventListener("mouseleave", clear);
    bar.addEventListener("blur", clear);
  });
}

export interface TimeSeriesOptions {
  timestamps: string[];
  values: number[];
  activeIdx: number;
  color: string;
  title: string;
  yUnit: string;
}

export function renderTimeSeriesSvg(opts: TimeSeriesOptions): string {
  const { timestamps, values, activeIdx, color, title, yUnit } = opts;
  const width = 340;
  const height = 148;
  const padL = 42;
  const padR = 10;
  const padT = 24;
  const padB = 24;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const n = Math.max(1, values.length);
  const maxVal = Math.max(0.01, ...values);
  const { top, ticks } = niceTicks(maxVal, 3);

  const pts = values.map((v, i) => {
    const x = padL + (n > 1 ? (i / (n - 1)) * plotW : plotW / 2);
    const y = padT + plotH - (v / top) * plotH;
    return [x, y] as const;
  });

  const linePath = pts.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const areaPath =
    pts.length > 0
      ? `${linePath} L${pts[pts.length - 1][0].toFixed(1)},${(padT + plotH).toFixed(1)} L${pts[0][0].toFixed(1)},${(padT + plotH).toFixed(1)} Z`
      : "";

  const grid = ticks
    .map((t) => {
      const y = padT + plotH - (t / top) * plotH;
      return `
        <line x1="${padL}" y1="${y.toFixed(1)}" x2="${width - padR}" y2="${y.toFixed(1)}"
              stroke="var(--border)" stroke-dasharray="${t === 0 ? "none" : "3 3"}" />
        <text x="${padL - 5}" y="${(y + 3).toFixed(1)}" fill="var(--muted)" font-size="9.5" text-anchor="end">${escapeHtml(t < 10 && !Number.isInteger(t) ? t.toFixed(2) : formatCompact(t))}</text>
      `;
    })
    .join("");

  const curIdx = Math.max(0, Math.min(n - 1, activeIdx));
  const curPt = pts[curIdx];
  const curVal = values[curIdx] ?? 0;
  const curTs = timestamps[curIdx] ? timestamps[curIdx].slice(11, 16) + "Z" : "";

  const startLbl = timestamps[0] ? timestamps[0].slice(5, 10) : "";
  const endLbl = timestamps[n - 1] ? timestamps[n - 1].slice(5, 10) : "";

  return `
    <div class="chart-wrap">
      <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="${escapeHtml(title)}">
        <text x="${padL}" y="14" fill="var(--text)" font-size="11" font-weight="600">${escapeHtml(title)}</text>
        <text x="2" y="${padT - 8}" fill="var(--muted)" font-size="9" text-anchor="start">${escapeHtml(yUnit)}</text>
        ${grid}
        ${areaPath ? `<path d="${areaPath}" fill="${color}" fill-opacity="0.18" />` : ""}
        ${linePath ? `<path d="${linePath}" fill="none" stroke="${color}" stroke-width="2" />` : ""}
        ${
          curPt
            ? `<line x1="${curPt[0].toFixed(1)}" y1="${padT}" x2="${curPt[0].toFixed(1)}" y2="${padT + plotH}" stroke="var(--text)" stroke-width="1" stroke-dasharray="2 2" />
               <circle cx="${curPt[0].toFixed(1)}" cy="${curPt[1].toFixed(1)}" r="3.5" fill="${color}" stroke="var(--bg)" stroke-width="1.2" />
               <text x="${Math.min(width - 4, Math.max(padL + 24, curPt[0])).toFixed(1)}" y="${padT + 10}" fill="var(--text)" font-size="9.5" font-weight="600" text-anchor="middle">${escapeHtml(curTs)}: ${curVal.toFixed(2)}</text>`
            : ""
        }
        <text x="${padL}" y="${height - 6}" fill="var(--muted)" font-size="9.5" text-anchor="start">${escapeHtml(startLbl)}</text>
        <text x="${width - padR}" y="${height - 6}" fill="var(--muted)" font-size="9.5" text-anchor="end">${escapeHtml(endLbl)}</text>
      </svg>
    </div>
  `;
}
