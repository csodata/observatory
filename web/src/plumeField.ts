// Water-masked coastal plume field (plume model v2).
//
// The export (`plume_field.bin`, written by `csodata model-transport`) is a
// deflate-compressed bundle: a JSON header, run-length cell indices for each
// hourly frame and window, and the persistent tracer. The E. coli tracer
// (`plume_field_bact.bin`) and sampled particles (`plume_particles.bin`) are
// separate files fetched only when shown, to keep the default download small. Every pixel was computed on water cells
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
  q_levels: number;
  index_bytes: number;
  pers_bytes: number;
  bact_file: string;
}

/** Values are kept as one-byte codes, so several days of hours fit in a phone's memory. */
interface SparseCells {
  idx: Uint32Array;
  pers: Uint8Array;
  bact: Uint8Array | null;
}

/** The hours that came from one file, and the value of each code in it. */
interface FieldPart {
  header: PlumeFieldHeader;
  frames: SparseCells[][];
  persOf: Float32Array;
  bactOf: Float32Array;
}

export type PlumeTracer = "persistent" | "bacteria";

/** Colour stops: [position 0..1, css colour]. */
export type PlumeRamp = Array<[number, string]>;

export class PlumeField {
  readonly header: PlumeFieldHeader;
  /** In time order. The last part is the latest hours, which `header` describes. */
  private parts: FieldPart[];
  /** Hours of the earlier part that are left out of the timeline. */
  private skipped = 0;
  private dense: Array<Float32Array | undefined> = [];
  /** Cells of `dense` above zero, so that clearing and painting skip the empty sea. */
  private filled: Uint32Array[] = [];
  private filledCount: number[] = [];
  private computedKey = "";
  private cumulativeMax: Record<PlumeTracer, number | null> = { persistent: null, bacteria: null };

  constructor(header: PlumeFieldHeader, frames: SparseCells[][]) {
    this.header = header;
    this.parts = [
      {
        header,
        frames,
        persOf: codeValues(header.v_max_pers, header),
        bactOf: codeValues(header.v_max_bact, header),
      },
    ];
  }

  get frameCount(): number {
    return this.parts.reduce((n, p) => n + p.frames.length, 0) - this.skipped;
  }

  /** Files of the parts on the timeline whose E. coli tracer is not loaded yet. */
  get missingBacteria(): PlumeFieldHeader[] {
    return this.shownParts()
      .filter((p) => p.frames.some((f) => f.some((c) => c.bact === null)))
      .map((p) => p.header);
  }

  private shownParts(): FieldPart[] {
    return this.skipped > 0 ? this.parts.slice(1) : this.parts;
  }

  /** Whether the hours before the latest file have been added. */
  get hasEarlier(): boolean {
    return this.parts.length > 1;
  }

  /** Add the hours before these. False if the two files are not from one build. */
  prepend(earlier: PlumeField): boolean {
    const key = (h: PlumeFieldHeader) => JSON.stringify([h.windows, h.dlon, h.dlat]);
    const last = earlier.header.timestamps[earlier.header.timestamps.length - 1];
    const gap = Date.parse(this.header.timestamps[0]) - Date.parse(last);
    if (gap !== 3_600_000 || key(earlier.header) !== key(this.header)) return false;
    this.parts = [...earlier.parts, ...this.parts];
    this.reset();
    return true;
  }

  /** Show every loaded hour, or only the latest file's hours. */
  showEarlier(show: boolean): void {
    const skipped = show || this.parts.length < 2 ? 0 : this.parts[0].frames.length;
    if (skipped === this.skipped) return;
    this.skipped = skipped;
    this.reset();
  }

  private reset(): void {
    this.cumulativeMax = { persistent: null, bacteria: null };
    this.computedKey = "";
  }

