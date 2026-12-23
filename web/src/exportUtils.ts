import { countPhrase } from "./annualCounts";
import { formatUkDateTime } from "./format";
import type { EntitySummary, OutfallFeature } from "./types";

export interface CitationContext {
  title: string;
  source: string;
  tier: "Observed" | "Derived" | "Reported" | "Modelled";
  buildDateIso?: string | null;
  url?: string;
}

const PAPER_DOI = "10.1039/D4EW00693C";

let datasetVersion: string | null = null;

/** Identifier of the data build being viewed; included in every citation. */
export function setDatasetVersion(v: string | null | undefined): void {
  datasetVersion = v ?? null;
}

export function getDatasetVersion(): string | null {
  return datasetVersion;
}

export function buildCitationText(ctx: CitationContext): string {
  const dateStr = ctx.buildDateIso ? formatUkDateTime(ctx.buildDateIso) : formatUkDateTime(new Date().toISOString());
  const url = ctx.url ?? (typeof window !== "undefined" ? window.location.href : "");
  const version = datasetVersion ? ` Dataset version ${datasetVersion}.` : "";
  return `UK Storm Overflow Observatory (csodata v2). ${ctx.title}. ${ctx.source} (${ctx.tier}). Built ${dateStr}.${version} ${url}. Method: Ford et al. (2025), DOI: ${PAPER_DOI}`;
}

type CsvCell = string | number | boolean | null | undefined;

