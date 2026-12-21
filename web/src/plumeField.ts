// Water-masked coastal plume field (plume model v2).
//
// The export (`plume_field.bin`, written by `csodata model-transport`) is a
// deflate-compressed bundle: a JSON header, then for each hourly frame and each
// window a sparse list of WGS84 pixels. Every pixel was computed on water cells
// of a 100 m OpenStreetMap-derived land mask, so no pixel here sits on land.
// Cumulative mode adds frames together in the browser; because each addend is
// already water-masked, the sum is too.

export interface PlumeFieldWindow {
  lon0: number;
  lat1: number;
  w: number;
  h: number;
}

export interface PlumeFieldHeader {
  version: number;
  timestamps: string[];
  dlon: number;
  dlat: number;
  windows: PlumeFieldWindow[];
  v_max_pers: number;
  v_max_bact: number;
  log_decades: number;
  units: string;
  forcing_tier: string;
  forcing_note?: string;
  mask_source: string;
  mask_attribution?: string;
  land_cells_nonzero: number;
}

interface SparseCells {
  idx: Uint32Array;
  pers: Float32Array;
  bact: Float32Array;
}

export type PlumeTracer = "persistent" | "bacteria";

/** Colour stops: [position 0..1, css colour]. */
export type PlumeRamp = Array<[number, string]>;

export class PlumeField {
  readonly header: PlumeFieldHeader;
  private readonly frames: SparseCells[][];
  private dense: Float32Array[] = [];
  private cumulativeMax: Record<PlumeTracer, number | null> = { persistent: null, bacteria: null };

  constructor(header: PlumeFieldHeader, frames: SparseCells[][]) {
    this.header = header;
    this.frames = frames;
  }

  get frameCount(): number {
    return this.frames.length;
  }

  /** Corner coordinates for a window, in MapLibre image-source order (NW, NE, SE, SW). */
  windowCoordinates(i: number): [[number, number], [number, number], [number, number], [number, number]] {
    const win = this.header.windows[i];
    const lon1 = win.lon0 + win.w * this.header.dlon;
    const lat0 = win.lat1 - win.h * this.header.dlat;
    return [
      [win.lon0, win.lat1],
      [lon1, win.lat1],
      [lon1, lat0],
      [win.lon0, lat0],
    ];
  }

  /** Fill dense per-window value grids for a frame (single hour or cumulative). */
  compute(frameIdx: number, cumulative: boolean, tracer: PlumeTracer): Float32Array[] {
    const idx = Math.max(0, Math.min(this.frames.length - 1, frameIdx));
    const wins = this.header.windows;
    if (this.dense.length !== wins.length) {
      this.dense = wins.map((w) => new Float32Array(w.w * w.h));
    }
    for (const d of this.dense) d.fill(0);
    const start = cumulative ? 0 : idx;
    for (let f = start; f <= idx; f++) {
      const frame = this.frames[f];
      if (!frame) continue;
      for (let wi = 0; wi < frame.length; wi++) {
        const cells = frame[wi];
        const out = this.dense[wi];
        const vals = tracer === "bacteria" ? cells.bact : cells.pers;
        for (let k = 0; k < cells.idx.length; k++) out[cells.idx[k]] += vals[k];
      }
    }
    return this.dense;
  }

  /** Reference value for colour scaling: fixed over the whole timeline for a mode. */
  referenceMax(cumulative: boolean, tracer: PlumeTracer): number {
    if (!cumulative) {
      const v = tracer === "bacteria" ? this.header.v_max_bact : this.header.v_max_pers;
      return v > 0 ? v : 1;
    }
    const cached = this.cumulativeMax[tracer];
    if (cached !== null) return cached;
    const dense = this.compute(this.frames.length - 1, true, tracer);
    let max = 0;
    for (const d of dense) for (let k = 0; k < d.length; k++) if (d[k] > max) max = d[k];
    this.cumulativeMax[tracer] = max > 0 ? max : 1;
    return this.cumulativeMax[tracer] as number;
  }

  /** Value of the last computed field at a coordinate, or null off the field. */
  valueAt(lon: number, lat: number): number | null {
    const { dlon, dlat, windows } = this.header;
    for (let i = 0; i < windows.length; i++) {
      const win = windows[i];
      const col = Math.floor((lon - win.lon0) / dlon);
      const row = Math.floor((win.lat1 - lat) / dlat);
      if (col < 0 || row < 0 || col >= win.w || row >= win.h) continue;
      const v = this.dense[i]?.[row * win.w + col] ?? 0;
      if (v > 0) return v;
    }
    return null;
  }
}

