// Hourly rain from Met Office radar, drawn as a smooth image on the live map.
//
// `rain_radar.bin` (written by `csodata sync-radar`) is a deflate-compressed JSON
// header followed by one byte per grid cell per hour. The picture is smoothed between
// cells and fades between hours. The fade is visual only: no in-between value is ever
// shown as a figure.

import { fetchInflated, resolveRamp, type PlumeRamp } from "./plumeField";

export interface RainRadarHeader {
  version: number;
  timestamps: string[];
  /** Radar scans behind each hour. 0 means no radar for that hour. */
  scans: number[];
  scans_expected: number;
  lon0: number;
  lat1: number;
  dlon: number;
  dlat: number;
  w: number;
  h: number;
  levels: number;
  mm_min: number;
  mm_max: number;
  nodata_code: number;
  units: string;
  source: string;
  attribution: string;
  licence: string;
}

type Rgba = [number, number, number, number];

/** Image pixels per grid cell, west to east. */
const PX_PER_CELL = 4;
/** Outer grid cells faded out, so rain does not stop at a straight line. All lie outside the UK. */
const EDGE_CELLS = 5;
/** Rain below this draws nothing, so dry areas stay clear. */
export const RAIN_VISIBLE_MM = 0.1;
const LUT_SIZE = 512;
const LUT_MAX_MM = 10;

const mercatorY = (lat: number): number =>
  Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360));
const latFromMercatorY = (y: number): number =>
  ((2 * Math.atan(Math.exp(y)) - Math.PI / 2) * 180) / Math.PI;

/** Colour stops in mm. They match the key in index.html (`.legend-rain-bar`). */
export function rainRamp(css: CSSStyleDeclaration): PlumeRamp {
  const token = (name: string) => css.getPropertyValue(name).trim() || "transparent";
  return [
    [0.2, token("--rain-1")],
    [1, token("--rain-2")],
    [3, token("--rain-3")],
    [5, token("--rain-4")],
  ];
}

/** Colours for rain from RAIN_VISIBLE_MM to LUT_MAX_MM, evenly spaced in log(mm). */
function buildLut(ramp: Array<[number, Rgba]>): Uint8ClampedArray {
  const lut = new Uint8ClampedArray(LUT_SIZE * 4);
  const [firstMm, first] = ramp[0];
  const stops: Array<[number, Rgba]> = [
    [RAIN_VISIBLE_MM, [first[0], first[1], first[2], 0]],
    [firstMm, first],
    ...ramp.slice(1),
  ];
  const span = Math.log(LUT_MAX_MM / RAIN_VISIBLE_MM);
  for (let i = 0; i < LUT_SIZE; i++) {
    const mm = RAIN_VISIBLE_MM * Math.exp((i / (LUT_SIZE - 1)) * span);
    let k = 1;
    while (k < stops.length - 1 && stops[k][0] < mm) k++;
    const [m0, c0] = stops[k - 1];
    const [m1, c1] = stops[k];
    const f = Math.min(1, Math.max(0, Math.log(mm / m0) / Math.log(m1 / m0)));
    for (let c = 0; c < 4; c++) lut[i * 4 + c] = c0[c] + (c1[c] - c0[c]) * f;
  }
  return lut;
}

export class RainRadar {
  readonly header: RainRadarHeader;
  readonly width: number;
  readonly height: number;
  /** Each hour's grid, and the rain depth of each code in the file it came from. */
  private readonly frames: Array<{ codes: Uint8Array; mmOf: Float32Array; scans: number }> = [];
  private readonly frameByTime = new Map<number, number>();
  /** Grid row above each image row, and how far the row is towards the next one. */
  private readonly rowBase: Int32Array;
  private readonly rowFrac: Float32Array;
  /** Opacity by image row and column, below 1 only near the edge of the grid. */
  private readonly rowAlpha: Float32Array;
  private readonly colAlpha: Float32Array;

