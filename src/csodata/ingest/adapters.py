"""Async adapters for all 11 UK Water & Sewerage Companies (WaSCs)."""

from __future__ import annotations

import asyncio
import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from csodata.geo import is_valid_uk_latlon, osgb_to_wgs84, wgs84_to_osgb
from csodata.schema import Asset, MonitorObservation, StatusCode

UK_TZ = ZoneInfo("Europe/London")

# Rows that one ArcGIS response can hold when resultType is "standard" (the layers'
# standardMaxRecordCount). Without it the limit is 1,000 or 2,000 rows.
ARCGIS_PAGE_SIZE = 16_000


@dataclass
class AdapterResult:
    company: str
    observed_at_utc: datetime
    assets: list[Asset]
    observations: list[MonitorObservation]
    raw_rows: list[dict[str, Any]]
    # How many different monitors the feed says it lists, if it can be asked.
    listed: int | None = None


def _ms_to_utc(ms: Any) -> datetime | None:
    if ms is None or ms == "":
        return None
    try:
        val = float(ms)
    except (TypeError, ValueError):
        return None
    if val <= 0:
        return None
    return datetime.fromtimestamp(val / 1000.0, tz=UTC)


def _iso_to_utc(ts: Any, assume_uk_local: bool = False) -> datetime | None:
    if ts is None or ts == "":
        return None
    s = str(ts).strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        tz = UK_TZ if assume_uk_local else UTC
        return dt.replace(tzinfo=tz).astimezone(UTC)
    return dt.astimezone(UTC)


def _ms_or_iso_to_utc(val: Any, assume_uk_local: bool = True) -> datetime | None:
    """Parse either epoch milliseconds or an ISO-8601 timestamp into UTC."""
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        return _ms_to_utc(val)
    s = str(val).strip()
    if not s:
        return None
    if s.isdigit():
        return _ms_to_utc(s)
    return _iso_to_utc(s, assume_uk_local=assume_uk_local)


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f


async def request_json_with_retry(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, Any] | None = None,
    max_retries: int = 4,
    base_delay: float = 1.0,
) -> Any:
    """GET JSON with exponential backoff on 429/5xx/transport errors."""
    last_exc: Exception | None = None
    for attempt in range(max_retries):
        try:
            resp = await client.get(url, params=params)
            if resp.status_code in (429, 500, 502, 503, 504):
                raise httpx.HTTPStatusError(
                    f"HTTP {resp.status_code}", request=resp.request, response=resp
                )
            resp.raise_for_status()
            return resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            last_exc = exc
            if attempt == max_retries - 1:
                break
            await asyncio.sleep(base_delay * (2**attempt))
    assert last_exc is not None
    raise last_exc


async def read_arcgis_layer(
    client: httpx.AsyncClient,
    company: str,
    query_url: str,
    id_field: str,
    page_size: int = ARCGIS_PAGE_SIZE,
) -> tuple[list[dict[str, Any]], int | None]:
    """Read every row of a layer, and how many different monitors the layer says it lists.

    Pages of one layer can disagree. Some companies empty and refill their layer at each update,
    which gives every row a new OBJECTID in a new order. Each page is also cached by itself for up
    to five minutes. When page 1 is from before an update and page 2 from after it, some monitors
    come twice and others not at all.

    - ``resultType=standard`` fits a whole layer into one response, which cannot disagree with itself.
    - Any further pages follow the monitor ID, which stays the same through an update. OBJECTID,
      the layer's own unique ID, does not, so it only separates rows that share a monitor ID.
    - ``_ts`` is new for each read, so that no page comes from the cache.
    """
    shared = {"where": "1=1", "f": "json", "returnGeometry": "false", "_ts": time.time_ns()}

    async def query(**params: Any) -> dict[str, Any]:
        payload = await request_json_with_retry(client, query_url, params={**shared, **params})
        if "error" in payload:
            raise RuntimeError(f"ArcGIS error for {company}: {payload['error']}")
        return payload

    rows: list[dict[str, Any]] = []
    max_pages = 50
    for _ in range(max_pages):
        payload = await query(
            outFields="*",
            orderByFields=f"{id_field},OBJECTID",
            resultType="standard",
            resultRecordCount=page_size,
            resultOffset=len(rows),
        )
        features = payload.get("features") or []
        rows.extend(f.get("attributes") or {} for f in features)
        if not features:
            break
        if not payload.get("exceededTransferLimit") and len(features) < page_size:
            break

    try:
        counted = await query(
            outFields=id_field, returnDistinctValues="true", returnCountOnly="true"
        )
        listed = int(counted["count"])
    except (httpx.HTTPError, RuntimeError, KeyError, TypeError, ValueError):
        listed = None  # The count only checks the rows, so losing it must not lose them.
    return rows, listed