function csvEscape(v: CsvCell): string {
  if (v === null || v === undefined) return "";
  const s = String(v);
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

/** Download rows as CSV. The first line names the dataset version and source. */
export function downloadCsv(filename: string, header: string[], rows: CsvCell[][]): void {
  const lines = [
    `# UK Storm Overflow Observatory${datasetVersion ? `, dataset version ${datasetVersion}` : ""}. ${typeof window !== "undefined" ? window.location.href : ""}`,
    header.map(csvEscape).join(","),
    ...rows.map((r) => r.map(csvEscape).join(",")),
  ];
  const blob = new Blob([lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

/** One row per monitor, plain column names, for any list of outfall features. */
export function downloadOutfallsCsv(filename: string, features: OutfallFeature[]): void {
  downloadCsv(
    filename,
    [
      "monitor_uid", "monitor_name", "company", "feed_id", "status", "status_since_utc",
      "latest_start_utc", "latest_stop_utc", "receiving_water", "constituency", "bathing_water",
      "shellfish_water", "latitude", "longitude", "annual_return_year", "annual_counted_spills",
      "annual_hours", "annual_monitor_working_pct", "annual_events_scotland",
      "annual_days_with_data_scotland", "permit",
    ],
    features.map((f) => {
      const p = f.properties;
      return [
        p.u, p.n, p.c, p.id, p.s, p.ss, p.ls, p.le, p.w, p.co, p.bw, p.sf,
        f.geometry.coordinates[1], f.geometry.coordinates[0], p.ey, p.es, p.eh, p.eu, p.ee, p.ed, p.p,
      ];
    })
  );
}

export async function copyCitation(ctx: CitationContext, buttonEl?: HTMLButtonElement | null): Promise<boolean> {
  const text = buildCitationText(ctx);
  let ok = false;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      ok = true;
    }
  } catch {
    ok = false;
  }
  if (!ok) {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      ok = document.execCommand("copy");
      ta.remove();
    } catch {
      ok = false;
    }
  }
  if (buttonEl) {
    const prev = buttonEl.textContent;
    buttonEl.textContent = ok ? "Copied citation" : "Copy failed";
    window.setTimeout(() => {
      if (prev) buttonEl.textContent = prev;
    }, 1800);
  }
  return ok;
}

function resolveCssToken(name: string, fallback: string): string {
  const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return val || fallback;
}

function inlineSvgCssVars(svg: SVGSVGElement): string {
  const style = getComputedStyle(document.documentElement);
  const raw = new XMLSerializer().serializeToString(svg);
  return raw.replace(/var\((--[a-zA-Z0-9_-]+)\)/g, (_m, varName: string) => {
    const resolved = style.getPropertyValue(varName).trim();
    return resolved || "currentColor";
  });
}

function triggerPngDownload(canvas: HTMLCanvasElement, filename: string): void {
  const a = document.createElement("a");
  a.download = filename;
  a.href = canvas.toDataURL("image/png");
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export async function downloadSvgChartAsPng(
  containerEl: HTMLElement,
  meta: {
    title: string;
    subtitle: string;
    source: string;
    tier: string;
    buildDateIso?: string | null;
    filename?: string;
  }
): Promise<void> {
  const svg = containerEl.querySelector("svg");
  if (!svg) return;

  const clone = svg.cloneNode(true) as SVGSVGElement;
  const vb = svg.viewBox.baseVal;
  const svgW = vb && vb.width > 0 ? vb.width : svg.clientWidth || 760;
  const svgH = vb && vb.height > 0 ? vb.height : svg.clientHeight || 260;
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("width", String(svgW));
  clone.setAttribute("height", String(svgH));
  // On its own the drawing no longer inherits the page's font.
  clone.setAttribute("font-family", getComputedStyle(document.body).fontFamily);

  const svgStr = inlineSvgCssVars(clone);
  const blob = new Blob([svgStr], { type: "image/svg+xml;charset=utf-8" });
  const blobUrl = URL.createObjectURL(blob);

  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = reject;
      el.src = blobUrl;
    });

    const scale = 2;
    const pad = 28;
    const headerH = 56;
    const footerH = 38;
    const canvasW = Math.round(svgW + pad * 2);
    const canvasH = Math.round(svgH + headerH + footerH + pad * 2);

    const canvas = document.createElement("canvas");
    canvas.width = canvasW * scale;
    canvas.height = canvasH * scale;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.scale(scale, scale);

    const bg = resolveCssToken("--surface", "white");
    const textCol = resolveCssToken("--text", "black");
    const mutedCol = resolveCssToken("--muted", "gray");
    const borderCol = resolveCssToken("--border", "gray");

    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, canvasW, canvasH);

    ctx.fillStyle = textCol;
    ctx.font = "600 17px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
    ctx.fillText(meta.title, pad, pad + 18, canvasW - pad * 2);

    ctx.fillStyle = mutedCol;
    ctx.font = "400 12.5px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
    ctx.fillText(meta.subtitle, pad, pad + 38, canvasW - pad * 2);

    ctx.drawImage(img, pad, pad + headerH, svgW, svgH);

    ctx.strokeStyle = borderCol;
    ctx.beginPath();
    ctx.moveTo(pad, canvasH - pad - footerH + 10);
    ctx.lineTo(canvasW - pad, canvasH - pad - footerH + 10);
    ctx.stroke();

    const dateStr = meta.buildDateIso
      ? formatUkDateTime(meta.buildDateIso)
      : formatUkDateTime(new Date().toISOString());
    ctx.fillStyle = mutedCol;
    ctx.font = "400 11px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
    ctx.fillText(
      `UK Storm Overflow Observatory (csodata v2) · ${meta.source} (${meta.tier}) · Built ${dateStr} · DOI: ${PAPER_DOI}`,
      pad,
      canvasH - pad - 6,
      canvasW - pad * 2
    );

    const slug = (meta.filename ?? meta.title)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "")
      .slice(0, 60);
    triggerPngDownload(canvas, `${slug || "observatory-chart"}.png`);
  } finally {
    URL.revokeObjectURL(blobUrl);
  }
}

