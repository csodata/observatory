"""Thames Water historical /alerts backfill & Start/Stop event pairing.

An alert names a permit and a location, not a monitor. Where one monitor holds the permit, its
alerts are that monitor's. Where several share it, alerts are paired per location, and
``match_locations`` works out which monitor each location is.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import groupby
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from csodata.geo import osgb_to_wgs84
from csodata.ingest.adapters import ThamesWaterAdapter, request_json_with_retry
from csodata.schema import THAMES_HISTORY_ENDED, Asset, SpillEvent
from csodata.storage import LakehouseStore

THAMES_ALERTS_URL = "https://api.thameswater.co.uk/opendata/v2/discharge/alerts"
UK_TZ = ZoneInfo("Europe/London")

# A discharge's start and stop. The stop is None while it is running.
Discharge = tuple[datetime, datetime | None]


def _parse_thames_dt(ts: str | None) -> datetime | None:
    if not ts:
        return None
    dt = datetime.fromisoformat(str(ts).strip())
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UK_TZ).astimezone(UTC)
    return dt.astimezone(UTC)


@dataclass
class ThamesBackfillStats:
    alerts_fetched: int
    pages_fetched: int
    events_paired: int
    open_events: int
    # Discharges not stored, by (permit, location), because no rule gives their monitor.
    unplaced: dict[tuple[str, str], int] = field(default_factory=dict)


@dataclass
class ThamesPairing:
    new_assets: list[Asset]
    events: list[SpillEvent]
    unplaced: dict[tuple[str, str], int]


def _pair(alerts: list[dict[str, Any]]) -> list[Discharge]:
    """Pair the Start and Stop alerts of one monitor. The order of the rows does not matter."""
    timed = [
        (dt, str(a.get("alertType") or "").strip())
        for a in alerts
        if (dt := _parse_thames_dt(a.get("datetime"))) is not None
    ]
    discharges: list[Discharge] = []
    start: datetime | None = None
    for at, group in groupby(sorted(timed), key=lambda t: t[0]):
        kinds = {kind for _, kind in group}
        # A stop in the same minute as a start ends the discharge already running, if there is one.
        if start is not None and "Stop" in kinds:
            discharges.append((start, at))
            start = None
            kinds.remove("Stop")
        if start is None and "Start" in kinds:
            start = at
            if "Stop" in kinds:
                discharges.append((start, at))
                start = None
    if start is not None:
        discharges.append((start, None))
    return discharges


def match_locations(
    discharges: dict[str, list[Discharge]],
    polled: dict[str, set[Discharge]],
    named: dict[str, str],
) -> dict[str, str]:
    """Work out which monitor each location on one shared permit is.

    1. Times. Count the discharges whose start and stop are both exactly what a monitor showed
       in the polls. A location and a monitor belong together when each has more matches with
       the other than with anything else on the permit. Neighbours can discharge at the same
       times, so a match counts for little if the monitor fits another location as well.
    2. Name. A location that times do not settle (no match, or a tie) is the monitor that the
       company's status feed lists under the same permit and name, unless times gave that
       monitor to another location.
    3. Otherwise the location is left out of the result, and its discharges are not stored. A
       guess would put them on the page of a monitor that may not have discharged.
    """
    matches = {
        (location, uid): len(set(found) & times)
        for location, found in discharges.items()
        for uid, times in polled.items()
    }

    def leads(pair: tuple[str, str]) -> bool:
        rivals = [n for other, n in matches.items() if (other[0] == pair[0]) != (other[1] == pair[1])]
        return matches[pair] > max(rivals, default=0)

    placed = {location: uid for location, uid in matches if leads((location, uid))}
    taken = set(placed.values())
    for location in discharges:
        uid = named.get(location)
        if location not in placed and uid is not None and uid not in taken:
            placed[location] = uid
    return placed


def _stand_in_asset(permit: str, sample: dict[str, Any]) -> Asset:
    """A monitor for a permit that the status feed has never listed."""
    lat, lon = osgb_to_wgs84(sample.get("x"), sample.get("y"))
    return Asset(
        asset_uid=f"thames_water:{permit}",
        company="thames_water",
        source_asset_id=permit,
        ea_permit_id=permit,
        site_name=sample.get("locationName") or permit,
        lat=lat,
        lon=lon,
        osgb_easting=sample.get("x"),
        osgb_northing=sample.get("y"),
        receiving_water=sample.get("receivingWaterCourse"),
    )


def _history_event(asset_uid: str, location: str, discharge: Discharge) -> SpillEvent:
    start, stop = discharge
    return SpillEvent(
        event_uid=f"thames_hist:{asset_uid}:{start.strftime('%Y%m%dT%H%M%SZ')}",
        asset_uid=asset_uid,
        start_utc=start,
        end_utc=stop,
        duration_mins=None if stop is None else round((stop - start).total_seconds() / 60.0, 2),
        is_ongoing=stop is None,
        status_current="Thames Alert Ongoing" if stop is None else THAMES_HISTORY_ENDED,
        status_history_json=json.dumps([{"source": "thames_alerts", "location": location}]),
    )


def pair_thames_alerts(
    alerts: list[dict[str, Any]],
    monitors: dict[str, list[str]],
    polled: dict[str, set[Discharge]] | None = None,
    named: dict[tuple[str, str], str] | None = None,
) -> ThamesPairing:
    """Pair Thames Water Start/Stop alerts into SpillEvents, each under its own monitor.

    ``monitors`` lists the monitors on each permit. ``polled`` holds the discharges each monitor
    showed in the polls, and ``named`` the monitor at each (permit, location) in the status feed.
    Both are used only where a permit has several monitors.
    """
    polled, named = polled or {}, named or {}
    by_permit: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for row in alerts:
        if permit := str(row.get("permitNumber") or "").strip():
            by_permit[permit][str(row.get("locationName") or "").strip()].append(row)

    result = ThamesPairing([], [], {})
    for permit, by_location in by_permit.items():
        uids = monitors.get(permit, [])
        if not uids and len(by_location) == 1:
            [(_, [sample, *_])] = by_location.items()
            result.new_assets.append(_stand_in_asset(permit, sample))
            uids = [result.new_assets[-1].asset_uid]

        if len(uids) == 1:
            # One monitor, whatever its location has been called.
            location = next(iter(by_location))
            discharges = {location: _pair([r for rows in by_location.values() for r in rows])}
            placed = {location: uids[0]}
        else:
            discharges = {location: _pair(rows) for location, rows in by_location.items()}
            placed = match_locations(
                discharges,
                {uid: polled.get(uid, set()) for uid in uids},
                {name: uid for (p, name), uid in named.items() if p == permit and uid in uids},
            )
        for location, found in discharges.items():
            if location in placed:
                result.events.extend(_history_event(placed[location], location, d) for d in found)
            elif found:
                result.unplaced[permit, location] = len(found)
    return result


async def fetch_thames_alerts(
    client: httpx.AsyncClient, cutoff_utc: datetime, max_pages: int = 80, page_size: int = 1000
) -> tuple[list[dict[str, Any]], int]:
    """Fetch every alert back to ``cutoff_utc``, once each, and the number of pages read.

    The feed is newest first, but rows that share a minute change order between requests, so
    the last minute on a page may be incomplete. Each page therefore starts one row before that
    minute. If its first row is newer than the minute, the whole minute is on the page. If not,
    rows have moved up since the last request, and the page is read again from further back.
    """
    rows: dict[tuple[tuple[str, Any], ...], dict[str, Any]] = {}
    offset = 0
    edge: str | None = None  # the last minute of the page before, until a page holds all of it
    complete = False
    pages = 0
    while pages < max_pages:
        payload = await request_json_with_retry(
            client, THAMES_ALERTS_URL, params={"limit": page_size, "offset": offset}
        )
        items = payload.get("items") or []
        pages += 1
        minutes = [str(it.get("datetime") or "") for it in items]
        if edge is not None and offset > 0 and (not items or minutes[0] <= edge):
            offset = max(0, offset - page_size // 2)
            continue
        rows.update({tuple(sorted(it.items())): it for it in items})
        if len(items) < page_size:
            complete = True
            break
        edge = minutes[-1]
        oldest = _parse_thames_dt(edge)
        if oldest is not None and oldest < cutoff_utc:
            break
        first = minutes.index(edge)
        if first < 2:
            raise RuntimeError(f"Over {page_size - 2} Thames Water alerts share the minute {edge}")
        offset += first - 1

    alerts = list(rows.values())
    if not complete and edge is not None:
        # The last minute read may be incomplete, so leave it out.
        alerts = [a for a in alerts if str(a.get("datetime") or "") > edge]
    return alerts, pages


async def backfill_thames_history(
    store: LakehouseStore,
    since_days: int = 14,
    max_pages: int = 80,
    page_size: int = 1000,
) -> ThamesBackfillStats:
    """Fetch bounded Thames Water historical /alerts and pair into SpillEvents."""
    now = datetime.now(UTC)
    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
    async with httpx.AsyncClient(timeout=45.0, headers=headers, follow_redirects=True) as client:
        alerts, pages_fetched = await fetch_thames_alerts(
            client, now - timedelta(days=since_days), max_pages, page_size
        )
        # Only the feed has the company's names: sync-ea replaces the stored ones with the EA's.
        status = await ThamesWaterAdapter().fetch(client, "", now)

    listed = Counter((a.ea_permit_id, a.site_name) for a in status.assets)
    named = {
        (a.ea_permit_id, a.site_name.strip()): a.asset_uid
        for a in status.assets
        if a.ea_permit_id and a.site_name and listed[a.ea_permit_id, a.site_name] == 1
    }
    monitors: dict[str, list[str]] = defaultdict(list)
    for r in store.query_df(
        """
        SELECT asset_uid, ea_permit_id FROM assets
        WHERE company = 'thames_water' AND ea_permit_id IS NOT NULL ORDER BY asset_uid
        """
    ).to_dicts():
        monitors[r["ea_permit_id"]].append(r["asset_uid"])
    polled: dict[str, set[Discharge]] = defaultdict(set)
    for r in store.query_df(
        """
        SELECT DISTINCT o.asset_uid, o.latest_event_start_utc AS start, o.latest_event_end_utc AS stop
        FROM monitor_observations AS o JOIN assets AS a USING (asset_uid)
        WHERE a.company = 'thames_water'
          AND o.latest_event_start_utc IS NOT NULL AND o.latest_event_end_utc IS NOT NULL
        """
    ).to_dicts():
        polled[r["asset_uid"]].add((r["start"], r["stop"]))

    pairing = pair_thames_alerts(alerts, monitors, polled, named)
    store.upsert_assets(pairing.new_assets)
    times = [dt for a in alerts if (dt := _parse_thames_dt(a.get("datetime"))) is not None]
    if times:
        store.clear_misfiled_thames_history(min(times), [e.event_uid for e in pairing.events])
    store.upsert_spill_events(pairing.events)

    return ThamesBackfillStats(
        alerts_fetched=len(alerts),
        pages_fetched=pages_fetched,
        events_paired=len(pairing.events),
        open_events=sum(e.is_ongoing for e in pairing.events),
        unplaced=pairing.unplaced,
    )