class WaterCompanyAdapter(ABC):
    """Base interface for UK water company live EDM feeds."""

    company: str
    display_name: str

    @abstractmethod
    async def fetch(
        self, client: httpx.AsyncClient, snapshot_id: str, observed_at_utc: datetime
    ) -> AdapterResult:
        """Fetch current status of all monitors for this water company."""


class ArcGISStreamAdapter(WaterCompanyAdapter):
    """Shared DRY adapter for the 8 Stream Water Data ArcGIS FeatureServer WaSCs."""

    def __init__(
        self,
        company: str,
        display_name: str,
        query_url: str,
        page_size: int = ARCGIS_PAGE_SIZE,
    ) -> None:
        self.company = company
        self.display_name = display_name
        self.query_url = query_url
        self.page_size = page_size

    async def fetch(
        self, client: httpx.AsyncClient, snapshot_id: str, observed_at_utc: datetime
    ) -> AdapterResult:
        raw_rows, listed = await read_arcgis_layer(
            client, self.company, self.query_url, "Id", self.page_size
        )

        assets: list[Asset] = []
        observations: list[MonitorObservation] = []

        for raw in raw_rows:
            # Lowercase keys to handle southwest_water camelCase vs PascalCase uniformly
            row = {str(k).lower(): v for k, v in raw.items()}
            src_id = str(row.get("id") or row.get("objectid") or "").strip()
            if not src_id:
                continue
            asset_uid = f"{self.company}:{src_id}"

            lat = _to_float(row.get("latitude"))
            lon = _to_float(row.get("longitude"))
            if not is_valid_uk_latlon(lat, lon):
                lat, lon = None, None
            easting, northing = wgs84_to_osgb(lat, lon)

            raw_status = row.get("status")
            try:
                st_int = int(raw_status) if raw_status is not None else -1
            except (TypeError, ValueError):
                st_int = -1
            if st_int == 1:
                status_code = StatusCode.DISCHARGING
            elif st_int == 0:
                status_code = StatusCode.NOT_DISCHARGING
            else:
                status_code = StatusCode.OFFLINE

            receiving = row.get("receivingwatercourse")
            receiving_str = str(receiving).strip() if receiving else None

            assets.append(
                Asset(
                    asset_uid=asset_uid,
                    company=self.company,
                    source_asset_id=src_id,
                    site_name=src_id,  # Stream ArcGIS feeds omit human names
                    lat=lat,
                    lon=lon,
                    osgb_easting=easting,
                    osgb_northing=northing,
                    receiving_water=receiving_str,
                )
            )
            observations.append(
                MonitorObservation(
                    asset_uid=asset_uid,
                    observed_at_utc=observed_at_utc,
                    status_code=status_code,
                    status_start_utc=_ms_to_utc(row.get("statusstart")),
                    latest_event_start_utc=_ms_to_utc(row.get("latesteventstart")),
                    latest_event_end_utc=_ms_to_utc(row.get("latesteventend")),
                    last_updated_utc=_ms_to_utc(row.get("lastupdated")),
                    raw_status_label=str(raw_status) if raw_status is not None else None,
                    snapshot_id=snapshot_id,
                )
            )

        return AdapterResult(
            company=self.company,
            observed_at_utc=observed_at_utc,
            assets=assets,
            observations=observations,
            raw_rows=raw_rows,
            listed=listed,
        )