  /** Attach the E. coli tracer (same cells, same order as the main file). */
  attachBacteria(raw: ArrayBuffer, file: PlumeFieldHeader): void {
    const codes = new Uint8Array(raw);
    let off = 0;
    for (const frame of this.parts.find((p) => p.header === file)?.frames ?? []) {
      for (const cells of frame) {
        cells.bact = decodeDeltaCodes(codes, off, cells.idx.length);
        off += cells.idx.length;
      }
    }
    this.reset();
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
  compute(frameIdx: number, cumulative: boolean, tracer: PlumeTracer): Array<Float32Array | undefined> {
    const idx = Math.max(0, Math.min(this.frameCount - 1, frameIdx));
    const wins = this.header.windows;
    if (this.filled.length !== wins.length) {
      this.dense = new Array<Float32Array | undefined>(wins.length).fill(undefined);
      this.filled = wins.map(() => new Uint32Array(1024));
      this.filledCount = wins.map(() => 0);
    }
    const key = `${idx}:${cumulative ? 1 : 0}:${tracer}`;
    if (key === this.computedKey) return this.dense;
    this.computedKey = key;
    for (let wi = 0; wi < wins.length; wi++) {
      const out = this.dense[wi];
      if (out) for (const c of this.filledCells(wi)) out[c] = 0;
      this.filledCount[wi] = 0;
    }
    let first = 0;
    for (const part of this.shownParts()) {
      const valueOf = tracer === "bacteria" ? part.bactOf : part.persOf;
      const from = Math.max(cumulative ? 0 : idx, first);
      const to = Math.min(idx, first + part.frames.length - 1);
      for (let f = from; f <= to; f++) this.addFrame(part.frames[f - first], valueOf, tracer);
      first += part.frames.length;
    }
    return this.dense;
  }

  private addFrame(frame: SparseCells[], valueOf: Float32Array, tracer: PlumeTracer): void {
    for (let wi = 0; wi < frame.length; wi++) {
      const cells = frame[wi];
      const codes = tracer === "bacteria" ? cells.bact : cells.pers;
      if (!codes || cells.idx.length === 0) continue;
      const win = this.header.windows[wi];
      // Only windows with values need a grid, which is about 1 MB each.
      const out = (this.dense[wi] ??= new Float32Array(win.w * win.h));
      let filled = this.filled[wi];
      let n = this.filledCount[wi];
      if (n + cells.idx.length > filled.length) {
        filled = new Uint32Array(Math.min(out.length, 2 * (n + cells.idx.length)));
        filled.set(this.filledCells(wi));
        this.filled[wi] = filled;
      }
      for (let k = 0; k < cells.idx.length; k++) {
        if (codes[k] === 0) continue;
        const c = cells.idx[k];
        if (out[c] === 0) filled[n++] = c;
        out[c] += valueOf[codes[k]];
      }
      this.filledCount[wi] = n;
    }
  }

  /** Indices of the cells above zero in a window of the last computed field. */
  filledCells(i: number): Uint32Array {
    return this.filled[i].subarray(0, this.filledCount[i]);
  }

  /** Reference value for colour scaling: fixed over the whole timeline for a mode. */
  referenceMax(cumulative: boolean, tracer: PlumeTracer): number {
    if (!cumulative) {
      const peaks = this.shownParts().map(({ header: h }) =>
        tracer === "bacteria" ? h.v_max_bact : h.v_max_pers
      );
      const v = Math.max(...peaks);
      return v > 0 ? v : 1;
    }
    const cached = this.cumulativeMax[tracer];
    if (cached !== null) return cached;
    const dense = this.compute(this.frameCount - 1, true, tracer);
    let max = 0;
    dense.forEach((d, i) => {
      if (d) for (const c of this.filledCells(i)) if (d[c] > max) max = d[c];
    });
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

/** Undo the neighbour differences of `_delta_bytes` in coastal_plume.py. */
function decodeDeltaCodes(codes: Uint8Array, offset: number, count: number): Uint8Array {
  const out = new Uint8Array(count);
  let q = 0;
  for (let k = 0; k < count; k++) {
    q = (q + codes[offset + k]) & 0xff;
    out[k] = q;
  }
  return out;
}

/** Value of each code: 0 is none, 1 to `q_levels` are log-spaced up to `vMax`. */
function codeValues(vMax: number, header: PlumeFieldHeader): Float32Array {
  const { q_levels: levels, log_decades: decades } = header;
  const out = new Float32Array(256);
  for (let code = 1; code <= levels; code++) {
    out[code] = vMax * 10 ** (((code - 1) / (levels - 1)) * decades - decades);
  }
  return out;
}

async function inflate(buf: ArrayBuffer): Promise<ArrayBuffer> {
  const stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream("deflate"));
  return new Response(stream).arrayBuffer();
}

export async function fetchInflated(url: string): Promise<ArrayBuffer | null> {
  try {
    const res = await fetch(url);
    if (!res.ok) return null;
    return await inflate(await res.arrayBuffer());
  } catch {
    return null;
  }
}

export async function loadPlumeField(url: string): Promise<PlumeField | null> {
  const raw = await fetchInflated(url);
  if (!raw) return null;
  try {
    const view = new DataView(raw);
    const headLen = view.getUint32(0, true);
    const header = JSON.parse(
      new TextDecoder().decode(new Uint8Array(raw, 4, headLen))
    ) as PlumeFieldHeader;
    const bytes = new Uint8Array(raw);
    let io = 4 + headLen;
    const idxEnd = io + header.index_bytes;
    const persStart = idxEnd;
    let vo = 0;
    const readLeb = (): number => {
      let value = 0;
      let mult = 1;
      for (;;) {
        const b = bytes[io++];
        value += (b & 0x7f) * mult;
        if (b < 0x80) return value;
        mult *= 128;
      }
    };
    const frames: SparseCells[][] = [];
    const nWin = header.windows.length;
    while (io < idxEnd) {
      const frame: SparseCells[] = [];
      for (let wi = 0; wi < nWin; wi++) {
        const nRuns = readLeb();
        const starts: number[] = [];
        const lens: number[] = [];
        let start = 0;
        let count = 0;
        for (let r = 0; r < nRuns; r++) {
          start += readLeb();
          const len = readLeb();
          starts.push(start);
          lens.push(len);
          count += len;
        }
        const idx = new Uint32Array(count);
        let k = 0;
        for (let r = 0; r < nRuns; r++) for (let j = 0; j < lens[r]; j++) idx[k++] = starts[r] + j;
        const pers = decodeDeltaCodes(bytes, persStart + vo, count);
        vo += count;
        frame.push({ idx, pers, bact: null });
      }
      frames.push(frame);
    }
    return new PlumeField(header, frames);
  } catch {
    return null;
  }
}

/** Fetch the E. coli layer for the hours on an already-loaded field's timeline. */
export async function loadPlumeBacteria(field: PlumeField, baseUrl: string): Promise<boolean> {
  const files = field.missingBacteria;
  const raws = await Promise.all(files.map((h) => fetchInflated(`${baseUrl}${h.bact_file}`)));
  raws.forEach((raw, i) => raw && field.attachBacteria(raw, files[i]));
  return raws.every(Boolean);
}

/** Sampled model particles per frame: [lon, lat, isRiverMouth]. */
export async function loadPlumeParticles(url: string): Promise<Array<Array<[number, number, number]>> | null> {
  const raw = await fetchInflated(url);
  if (!raw) return null;
  const view = new DataView(raw);
  const frames: Array<Array<[number, number, number]>> = [];
  let off = 0;
  while (off < raw.byteLength) {
    const n = view.getUint32(off, true);
    off += 4;
    const frame: Array<[number, number, number]> = [];
    for (let k = 0; k < n; k++) {
      frame.push([
        view.getInt32(off + 4 * k, true) / 1e4,
        view.getInt32(off + 4 * n + 4 * k, true) / 1e4,
        view.getUint8(off + 8 * n + k),
      ]);
    }
    off += 9 * n;
    frames.push(frame);
  }
  return frames;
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

/**
 * Image pixels per grid cell along each axis when zoomed in. The hatch is drawn
 * on these sub-pixels so its lines are a fraction of a cell wide: drawn per
 * cell, a 1-cell hatch line reads as diagonal banding in the data at close zoom.
 */
const PLUME_SUPERSAMPLE = 3;
/** Screen pixels a cell must cover before its hatch can be made out. */
const HATCH_MIN_CELL_PX = 2;

/**
 * Image pixels per grid cell for a window whose cells cover `cellPx` screen pixels.
 *
 * MapLibre expects mipmaps for square power-of-two images and draws them black
 * without, so a window of that size always gets the finer image.
 */
export function plumeScale(cellPx: number, win: PlumeFieldWindow): number {
  const powerOfTwoSquare = win.w === win.h && (win.w & (win.w - 1)) === 0;
  return cellPx >= HATCH_MIN_CELL_PX || powerOfTwoSquare ? PLUME_SUPERSAMPLE : 1;
}

/** Hatch period in sub-pixels (5 / 3 ≈ 1.7 cells, lines 1/3 of a cell wide). */
const HATCH_SPACING = 5;
const BASE_OPACITY = 0.75;
const HATCH_BOOST = 1.35;
/** Average strength of a hatched cell, used where the lines are too fine to draw. */
const HATCH_MEAN = (HATCH_SPACING - 1 + HATCH_BOOST) / HATCH_SPACING;
/** Below this share of the log range a pixel is left transparent. */
const VISIBLE_FLOOR = 0.02;
/** Colour range in decades below the reference maximum. */
const COLOUR_DECADES = 2.5;

/**
 * Paint one window's values into a blank ImageData using the modelled ramp, with
 * a fine diagonal hatch (modelled-tier styling) and reduced opacity.
 *
 * `cells` lists the cells to paint. `image` must be `scale` times `width` pixels
 * across, with `scale` from `plumeScale`; at 1 the hatch is left out.
 * `originCol` and `originRow` are the window's offset on the global grid, so
 * hatch lines run on unbroken across window edges.
 */
export function paintWindow(
  values: Float32Array,
  cells: Uint32Array,
  width: number,
  scale: number,
  vRef: number,
  ramp: Array<[number, [number, number, number, number]]>,
  image: ImageData,
  originCol: number,
  originRow: number
): void {
  const s = scale;
  const px = image.data;
  const stride = width * s;
  // Phase of the hatch at this window's top-left sub-pixel.
  const phase0 = (((originCol + originRow) * s) % HATCH_SPACING + HATCH_SPACING) % HATCH_SPACING;
  for (const i of cells) {
    const t = Math.min(1, Math.max(0, (Math.log10(values[i] / vRef) + COLOUR_DECADES) / COLOUR_DECADES));
    if (t < VISIBLE_FLOOR) continue;
    let k = 1;
    while (k < ramp.length - 1 && ramp[k][0] < t) k++;
    const [p0, c0] = ramp[k - 1];
    const [p1, c1] = ramp[k];
    const f = p1 > p0 ? (t - p0) / (p1 - p0) : 0;
    const r = c0[0] + (c1[0] - c0[0]) * f;
    const g = c0[1] + (c1[1] - c0[1]) * f;
    const b = c0[2] + (c1[2] - c0[2]) * f;
    const a = (c0[3] + (c1[3] - c0[3]) * f) * BASE_OPACITY;
    // Keep faint tails visible enough to read the extent.
    const floor = 40 * BASE_OPACITY;
    if (s === 1) {
      const o = i * 4;
      px[o] = r;
      px[o + 1] = g;
      px[o + 2] = b;
      px[o + 3] = Math.min(255, Math.max(a * HATCH_MEAN, floor));
      continue;
    }
    const aPlain = Math.min(255, Math.max(a, floor));
    const aHatch = Math.min(255, Math.max(a * HATCH_BOOST, floor));
    const x = i % width;
    const y = (i - x) / width;
    for (let sy = 0; sy < s; sy++) {
      const Y = y * s + sy;
      let o = (Y * stride + x * s) * 4;
      for (let sx = 0; sx < s; sx++, o += 4) {
        const X = x * s + sx;
        px[o] = r;
        px[o + 1] = g;
        px[o + 2] = b;
        px[o + 3] = (phase0 + X + Y) % HATCH_SPACING === 0 ? aHatch : aPlain;
      }
    }
  }
}