  constructor(header: RainRadarHeader, codes: Uint8Array) {
    this.header = header;
    const mmOf = new Float32Array(256);
    const ratio = header.mm_max / header.mm_min;
    for (let c = 1; c < header.levels; c++) {
      mmOf[c] = header.mm_min * ratio ** ((c - 1) / (header.levels - 2));
    }
    const size = header.w * header.h;
    header.timestamps.forEach((iso, i) => {
      this.frameByTime.set(Date.parse(iso), i);
      this.frames.push({
        codes: codes.subarray(i * size, (i + 1) * size),
        mmOf,
        scans: header.scans[i],
      });
    });

    // Rows are evenly spaced in Mercator, so the image lies flat on the web map.
    const { w, h, dlon, dlat, lat1 } = header;
    this.width = w * PX_PER_CELL;
    const yTop = mercatorY(lat1);
    const yBottom = mercatorY(lat1 - h * dlat);
    this.height = Math.round((this.width * (yTop - yBottom)) / ((w * dlon * Math.PI) / 180));
    this.rowBase = new Int32Array(this.height);
    this.rowFrac = new Float32Array(this.height);
    this.rowAlpha = new Float32Array(this.height);
    this.colAlpha = new Float32Array(this.width);
    const edge = (cell: number, n: number) =>
      Math.min(1, Math.max(0, Math.min(cell, n - cell) / EDGE_CELLS));
    for (let x = 0; x < this.width; x++) this.colAlpha[x] = edge((x + 0.5) / PX_PER_CELL, w);
    for (let y = 0; y < this.height; y++) {
      const lat = latFromMercatorY(yTop - ((y + 0.5) / this.height) * (yTop - yBottom));
      const r = (lat1 - lat) / dlat - 0.5;
      this.rowBase[y] = Math.floor(r);
      this.rowFrac[y] = r - Math.floor(r);
      this.rowAlpha[y] = edge(r + 0.5, h);
    }
  }

  /** Corners in MapLibre canvas-source order (NW, NE, SE, SW). */
  get coordinates(): [[number, number], [number, number], [number, number], [number, number]] {
    const { lon0, lat1, dlon, dlat, w, h } = this.header;
    const lon1 = lon0 + w * dlon;
    const lat0 = lat1 - h * dlat;
    return [
      [lon0, lat1],
      [lon1, lat1],
      [lon1, lat0],
      [lon0, lat0],
    ];
  }

  /** Frame for a timeline hour, or null when there is no radar for it. */
  frameAt(iso: string): number | null {
    const i = this.frameByTime.get(Date.parse(iso));
    return i !== undefined && this.frames[i].scans > 0 ? i : null;
  }

  /** Add the hours of another file on the same grid. Frame numbers already given stay valid. */
  addHours(other: RainRadar): void {
    for (const [time, i] of other.frameByTime) {
      if (this.frameByTime.has(time)) continue;
      this.frameByTime.set(time, this.frames.length);
      this.frames.push(other.frames[i]);
    }
  }

  /** Paint one hour. `image` must be `width` by `height`. */
  paint(frame: number, ramp: PlumeRamp, image: ImageData): void {
    const { w, h, nodata_code: nodata } = this.header;
    const lut = buildLut(resolveRamp(ramp));
    const lutScale = (LUT_SIZE - 1) / Math.log(LUT_MAX_MM / RAIN_VISIBLE_MM);
    const { codes, mmOf } = this.frames[frame];
    const px = image.data;
    px.fill(0);
    for (let y = 0; y < this.height; y++) {
      const r0 = Math.max(0, Math.min(h - 1, this.rowBase[y]));
      const r1 = Math.max(0, Math.min(h - 1, this.rowBase[y] + 1));
      const fy = this.rowFrac[y];
      const top = r0 * w;
      const bottom = r1 * w;
      for (let x = 0; x < this.width; x++) {
        const c = (x + 0.5) / PX_PER_CELL - 0.5;
        const cf = Math.floor(c);
        const c0 = cf < 0 ? 0 : cf;
        const c1 = cf + 1 >= w ? w - 1 : cf + 1;
        const a = codes[top + c0];
        const b = codes[top + c1];
        const d = codes[bottom + c0];
        const e = codes[bottom + c1];
        if ((a | b | d | e) === 0) continue;
        const fx = c - cf;
        // Cells without radar carry no weight, so they do not dim their neighbours.
        const wa = a === nodata ? 0 : (1 - fx) * (1 - fy);
        const wb = b === nodata ? 0 : fx * (1 - fy);
        const wd = d === nodata ? 0 : (1 - fx) * fy;
        const we = e === nodata ? 0 : fx * fy;
        const weight = wa + wb + wd + we;
        if (weight <= 0) continue;
        const mm = (wa * mmOf[a] + wb * mmOf[b] + wd * mmOf[d] + we * mmOf[e]) / weight;
        if (mm <= RAIN_VISIBLE_MM) continue;
        const i = Math.min(LUT_SIZE - 1, Math.round(Math.log(mm / RAIN_VISIBLE_MM) * lutScale)) * 4;
        const o = (y * this.width + x) * 4;
        px[o] = lut[i];
        px[o + 1] = lut[i + 1];
        px[o + 2] = lut[i + 2];
        // Fade towards the edge of the grid and the limit of radar cover.
        px[o + 3] = lut[i + 3] * weight * this.rowAlpha[y] * this.colAlpha[x];
      }
    }
  }
}