class ThamesWaterAdapter(WaterCompanyAdapter):
    """Adapter for Thames Water v2 Open Data discharge status API."""

    company = "thames_water"
    display_name = "Thames Water"
    STATUS_URL = "https://api.thameswater.co.uk/opendata/v2/discharge/status"

    async def fetch(
        self, client: httpx.AsyncClient, snapshot_id: str, observed_at_utc: datetime
    ) -> AdapterResult:
        raw_rows: list[dict[str, Any]] = []
        limit = 1000
        offset = 0
        for _ in range(50):
            payload = await request_json_with_retry(
                client, self.STATUS_URL, params={"limit": limit, "offset": offset}
            )
            items = payload.get("items") or []
            if not items:
                break
            raw_rows.extend(items)
            if len(items) < limit:
                break
            offset += len(items)

        assets: list[Asset] = []
        observations: list[MonitorObservation] = []
        for row in raw_rows:
            src_id = str(row.get("uniqueId") or row.get("permitNumber") or "").strip()
            if not src_id:
                continue
            asset_uid = f"{self.company}:{src_id}"
            easting = _to_float(row.get("x"))
            northing = _to_float(row.get("y"))
            lat, lon = osgb_to_wgs84(easting, northing)

            alert_status = str(row.get("alertStatus") or "").strip()
            if alert_status == "Discharging":
                status_code = StatusCode.DISCHARGING
            elif alert_status == "Not discharging":
                status_code = StatusCode.NOT_DISCHARGING
            else:
                status_code = StatusCode.OFFLINE

            assets.append(
                Asset(
                    asset_uid=asset_uid,
                    company=self.company,
                    source_asset_id=src_id,
                    ea_permit_id=row.get("permitNumber"),
                    site_name=row.get("locationName") or src_id,
                    lat=lat,
                    lon=lon,
                    osgb_easting=easting,
                    osgb_northing=northing,
                    receiving_water=row.get("receivingWaterCourse"),
                )
            )
            observations.append(
                MonitorObservation(
                    asset_uid=asset_uid,
                    observed_at_utc=observed_at_utc,
                    status_code=status_code,
                    status_start_utc=_iso_to_utc(row.get("statusChanged"), assume_uk_local=True),
                    latest_event_start_utc=_iso_to_utc(
                        row.get("mostRecentDischargeAlertStart"), assume_uk_local=True
                    ),
                    latest_event_end_utc=_iso_to_utc(
                        row.get("mostRecentDischargeAlertStop"), assume_uk_local=True
                    ),
                    raw_status_label=alert_status or None,
                    snapshot_id=snapshot_id,
                )
            )

        return AdapterResult(
            company=self.company,
            observed_at_utc=observed_at_utc,
            assets=assets,
            observations=observations,
            raw_rows=raw_rows,
        )


class WelshWaterAdapter(WaterCompanyAdapter):
    """Adapter for Dŵr Cymru / Welsh Water Spill_Prod ArcGIS FeatureServer."""

    company = "welsh_water"
    display_name = "Welsh Water (Dŵr Cymru)"
    QUERY_URL = (
        "https://services3.arcgis.com/KLNF7YxtENPLYVey/arcgis/rest/services/"
        "Spill_Prod/FeatureServer/0/query"
    )

    async def fetch(
        self, client: httpx.AsyncClient, snapshot_id: str, observed_at_utc: datetime
    ) -> AdapterResult:
        raw_rows, listed = await read_arcgis_layer(
            client, self.company, self.QUERY_URL, "DCWW_ID"
        )

        assets: list[Asset] = []
        observations: list[MonitorObservation] = []
        for row in raw_rows:
            src_id = str(
                row.get("DCWW_ID") or row.get("GlobalID") or row.get("permit_number") or ""
            ).strip()
            if not src_id:
                continue
            asset_uid = f"{self.company}:{src_id}"
            easting = _to_float(row.get("discharge_x_location"))
            northing = _to_float(row.get("discharge_y_location"))
            lat, lon = osgb_to_wgs84(easting, northing)

            status_str = str(row.get("status") or "").strip()
            if status_str == "Overflow Operating":
                status_code = StatusCode.DISCHARGING
            elif status_str in (
                "Overflow Not Operating",
                "Overflow Not Operating (Has in the last 24 hours)",
            ):
                status_code = StatusCode.NOT_DISCHARGING
            else:
                status_code = StatusCode.OFFLINE

            linked_bw = row.get("Linked_Bathing_Water")
            designations = (
                json.dumps([{"type": "bathing_water", "name": linked_bw}])
                if linked_bw
                else "[]"
            )

            assets.append(
                Asset(
                    asset_uid=asset_uid,
                    company=self.company,
                    source_asset_id=src_id,
                    ea_permit_id=row.get("permit_number"),
                    site_name=row.get("asset_name") or src_id,
                    lat=lat,
                    lon=lon,
                    osgb_easting=easting,
                    osgb_northing=northing,
                    receiving_water=row.get("Receiving_Water"),
                    water_type="coastal" if linked_bw else "unknown",
                    bathing_water_name=str(linked_bw).strip() if linked_bw else None,
                    protected_designations_json=designations,
                )
            )
            observations.append(
                MonitorObservation(
                    asset_uid=asset_uid,
                    observed_at_utc=observed_at_utc,
                    status_code=status_code,
                    latest_event_start_utc=_ms_or_iso_to_utc(
                        row.get("start_date_time_discharge"), assume_uk_local=True
                    ),
                    latest_event_end_utc=_ms_or_iso_to_utc(
                        row.get("stop_date_time_discharge"), assume_uk_local=True
                    ),
                    last_updated_utc=_ms_or_iso_to_utc(row.get("EditDate"), assume_uk_local=False),
                    raw_status_label=status_str or None,
                    snapshot_id=snapshot_id,
                )
            )

        return AdapterResult(
            company=self.company,
            observed_at_utc=observed_at_utc,
            assets=assets,
            observations=observations,
            raw_rows=raw_rows,
            listed=listed,
        )


