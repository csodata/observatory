import type { DiurnalBin } from "./types";

export function renderDiurnalSvg(
  bins: DiurnalBin[],
  metric: "onset_count" | "active_minutes",
  color: string,
  title: string
): string {
  const width = 760;
  const height = 220;
  const padL = 56;
  const padR = 16;
  const padT = 28;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const maxVal = Math.max(1, ...bins.map((b) => b[metric]));
  const barW = plotW / Math.max(1, bins.length);

  const bars = bins
    .map((b, i) => {
      const v = b[metric];
      const h = (v / maxVal) * plotH;
      const x = padL + i * barW + 2;
      const y = padT + plotH - h;
      const label = i % 3 === 0 ? b.label.slice(0, 2) : "";
      return `
        <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(2, barW - 4).toFixed(1)}"
              height="${h.toFixed(1)}" fill="${color}" rx="2">
          <title>${b.label}: ${v.toLocaleString()}</title>
        </rect>
        ${
          label
            ? `<text x="${(x + barW / 2 - 2).toFixed(1)}" y="${height - 10}" fill="#93a4bf" font-size="11" text-anchor="middle">${label}</text>`
            : ""
        }
      `;
    })
    .join("");

  return `
    <svg viewBox="0 0 ${width} ${height}" width="100%" role="img" aria-label="${title}">
      <text x="${padL}" y="18" fill="#e6edf7" font-size="13" font-weight="600">${title}</text>
      <text x="${padL - 8}" y="${padT + 8}" fill="#93a4bf" font-size="11" text-anchor="end">${Math.round(maxVal).toLocaleString()}</text>
      <text x="${padL - 8}" y="${padT + plotH}" fill="#93a4bf" font-size="11" text-anchor="end">0</text>
      <line x1="${padL}" y1="${padT + plotH}" x2="${width - padR}" y2="${padT + plotH}" stroke="#273754" />
      ${bars}
    </svg>
  `;
}
