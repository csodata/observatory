"""Thames Water historical /alerts backfill & Start/Stop event pairing."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from csodata.geo import osgb_to_wgs84
from csodata.ingest.adapters import request_json_with_retry
from csodata.schema import THAMES_HISTORY_ENDED, Asset, SpillEvent
from csodata.storage import LakehouseStore

THAMES_ALERTS_URL = "https://api.thameswater.co.uk/opendata/v2/discharge/alerts"
UK_TZ = ZoneInfo("Europe/London")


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


def pair_thames_alerts(
    alerts: list[dict[str, Any]],
    permit_to_asset_uid: dict[str, str],
) -> tuple[list[Asset], list[SpillEvent]]:
    """Pair chronological Thames Water Start/Stop alerts into canonical SpillEvents."""
    by_permit: dict[str, list[dict[str, Any]]] = {}
    for row in alerts:
        permit = str(row.get("permitNumber") or "").strip()
        if not permit:
            continue
        by_permit.setdefault(permit, []).append(row)

    new_assets: list[Asset] = []
    events: list[SpillEvent] = []

    for permit, rows in by_permit.items():
        asset_uid = permit_to_asset_uid.get(permit)
        if asset_uid is None:
            sample = rows[0]
            asset_uid = f"thames_water:{permit}"
            lat, lon = osgb_to_wgs84(sample.get("x"), sample.get("y"))
            new_assets.append(
                Asset(
                    asset_uid=asset_uid,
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
            )

        # Sort chronologically ascending
        parsed_rows: list[tuple[datetime, str]] = []
        for r in rows:
            dt = _parse_thames_dt(r.get("datetime"))
            atype = str(r.get("alertType") or "").strip()
            if dt is not None and atype in ("Start", "Stop"):
                parsed_rows.append((dt, atype))
        parsed_rows.sort(key=lambda x: x[0])

        open_start: datetime | None = None
        for dt, atype in parsed_rows:
            if atype == "Start":
                if open_start is None:
                    open_start = dt
            elif atype == "Stop" and open_start is not None:
                if dt >= open_start:
                    dur = round((dt - open_start).total_seconds() / 60.0, 2)
                    ev_uid = f"thames_hist:{asset_uid}:{open_start.strftime('%Y%m%dT%H%M%SZ')}"
                    events.append(
                        SpillEvent(
                            event_uid=ev_uid,
                            asset_uid=asset_uid,
                            start_utc=open_start,
                            end_utc=dt,
                            duration_mins=dur,
                            is_ongoing=False,
                            status_current=THAMES_HISTORY_ENDED,
                            status_history_json=json.dumps([{"source": "thames_alerts"}]),
                        )
                    )
                open_start = None

        if open_start is not None:
            ev_uid = f"thames_hist:{asset_uid}:{open_start.strftime('%Y%m%dT%H%M%SZ')}"
            events.append(
                SpillEvent(
                    event_uid=ev_uid,
                    asset_uid=asset_uid,
                    start_utc=open_start,
                    end_utc=None,
                    duration_mins=None,
                    is_ongoing=True,
                    status_current="Thames Alert Ongoing",
                    status_history_json=json.dumps([{"source": "thames_alerts"}]),
                )
            )

    return new_assets, events


async def backfill_thames_history(
    store: LakehouseStore,
    since_days: int = 14,
    max_pages: int = 80,
    page_size: int = 1000,
) -> ThamesBackfillStats:
    """Fetch bounded Thames Water historical /alerts and pair into SpillEvents."""
    cutoff_utc = datetime.now(UTC) - timedelta(days=since_days)
    alerts: list[dict[str, Any]] = []
    pages_fetched = 0

    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
    async with httpx.AsyncClient(timeout=45.0, headers=headers, follow_redirects=True) as client:
        offset = 0
        for _ in range(max_pages):
            payload = await request_json_with_retry(
                client, THAMES_ALERTS_URL, params={"limit": page_size, "offset": offset}
            )
            items = payload.get("items") or []
            if not items:
                break
            pages_fetched += 1
            alerts.extend(items)

            # Check oldest timestamp on this page
            dts = [_parse_thames_dt(it.get("datetime")) for it in items]
            valid_dts = [d for d in dts if d is not None]
            if valid_dts and min(valid_dts) < cutoff_utc:
                break
            if len(items) < page_size:
                break
            offset += len(items)

    # Map existing Thames assets by ea_permit_id
    existing_df = store.query_df(
        "SELECT asset_uid, ea_permit_id FROM assets WHERE company = 'thames_water' AND ea_permit_id IS NOT NULL"
    )
    permit_map = {
        r["ea_permit_id"]: r["asset_uid"] for r in existing_df.to_dicts()
    }

    new_assets, events = pair_thames_alerts(alerts, permit_map)
    if new_assets:
        store.upsert_assets(new_assets)
    if events:
        store.upsert_spill_events(events)

    open_cnt = sum(1 for e in events if e.is_ongoing)
    return ThamesBackfillStats(
        alerts_fetched=len(alerts),
        pages_fetched=pages_fetched,
        events_paired=len(events),
        open_events=open_cnt,
    )