class ScottishWaterAdapter(WaterCompanyAdapter):
    """Adapter for Scottish Water near-real-time overflow event monitoring API."""

    company = "scottish_water"
    display_name = "Scottish Water"
    URL = "https://api.scottishwater.co.uk/overflow-event-monitoring/v1/near-real-time"

    async def fetch(
        self, client: httpx.AsyncClient, snapshot_id: str, observed_at_utc: datetime
    ) -> AdapterResult:
        payload = await request_json_with_retry(client, self.URL)
        raw_rows: list[dict[str, Any]] = payload.get("results") or []

        assets: list[Asset] = []
        observations: list[MonitorObservation] = []
        for row in raw_rows:
            src_id = str(row.get("ASSET_ID") or "").strip()
            if not src_id:
                continue
            asset_uid = f"{self.company}:{src_id}"

            lat = _to_float(row.get("DISCHARGE_OVERFLOW_LOCATION_LATITUDE"))
            lon = _to_float(row.get("DISCHARGE_OVERFLOW_LOCATION_LONGITUDE"))
            easting = _to_float(row.get("DISCHARGE_OVERFLOW_LOCATION_X"))
            northing = _to_float(row.get("DISCHARGE_OVERFLOW_LOCATION_Y"))
            if not is_valid_uk_latlon(lat, lon):
                lat, lon = osgb_to_wgs84(easting, northing)
            elif easting is None or northing is None:
                easting, northing = wgs84_to_osgb(lat, lon)

            try:
                st_id = int(row.get("OVERFLOW_STATUS_ID") or 16)
            except (TypeError, ValueError):
                st_id = 16
            if st_id == 13:
                status_code = StatusCode.DISCHARGING
            elif st_id in (14, 15):
                status_code = StatusCode.NOT_DISCHARGING
            else:
                status_code = StatusCode.OFFLINE

            extra = {}
            if row.get("OVERFLOW_START_DATETIME_PREVIOUS") and row.get(
                "OVERFLOW_END_DATETIME_PREVIOUS"
            ):
                extra["previous_event_start_utc"] = row.get(
                    "OVERFLOW_START_DATETIME_PREVIOUS"
                )
                extra["previous_event_end_utc"] = row.get("OVERFLOW_END_DATETIME_PREVIOUS")
                extra["previous_discharge_id"] = row.get("OVERFLOW_DISCHARGEID_PREVIOUS")
            if row.get("OVERFLOW_DISCHARGEID"):
                extra["discharge_id"] = row.get("OVERFLOW_DISCHARGEID")

            assets.append(
                Asset(
                    asset_uid=asset_uid,
                    company=self.company,
                    source_asset_id=src_id,
                    ea_permit_id=row.get("LICENCE_NUMBER") or None,
                    site_name=row.get("ASSET_NAME") or src_id,
                    lat=lat,
                    lon=lon,
                    osgb_easting=easting,
                    osgb_northing=northing,
                    receiving_water=row.get("RECEIVING_WATER") or None,
                    local_authority=row.get("LOCAL_AUTHORITY_NAME") or None,
                    asset_type=(row.get("OVERFLOW_TYPE") or "cso").lower(),
                )
            )
            observations.append(
                MonitorObservation(
                    asset_uid=asset_uid,
                    observed_at_utc=observed_at_utc,
                    status_code=status_code,
                    latest_event_start_utc=_iso_to_utc(row.get("OVERFLOW_START_DATETIME")),
                    latest_event_end_utc=_iso_to_utc(row.get("OVERFLOW_END_DATETIME")),
                    last_updated_utc=_iso_to_utc(row.get("LAST_TRANSMITTED_DATETIME")),
                    raw_status_label=row.get("OVERFLOW_STATUS_DESCRIPTION") or str(st_id),
                    snapshot_id=snapshot_id,
                    extra_json=json.dumps(extra) if extra else "{}",
                )
            )

        return AdapterResult(
            company=self.company,
            observed_at_utc=observed_at_utc,
            assets=assets,
            observations=observations,
            raw_rows=raw_rows,
        )