export function downloadEntitySummaryCardPng(
  entity: EntitySummary,
  buildDateIso: string | null | undefined,
  url: string
): void {
  const width = 1200;
  const height = 630;
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const bg = resolveCssToken("--bg", "black");
  const surface = resolveCssToken("--surface", "white");
  const border = resolveCssToken("--border", "gray");
  const textCol = resolveCssToken("--text", "black");
  const mutedCol = resolveCssToken("--muted", "gray");
  const accent = resolveCssToken("--accent", "blue");

  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, width, height);

  // Main card container
  ctx.fillStyle = surface;
  ctx.strokeStyle = border;
  ctx.lineWidth = 2;
  ctx.fillRect(40, 40, width - 80, height - 80);
  ctx.strokeRect(40, 40, width - 80, height - 80);

  // Top accent bar
  ctx.fillStyle = accent;
  ctx.fillRect(40, 40, width - 80, 8);

  const kindNames: Record<EntitySummary["kind"], string> = {
    constituency: "Westminster Constituency",
    senedd: "Welsh Senedd Constituency",
    beach: "Designated Bathing Water",
    shellfish: "Shellfish Water",
    river: "River Catchment",
    aonb: "AONB / National Landscape",
  };

  ctx.fillStyle = mutedCol;
  ctx.font = "600 20px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
  ctx.fillText(
    `UK Storm Overflow Observatory · ${entity.designated === false ? "Bathing Water, Not Designated" : kindNames[entity.kind]} · ${entity.country}`,
    80,
    108
  );

  ctx.fillStyle = textCol;
  ctx.font = "700 44px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
  ctx.fillText(entity.name, 80, 166, width - 160);

  const yearLbl = entity.latest_year ? `${entity.latest_year} annual return (Reported)` : "Live monitor summary (Observed)";
  ctx.fillStyle = mutedCol;
  ctx.font = "400 22px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
  ctx.fillText(
    `${entity.assets.toLocaleString()} monitored storm overflows · ${yearLbl}`,
    80,
    206,
    width - 160
  );

  // 4 KPI boxes
  const kpis = [
    {
      label: "Hours per monitor",
      value: `${entity.latest_hours_per_monitor.toLocaleString()} h`,
      sub: entity.latest_year ? `${entity.latest_year} annual return` : "—",
    },
    {
      label: "Total spill hours",
      value: `${entity.latest_hours.toLocaleString()} h`,
      sub: countPhrase(entity.latest_spills, entity.latest_events),
    },
    {
      label: "Discharging now",
      value: entity.discharging.toLocaleString(),
      sub: `${entity.recent_48h.toLocaleString()} recent ≤48 h · ${entity.offline.toLocaleString()} offline`,
    },
    {
      label: "Low / zero reporting",
      value: entity.working_known ? (entity.low_reporting_lt50 + entity.zero_reporting).toLocaleString() : "—",
      sub: entity.working_known
        ? `${entity.zero_reporting.toLocaleString()} at 0% · ${entity.low_reporting_lt50.toLocaleString()} at <50%`
        : "Not reported here",
    },
  ];

  const boxW = 246;
  const boxH = 165;
  const startY = 260;
  kpis.forEach((k, idx) => {
    const x = 80 + idx * (boxW + 18);
    ctx.fillStyle = bg;
    ctx.strokeStyle = border;
    ctx.lineWidth = 1.5;
    ctx.fillRect(x, startY, boxW, boxH);
    ctx.strokeRect(x, startY, boxW, boxH);

    ctx.fillStyle = mutedCol;
    ctx.font = "600 16px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
    ctx.fillText(k.label, x + 18, startY + 34, boxW - 36);

    ctx.fillStyle = textCol;
    ctx.font = "700 34px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
    ctx.fillText(k.value, x + 18, startY + 92, boxW - 36);

    ctx.fillStyle = mutedCol;
    ctx.font = "400 14px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
    ctx.fillText(k.sub, x + 18, startY + 132, boxW - 36);
  });

  // Footer
  const dateStr = buildDateIso
    ? formatUkDateTime(buildDateIso)
    : formatUkDateTime(new Date().toISOString());
  ctx.fillStyle = mutedCol;
  ctx.font = "400 16px -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
  ctx.fillText(
    `Source: EA, NRW, SEPA annual returns (Reported) & live feeds (Observed). Built ${dateStr}.`,
    80,
    510,
    width - 160
  );
  ctx.fillText(`Method: Ford et al. (2025) DOI: ${PAPER_DOI} · ${url}`, 80, 542, width - 160);

  triggerPngDownload(canvas, `csodata-${entity.kind}-${entity.slug}.png`);
}