function decodeQ(q: number, vMax: number, decades: number): number {
  return q === 0 ? 0 : vMax * 10 ** (((q - 1) / 254) * decades - decades);
}

async function inflate(buf: ArrayBuffer): Promise<ArrayBuffer> {
  const stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream("deflate"));
  return new Response(stream).arrayBuffer();
}

export async function loadPlumeField(url: string): Promise<PlumeField | null> {
  try {
    const res = await fetch(url);
    if (!res.ok) return null;
    const raw = await inflate(await res.arrayBuffer());
    const view = new DataView(raw);
    const headLen = view.getUint32(0, true);
    const header = JSON.parse(
      new TextDecoder().decode(new Uint8Array(raw, 4, headLen))
    ) as PlumeFieldHeader;
    const nWin = header.windows.length;
    const frames: SparseCells[][] = [];
    let off = 4 + headLen;
    const decades = header.log_decades;
    while (off < raw.byteLength) {
      const frame: SparseCells[] = [];
      for (let wi = 0; wi < nWin; wi++) {
        const count = view.getUint32(off, true);
        off += 4;
        const idx = new Uint32Array(count);
        let acc = 0;
        for (let k = 0; k < count; k++) {
          acc += view.getUint32(off + 4 * k, true);
          idx[k] = acc;
        }
        off += 4 * count;
        const qp = new Uint8Array(raw, off, count);
        off += count;
        const qb = new Uint8Array(raw, off, count);
        off += count;
        const pers = new Float32Array(count);
        const bact = new Float32Array(count);
        for (let k = 0; k < count; k++) {
          pers[k] = decodeQ(qp[k], header.v_max_pers, decades);
          bact[k] = decodeQ(qb[k], header.v_max_bact, decades);
        }
        frame.push({ idx, pers, bact });
      }
      frames.push(frame);
    }
    return new PlumeField(header, frames);
  } catch {
    return null;
  }
}

/** Resolve CSS colours (tokens) to RGBA bytes once per theme. */
export function resolveRamp(ramp: PlumeRamp): Array<[number, [number, number, number, number]]> {
  const canvas = document.createElement("canvas");
  canvas.width = 1;
  canvas.height = 1;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  return ramp.map(([pos, css]) => {
    if (!ctx) return [pos, [0, 0, 0, 0]];
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = css;
    ctx.fillRect(0, 0, 1, 1);
    const d = ctx.getImageData(0, 0, 1, 1).data;
    // getImageData returns premultiplied-then-unpremultiplied bytes; alpha is exact enough here.
    return [pos, [d[0], d[1], d[2], d[3]]];
  });
}

const HATCH_SPACING = 5;
const BASE_OPACITY = 0.75;
const HATCH_BOOST = 1.35;
/** Below this share of the log range a pixel is left transparent. */
const VISIBLE_FLOOR = 0.02;
/** Colour range in decades below the reference maximum. */
const COLOUR_DECADES = 2.5;

/**
 * Paint one window's values into an ImageData using the modelled ramp, with a
 * diagonal hatch (modelled-tier styling) and reduced opacity.
 */
export function paintWindow(
  values: Float32Array,
  width: number,
  height: number,
  vRef: number,
  ramp: Array<[number, [number, number, number, number]]>,
  image: ImageData
): void {
  const px = image.data;
  px.fill(0);
  for (let i = 0; i < values.length; i++) {
    const v = values[i];
    if (v <= 0) continue;
    const t = Math.min(1, Math.max(0, (Math.log10(v / vRef) + COLOUR_DECADES) / COLOUR_DECADES));
    if (t < VISIBLE_FLOOR) continue;
    let k = 1;
    while (k < ramp.length - 1 && ramp[k][0] < t) k++;
    const [p0, c0] = ramp[k - 1];
    const [p1, c1] = ramp[k];
    const f = p1 > p0 ? (t - p0) / (p1 - p0) : 0;
    const x = i % width;
    const y = (i - x) / width;
    const hatch = (x + y) % HATCH_SPACING === 0 ? HATCH_BOOST : 1;
    const o = i * 4;
    px[o] = c0[0] + (c1[0] - c0[0]) * f;
    px[o + 1] = c0[1] + (c1[1] - c0[1]) * f;
    px[o + 2] = c0[2] + (c1[2] - c0[2]) * f;
    const alpha = (c0[3] + (c1[3] - c0[3]) * f) * BASE_OPACITY * hatch;
    // Keep faint tails visible enough to read the extent.
    px[o + 3] = Math.min(255, Math.max(alpha, 40 * BASE_OPACITY));
  }
  void height;
}
