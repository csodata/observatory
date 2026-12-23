// The live map's timeline: the last 72 hours, or those and the hours before them.
//
// The latest hours load with the map. The earlier ones (`transport_earlier.json`,
// `plume_field_earlier.bin` and `rain_radar_earlier.bin`, written by `csodata
// model-transport` and `sync-radar`) are as large again, so they load after them, and only
// when the spread estimate is on.

import { loadPlumeField, type PlumeField } from "./plumeField";
import type { EarlierTimeline, ReachFrameTuple, TransportTimeline } from "./types";

/** Hours on a timeline: 73 hourly frames span 72 hours. */
export function timelineHours(timestamps: string[]): number {
  return Math.max(0, timestamps.length - 1);
}

/** "72 h" or "8 days", for a label that says how far back a view goes. */
export function spanLabel(hours: number): string {
  return hours > 72 && hours % 24 === 0 ? `${hours / 24} days` : `${hours} h`;
}

const startDay = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/London",
  day: "numeric",
  month: "short",
});

/** Names the longer timeline by its length, or by its start while it is still filling up. */
export function longOptionLabel(earlierFrom: string, latest: string): string {
  const hours = Math.round((Date.parse(latest) - Date.parse(earlierFrom)) / 3_600_000);
  if (hours % 24 === 0) return `Last ${hours / 24} days`;
  return `Since ${startDay.format(new Date(earlierFrom))}`;
}

/** One timeline over both files. Cumulative loads run on from the first earlier hour. */
export function joinTimelines(earlier: EarlierTimeline, latest: TransportTimeline): TransportTimeline {
  const before = new Map(earlier.reach_totals);
  const carriedOn = latest.reach_frames.map((frame) =>
    frame.map((r): ReachFrameTuple => [r[0], r[1], r[2], r[3], r[4] + (before.get(r[0]) ?? 0)])
  );
  return {
    ...latest,
    timestamps: [...earlier.timestamps, ...latest.timestamps],
    reach_frames: [...earlier.reach_frames, ...carriedOn],
    outfall_frames: [...earlier.outfall_frames, ...(latest.outfall_frames ?? [])],
    outfall_recent_frames: [...earlier.outfall_recent_frames, ...(latest.outfall_recent_frames ?? [])],
  };
}

export interface EarlierHours {
  timeline: TransportTimeline;
  /** Null when this build has no plume field for these hours. */
  field: PlumeField | null;
}

/** Fetch the earlier hours, or null if they cannot be loaded or belong to another build. */
export async function loadEarlierHours(latest: TransportTimeline): Promise<EarlierHours | null> {
  const [earlier, field] = await Promise.all([
    fetch("./data/transport_earlier.json")
      .then((r) => (r.ok ? (r.json() as Promise<EarlierTimeline>) : null))
      .catch(() => null),
    loadPlumeField("./data/plume_field_earlier.bin"),
  ]);
  const last = earlier?.timestamps[earlier.timestamps.length - 1];
  // A page left open can span two builds, whose files do not join.
  if (!earlier || !last || Date.parse(latest.timestamps[0]) - Date.parse(last) !== 3_600_000) return null;
  return { timeline: joinTimelines(earlier, latest), field };
}
