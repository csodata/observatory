// How annual-return counts are worded. English and Welsh returns count spills with the
// 12/24 h method and give the share of the year each monitor worked. Scottish Water gives the
// number of events and the days with data. The two are never added together or ranked as one.

type Count = number | null | undefined;

const isNum = (v: Count): v is number => v !== null && v !== undefined;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString()} ${n === 1 ? one : many}`;

/** For a table cell: "1,234", "37 events", both, or "—" when neither was reported. */
export function countCell(spills: Count, events: Count): string {
  const parts = [
    isNum(spills) ? spills.toLocaleString() : "",
    isNum(events) ? plural(events, "event", "events") : "",
  ].filter(Boolean);
  return parts.join(" + ") || "—";
}

/** For a sentence: "1,234 counted spills (12/24 h)", "37 reported events", or both. */
export function countPhrase(spills: Count, events: Count): string {
  const parts = [
    isNum(spills) ? `${plural(spills, "counted spill", "counted spills")} (12/24 h)` : "",
    isNum(events) ? plural(events, "reported event", "reported events") : "",
  ].filter(Boolean);
  return parts.join(" and ") || "no count reported";
}

/** Share of the year the monitor worked, or Scottish Water's days with data. */
export function workingCell(pct: Count, dataDays: Count): string {
  if (isNum(pct)) return `${pct.toFixed(1)}%`;
  return isNum(dataDays) ? plural(dataDays, "day with data", "days with data") : "—";
}

/** For a sentence: "monitor working 99.5% of the year", or "365 days with data" for Scottish Water. */
export function workingPhrase(pct: Count, dataDays: Count): string {
  if (isNum(pct)) return `monitor working ${pct.toFixed(1)}% of the year`;
  return isNum(dataDays) ? workingCell(null, dataDays) : "time working not reported";
}