/** The canvas shown on the map, and the cross-fade between hours. */
export class RainCanvas {
  readonly canvas = document.createElement("canvas");
  private readonly from = document.createElement("canvas");
  private readonly to = document.createElement("canvas");
  private readonly image: ImageData;
  private readonly radar: RainRadar;
  private readonly onDraw: (moving: boolean) => void;
  private drawnKey = "";
  private lastChange = 0;
  private raf = 0;

  /** `onDraw` runs after every change to the canvas, with false for the last one. */
  constructor(radar: RainRadar, onDraw: (moving: boolean) => void) {
    this.radar = radar;
    this.onDraw = onDraw;
    for (const c of [this.canvas, this.from, this.to]) {
      c.width = radar.width;
      c.height = radar.height;
    }
    this.image = new ImageData(radar.width, radar.height);
  }

  /** Show an hour, or clear the picture when `frame` is null. */
  show(frame: number | null, theme: string, ramp: PlumeRamp, maxFadeMs: number): void {
    const key = `${frame ?? "none"}:${theme}`;
    if (key === this.drawnKey) return;
    this.drawnKey = key;
    cancelAnimationFrame(this.raf);

    const ctx = this.canvas.getContext("2d");
    const from = this.from.getContext("2d");
    const to = this.to.getContext("2d");
    if (!ctx || !from || !to) return;
    // Start from whatever is on screen, which may be part-way through a fade.
    from.clearRect(0, 0, this.from.width, this.from.height);
    from.drawImage(this.canvas, 0, 0);
    if (frame === null) {
      to.clearRect(0, 0, this.to.width, this.to.height);
    } else {
      this.radar.paint(frame, ramp, this.image);
      to.putImageData(this.image, 0, 0);
    }

    // Never fade for longer than the gap between hours, so fast playback keeps up.
    const now = performance.now();
    const fadeMs = Math.min(maxFadeMs, now - this.lastChange);
    this.lastChange = now;

    const draw = (t: number) => {
      // Adding the two pictures by weight keeps steady rain at a steady strength.
      ctx.globalCompositeOperation = "source-over";
      ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
      ctx.globalCompositeOperation = "lighter";
      ctx.globalAlpha = 1 - t;
      if (t < 1) ctx.drawImage(this.from, 0, 0);
      ctx.globalAlpha = t;
      ctx.drawImage(this.to, 0, 0);
      ctx.globalAlpha = 1;
      this.onDraw(t < 1);
    };
    if (fadeMs <= 0) {
      draw(1);
      return;
    }
    const step = () => {
      const t = Math.min(1, (performance.now() - now) / fadeMs);
      draw(t);
      if (t < 1) this.raf = requestAnimationFrame(step);
    };
    this.raf = requestAnimationFrame(step);
  }
}

export async function loadRainRadar(url: string): Promise<RainRadar | null> {
  const raw = await fetchInflated(url);
  if (!raw) return null;
  try {
    const headLen = new DataView(raw).getUint32(0, true);
    const header = JSON.parse(
      new TextDecoder().decode(new Uint8Array(raw, 4, headLen))
    ) as RainRadarHeader;
    const codes = new Uint8Array(raw, 4 + headLen);
    if (codes.length !== header.timestamps.length * header.w * header.h) return null;
    return new RainRadar(header, codes);
  } catch {
    return null;
  }
}
