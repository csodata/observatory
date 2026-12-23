"""Load and discharges hour by hour down each river, for the time-and-distance chart.

The model files behind the live map are about 5.6 MB compressed, too much for a phone to
fetch to draw one river. This keeps, for each river with a page, the modelled load by hour
and distance from the sea, and the discharges recorded on it.

Layout of ``river_hours.json``:

- ``start_utc`` and ``hours``: the window. Hour 0 is ``start_utc``.
- ``digits``, ``first`` and ``ratio``: how load is written. Each character is a position in
  ``digits``, and stands for ``first * ratio ** position``. A space is no load to draw.
- ``rivers``: by page slug.

  - ``km``: distance from the sea of the river's lower and upper ends.
  - ``tidal``: distance from the sea of the highest tidal reach, if any.
  - ``load``: one string per stretch, from the lower end up. Character ``h`` is hour ``h``.
    Empty when nothing reached the river.
  - ``spills``: ``[monitor ID, [[start, end], ...]]`` in hours from ``start_utc``. A start
    before the window is negative. ``end`` is null while the discharge is still running.
  - ``joins``: ``[km from the sea, name]`` of the rivers that brought in the most load.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from csodata.storage import LakehouseStore

RIVER_HOURS_FILE = "river_hours.json"
RULE_VERSION = 1

# Water passes down a shorter river in a few hours, so there is nothing to see.
MIN_RIVER_KM = 5.0
ROW_KM = 0.5
MIN_ROWS, MAX_ROWS = 10, 48
MAX_JOINS = 6

DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
# The live map leaves water below this load unshaded, so the chart does too.
FIRST_LOAD = 0.03
LOAD_RATIO = 1.13
# The live map gives a river its first full colour from here.
JOIN_MIN_LOAD = 0.15
UNNAMED = "Unnamed watercourse"  # as river_transport.py writes it


def _digit(load: float) -> str:
    if load < FIRST_LOAD:
        return " "
    step = round(math.log(load / FIRST_LOAD, LOAD_RATIO))
    return DIGITS[min(step, len(DIGITS) - 1)]


def _own_reaches(
    named: set[str], monitor_reaches: Iterable[str], reaches: Mapping[str, dict[str, Any]]
) -> set[str]:
    """Reaches with the river's name that its monitors discharge to, or that flow into those.

    A different river of the same name elsewhere is left out.
    """
    keep: set[str] = set()
    seen: set[str] = set()
    for lid in monitor_reaches:
        cur: str | None = lid
        while cur in reaches and cur not in seen:
            seen.add(cur)
            if cur in named:
                keep.add(cur)
            cur = reaches[cur]["nxt"]
    # Nearest the sea first, so the reach that each one flows into is already settled.
    for lid in sorted(named - keep, key=lambda i: reaches[i]["dk"]):
        cur = reaches[lid]["nxt"]
        while cur in reaches and cur not in named:
            cur = reaches[cur]["nxt"]
        if cur in keep:
            keep.add(lid)
    return keep


def _spills_by_monitor(
    store: LakehouseStore, start: datetime, end: datetime
) -> dict[str, list[list[float | None]]]:
    rows = store.conn.execute(
        """
        -- Thames Water's own history can repeat a discharge that the polls recorded too.
        SELECT asset_uid, start_utc,
               CASE WHEN BOOL_OR(end_utc IS NULL) THEN NULL ELSE MAX(end_utc) END
        FROM spill_events
        WHERE event_uid NOT LIKE 'legacy_beachbuoy:%'
          AND start_utc <= ? AND (end_utc IS NULL OR end_utc >= ?)
        GROUP BY asset_uid, start_utc
        ORDER BY asset_uid, start_utc
        """,
        [end, start],
    ).fetchall()

    def hour(t: datetime) -> float:
        return round((t - start).total_seconds() / 3600, 2)

    out: dict[str, list[list[float | None]]] = defaultdict(list)
    for uid, began, ended in rows:
        # A discharge that ends after the last hour was still running at the edge of the chart.
        running = ended is None or ended > end
        out[uid].append([hour(began), None if running else hour(ended)])
    return out


def build_river_hours(
    store: LakehouseStore,
    rivers: Iterable[Mapping[str, Any]],
    monitors: Iterable[Mapping[str, Any]],
    network: Mapping[str, Any],
    timeline: Mapping[str, Any],
) -> dict[str, Any]:
    """Describe each river in ``rivers`` (place index entries) over the model's window.

    Left out: rivers under ``MIN_RIVER_KM``, and pages that add separate rivers together.
    """
    reaches: dict[str, dict[str, Any]] = {
        f["properties"]["lid"]: {**f["properties"], "id": f["id"]} for f in network["features"]
    }
    named: dict[str, set[str]] = defaultdict(set)
    into: dict[str, list[str]] = defaultdict(list)
    for lid, r in reaches.items():
        named[(r["n"] or "").strip().lower()].add(lid)
        if r["nxt"] in reaches:
            into[r["nxt"]].append(lid)

    def lower_km(lid: str) -> float:
        """A reach runs from ``dk`` at its top to where the next one starts."""
        nxt = reaches[lid]["nxt"]
        if nxt is None:
            return 0.0
        return reaches[nxt]["dk"] if nxt in reaches else reaches[lid]["dk"]

    stamps = timeline["timestamps"]
    start = datetime.fromisoformat(stamps[0])
    end = datetime.fromisoformat(stamps[-1])
    load: dict[int, dict[int, float]] = defaultdict(dict)
    for h, frame in enumerate(timeline["reach_frames"]):
        for hit in frame:
            if hit[2] >= FIRST_LOAD:
                load[hit[0]][h] = hit[2]

    spills = _spills_by_monitor(store, start, end)
    on_river: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for m in monitors:
        if m.get("rn"):
            on_river[m["rn"].strip().lower()].append(m)

    out: dict[str, Any] = {}
    for river in rivers:
        key = river["name"].strip().lower()
        if river.get("separate_rivers") or key not in named:
            continue
        here = on_river.get(key, [])
        own = _own_reaches(named[key], (m["lk"] for m in here if m.get("lk")), reaches)
        if not own:
            continue
        low = min(lower_km(lid) for lid in own)
        high = max(reaches[lid]["dk"] for lid in own)
        if high - low < MIN_RIVER_KM:
            continue
        entry: dict[str, Any] = {"km": [round(low, 2), round(high, 2)]}

        tidal = [reaches[lid]["dk"] for lid in own if reaches[lid]["f"] == "tidalRiver"]
        if tidal:
            entry["tidal"] = round(max(tidal), 2)

        n = min(MAX_ROWS, max(MIN_ROWS, round((high - low) / ROW_KM)))
        step = (high - low) / n
        rows = []
        for i in range(n):
            bottom, top = low + i * step, low + (i + 1) * step
            # A reach that only just touches the stretch would shift a join by one row.
            hits = [
                load[reaches[lid]["id"]]
                for lid in own
                if min(top, reaches[lid]["dk"]) - max(bottom, lower_km(lid)) > 0.1 * step
            ]
            rows.append("".join(_digit(max((x.get(h, 0.0) for x in hits), default=0.0)) for h in range(len(stamps))).rstrip())
        entry["load"] = rows if any(rows) else []

        entry["spills"] = [[m["u"], spills[m["u"]]] for m in here if m["u"] in spills]

        joins = []
        for lid in own:
            for side in into[lid]:
                name = (reaches[side]["n"] or "").strip()
                peak = max(load[reaches[side]["id"]].values(), default=0.0)
                if side not in own and name not in ("", UNNAMED) and peak >= JOIN_MIN_LOAD:
                    joins.append((peak, reaches[lid]["dk"], name))
        joins.sort(reverse=True)
        entry["joins"] = sorted([round(km, 2), name] for _, km, name in joins[:MAX_JOINS])
        out[river["slug"]] = entry

    return {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "rule_version": RULE_VERSION,
        "start_utc": start.isoformat(),
        "hours": len(stamps),
        "digits": DIGITS,
        "first": FIRST_LOAD,
        "ratio": LOAD_RATIO,
        "rivers": out,
    }