ADAPTERS: dict[str, WaterCompanyAdapter] = {
    "southern_water": ArcGISStreamAdapter(
        company="southern_water",
        display_name="Southern Water",
        query_url="https://services-eu1.arcgis.com/6qJmARkS2dt2IjVA/arcgis/rest/services/SouthernWater_StormOverflowActivity_PROD_view/FeatureServer/0/query",
    ),
    "wessex_water": ArcGISStreamAdapter(
        company="wessex_water",
        display_name="Wessex Water",
        query_url="https://services.arcgis.com/3SZ6e0uCvPROr4mS/arcgis/rest/services/Wessex_Water_Storm_Overflow_Activity/FeatureServer/0/query",
    ),
    "southwest_water": ArcGISStreamAdapter(
        company="southwest_water",
        display_name="South West Water",
        query_url="https://services-eu1.arcgis.com/OMdMOtfhATJPcHe3/arcgis/rest/services/NEH_outlets_PROD/FeatureServer/0/query",
    ),
    "anglian_water": ArcGISStreamAdapter(
        company="anglian_water",
        display_name="Anglian Water",
        query_url="https://services3.arcgis.com/VCOY1atHWVcDlvlJ/arcgis/rest/services/stream_service_outfall_locations_view/FeatureServer/0/query",
    ),
    "united_utilities": ArcGISStreamAdapter(
        company="united_utilities",
        display_name="United Utilities",
        query_url="https://services5.arcgis.com/5eoLvR0f8HKb7HWP/arcgis/rest/services/United_Utilities_Storm_Overflow_Activity/FeatureServer/0/query",
    ),
    "severn_trent": ArcGISStreamAdapter(
        company="severn_trent",
        display_name="Severn Trent Water",
        query_url="https://services1.arcgis.com/NO7lTIlnxRMMG9Gw/arcgis/rest/services/Severn_Trent_Water_Storm_Overflow_Activity/FeatureServer/0/query",
    ),
    "yorkshire_water": ArcGISStreamAdapter(
        company="yorkshire_water",
        display_name="Yorkshire Water",
        query_url="https://services-eu1.arcgis.com/1WqkK5cDKUbF0CkH/arcgis/rest/services/Yorkshire_Water_Storm_Overflow_Activity/FeatureServer/0/query",
    ),
    "northumbrian_water": ArcGISStreamAdapter(
        company="northumbrian_water",
        display_name="Northumbrian Water",
        query_url="https://services-eu1.arcgis.com/MSNNjkZ51iVh8yBj/arcgis/rest/services/Northumbrian_Water_Storm_Overflow_Activity_2_view/FeatureServer/0/query",
    ),
    "thames_water": ThamesWaterAdapter(),
    "welsh_water": WelshWaterAdapter(),
    "scottish_water": ScottishWaterAdapter(),
}
