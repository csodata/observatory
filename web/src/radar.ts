import { formatUkDateTime } from "./format";

export interface RadarFrame {
  timeSec: number;
  isoUtc: string;
  tileUrl: string;
}

export interface RadarState {
  enabled: boolean;
  loading: boolean;
  error: string | null;
  frames: RadarFrame[];
  frameIdx: number;
}

export class RainRadarController {
  private frames: RadarFrame[] = [];
  private loaded = false;
  private loading = false;
  private error: string | null = null;
  private frameIdx = 0;

  async ensureLoaded(): Promise<{ frames: RadarFrame[]; error: string | null }> {
    if (this.loaded && this.frames.length > 0) {
      return { frames: this.frames, error: null };
    }
    if (this.loading) {
      return { frames: this.frames, error: this.error };
    }
    this.loading = true;
    this.error = null;
    try {
      const resp = await fetch("https://api.rainviewer.com/public/weather-maps.json");
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      const host = typeof data?.host === "string" ? data.host : "https://tilecache.rainviewer.com";
      const past = Array.isArray(data?.radar?.past) ? data.radar.past : [];
      this.frames = past
        .filter((f: { time?: number; path?: string }) => typeof f.time === "number" && typeof f.path === "string")
        .slice(-13)
        .map((f: { time: number; path: string }) => ({
          timeSec: f.time,
          isoUtc: new Date(f.time * 1000).toISOString(),
          tileUrl: `${host}${f.path}/256/{z}/{x}/{y}/2/1_1.png`,
        }));
      this.loaded = this.frames.length > 0;
      this.frameIdx = Math.max(0, this.frames.length - 1);
      if (!this.loaded) {
        this.error = "No radar frames returned by RainViewer.";
      }
    } catch {
      this.error = "Live precipitation radar unavailable (offline or blocked).";
    } finally {
      this.loading = false;
    }
    return { frames: this.frames, error: this.error };
  }

  getFrames(): RadarFrame[] {
    return this.frames;
  }

  getFrameIdx(): number {
    return this.frameIdx;
  }

  setFrameIdx(idx: number): RadarFrame | null {
    if (!this.frames.length) return null;
    this.frameIdx = Math.max(0, Math.min(this.frames.length - 1, idx));
    return this.frames[this.frameIdx];
  }

  getCurrentFrame(): RadarFrame | null {
    return this.frames[this.frameIdx] ?? null;
  }

  formatCurrentTime(): string {
    const f = this.getCurrentFrame();
    return f ? formatUkDateTime(f.isoUtc) : "—";
  }
}
