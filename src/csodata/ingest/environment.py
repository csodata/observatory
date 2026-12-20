"""Keyless UK environmental open-data connectors: EA Rainfall, NTSLF Tides, BWQ, Open-Meteo."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from csodata.ingest.adapters import request_json_with_retry
from csodata.schema import EnvMeasurement
from csodata.storage import LakehouseStore

EA_FLOOD_ROOT = "https://environment.data.gov.uk/flood-monitoring"
EA_BWQ_ROOT = "https://environment.data.gov.uk/doc/bathing-water.json"
OPEN_METEO_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"
MET_OFFICE_UK_RAINFALL_URL = (
    "https://www.metoffice.gov.uk/pub/data/weather/uk/climate/datasets/Rainfall/date/UK.txt"
)


def _parse_iso_utc(ts: str) -> datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    dt = datetime.fromisoformat(ts)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


async def fetch_ea_stations(
    client: httpx.AsyncClient,
    parameter: str | None = "rainfall",
    station_type: str | None = None,
    limit: int = 1500,
) -> list[dict[str, Any]]:
    """Fetch EA Flood Monitoring station metadata (rainfall or TideGauge)."""
    params: dict[str, Any] = {"_limit": limit}
    if parameter:
        params["parameter"] = parameter
    if station_type:
        params["type"] = station_type
    resp = await client.get(f"{EA_FLOOD_ROOT}/id/stations", params=params)
    resp.raise_for_status()
    return resp.json().get("items") or []


async def fetch_ea_station_readings(
    client: httpx.AsyncClient,
    station_notation: str,
    provider: str,
    parameter: str,
    unit: str,
    since_utc: datetime | None = None,
    limit: int = 500,
) -> list[EnvMeasurement]:
    """Fetch 15-min EA readings for a rainfall or tide-gauge station."""
    params: dict[str, Any] = {"_sorted": "", "_limit": limit}
    if since_utc is not None:
        params["since"] = since_utc.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    resp = await client.get(
        f"{EA_FLOOD_ROOT}/id/stations/{station_notation}/readings", params=params
    )
    resp.raise_for_status()
    items = resp.json().get("items") or []
    out: list[EnvMeasurement] = []
    for it in items:
        val = it.get("value")
        dt_str = it.get("dateTime")
        if val is None or not dt_str:
            continue
        if isinstance(val, list):
            val = val[0]
        out.append(
            EnvMeasurement(
                station_id=station_notation,
                provider=provider,
                timestamp_utc=_parse_iso_utc(dt_str),
                parameter=parameter,
                value=float(val),
                unit=unit,
                qa_flag="ea_telemetry",
            )
        )
    return out


async def fetch_ea_bathing_waters(
    client: httpx.AsyncClient, page_size: int = 500
) -> list[dict[str, Any]]:
    """Fetch designated English Bathing Waters and latest classifications."""
    payload = await request_json_with_retry(
        client, EA_BWQ_ROOT, params={"_pageSize": page_size}, max_retries=4, base_delay=1.5
    )
    items = (payload.get("result") or {}).get("items") or []
    out: list[dict[str, Any]] = []
    for it in items:
        sp = it.get("samplingPoint") or {}
        name_obj = it.get("name") or {}
        name = name_obj.get("_value") if isinstance(name_obj, dict) else str(name_obj)
        comp = (it.get("latestComplianceAssessment") or {}).get(
            "complianceClassification"
        ) or {}
        comp_name = (
            (comp.get("name") or {}).get("_value")
            if isinstance(comp.get("name"), dict)
            else None
        )
        out.append(
            {
                "eubwid": it.get("eubwidNotation"),
                "name": name,
                "lat": sp.get("lat"),
                "long": sp.get("long"),
                "classification": comp_name,
            }
        )
    return out


async def fetch_open_meteo_hourly(
    client: httpx.AsyncClient,
    station_id: str,
    lat: float,
    lon: float,
    start_date: str,
    end_date: str,
    archive: bool = True,
) -> list[EnvMeasurement]:
    """Fetch hourly precipitation & shallow soil moisture from Open-Meteo (free, keyless)."""
    url = OPEN_METEO_ARCHIVE if archive else OPEN_METEO_FORECAST
    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "start_date": start_date,
        "end_date": end_date,
        "hourly": "precipitation,soil_moisture_0_to_7cm",
        "timezone": "UTC",
    }
    payload = await request_json_with_retry(client, url, params=params, max_retries=5, base_delay=1.5)
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    precips = hourly.get("precipitation") or []
    moistures = hourly.get("soil_moisture_0_to_7cm") or []

    out: list[EnvMeasurement] = []
    for idx, ts in enumerate(times):
        dt = _parse_iso_utc(ts)
        if idx < len(precips) and precips[idx] is not None:
            out.append(
                EnvMeasurement(
                    station_id=station_id,
                    provider="open_meteo",
                    timestamp_utc=dt,
                    parameter="rainfall_mm",
                    value=float(precips[idx]),
                    unit="mm",
                    qa_flag="gridded_model",
                    lat=lat,
                    lon=lon,
                )
            )
        if idx < len(moistures) and moistures[idx] is not None:
            out.append(
                EnvMeasurement(
                    station_id=station_id,
                    provider="open_meteo",
                    timestamp_utc=dt,
                    parameter="soil_moisture",
                    value=float(moistures[idx]),
                    unit="m3/m3",
                    qa_flag="gridded_model",
                    lat=lat,
                    lon=lon,
                )
            )
    return out


async def enrich_company_environment(
    store: LakehouseStore,
    company: str = "southern_water",
    days: int = 2,
) -> dict[str, int]:
    """Fetch EA rainfall/tide stations and recent Open-Meteo rainfall for a company's centroid."""
    assets_df = store.query_df(
        "SELECT AVG(lat) AS mlat, AVG(lon) AS mlon FROM assets WHERE company = ? AND lat IS NOT NULL",
        [company],
    )
    row = assets_df.to_dicts()[0] if not assets_df.is_empty() else {}
    mlat = row.get("mlat") or 50.82
    mlon = row.get("mlon") or -1.08

    now = datetime.now(UTC)
    start_d = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    end_d = now.strftime("%Y-%m-%d")

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        rain_stations = await fetch_ea_stations(client, parameter="rainfall", limit=200)
        tide_stations = await fetch_ea_stations(
            client, parameter=None, station_type="TideGauge", limit=100
        )
        meteo = await fetch_open_meteo_hourly(
            client,
            station_id=f"{company}_centroid",
            lat=float(mlat),
            lon=float(mlon),
            start_date=start_d,
            end_date=end_d,
            archive=False,
        )
        store.upsert_env_timeseries(meteo)

    return {
        "ea_rain_stations_fetched": len(rain_stations),
        "ea_tide_stations_fetched": len(tide_stations),
        "open_meteo_measurements_saved": len(meteo),
    }


async def fetch_ea_river_flow_stations(
    client: httpx.AsyncClient, limit: int = 1500
) -> list[dict[str, Any]]:
    """Fetch EA Flood Monitoring stations that measure river discharge (flow in m3/s)."""
    resp = await client.get(
        f"{EA_FLOOD_ROOT}/id/stations",
        params={"parameter": "flow", "_limit": limit},
    )
    resp.raise_for_status()
    return resp.json().get("items") or []


async def fetch_ea_latest_river_flows(
    client: httpx.AsyncClient,
) -> list[EnvMeasurement]:
    """Fetch latest 15-min river flow readings (m3/s) across England from EA Flood Monitoring."""
    try:
        stations = await fetch_ea_river_flow_stations(client, limit=1500)
        station_coords: dict[str, tuple[float | None, float | None]] = {}
        for s in stations:
            not_id = s.get("notation") or s.get("stationReference")
            if not not_id:
                continue
            lat = s.get("lat")
            lon = s.get("long")
            station_coords[str(not_id)] = (
                float(lat) if lat is not None else None,
                float(lon) if lon is not None else None,
            )

        resp = await client.get(
            f"{EA_FLOOD_ROOT}/data/readings",
            params={"latest": "", "parameter": "flow", "_limit": 5000},
        )
        resp.raise_for_status()
        items = resp.json().get("items") or []
    except Exception:  # noqa: BLE001
        return []

    out: list[EnvMeasurement] = []
    for it in items:
        val = it.get("value")
        dt_str = it.get("dateTime")
        measure_uri = str(it.get("measure") or "")
        if val is None or not dt_str or not measure_uri:
            continue
        if isinstance(val, list):
            val = val[0]
        try:
            fval = float(val)
        except (TypeError, ValueError):
            continue
        if fval < 0.0:
            continue
        # Measure URI format: .../id/measures/{station_notation}-flow-...
        tail = measure_uri.rsplit("/", 1)[-1]
        station_id = tail.split("-flow")[0] if "-flow" in tail else tail.split("-")[0]
        lat, lon = station_coords.get(station_id, (None, None))
        out.append(
            EnvMeasurement(
                station_id=station_id,
                provider="ea_flow",
                timestamp_utc=_parse_iso_utc(str(dt_str)),
                parameter="river_flow_m3s",
                value=fval,
                unit="m3/s",
                qa_flag="ea_telemetry",
                lat=lat,
                lon=lon,
            )
        )
    return out


def parse_met_office_uk_rainfall_txt(
    text: str,
    from_year: int = 2020,
) -> list[dict[str, Any]]:
    """Parse Met Office HadUK-Grid UK.txt annual rainfall and compute % of 1991-2020 average."""
    annual_by_year: dict[int, float] = {}
    header_found = False
    ann_idx = -1

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split()
        if not header_found:
            lowered = [p.lower() for p in parts]
            if "year" in lowered and "ann" in lowered:
                header_found = True
                ann_idx = lowered.index("ann")
            continue
        try:
            yr = int(parts[0])
        except ValueError:
            continue
        if ann_idx < 0 or ann_idx >= len(parts):
            continue
        val_str = parts[ann_idx]
        if val_str in ("---", "NA", ""):
            continue
        try:
            annual_by_year[yr] = float(val_str)
        except ValueError:
            continue

    lta_vals = [v for y, v in annual_by_year.items() if 1991 <= y <= 2020]
    if not lta_vals:
        return []
    lta_mm = round(sum(lta_vals) / len(lta_vals), 1)

    rows: list[dict[str, Any]] = []
    for yr in sorted(annual_by_year):
        if yr < from_year:
            continue
        mm = round(annual_by_year[yr], 1)
        rows.append(
            {
                "year": yr,
                "rainfall_mm": mm,
                "lta_mm": lta_mm,
                "pct_of_lta_1991_2020": round((mm / lta_mm) * 100.0, 1) if lta_mm > 0 else None,
                "source": "Met Office HadUK-Grid (UK annual)",
            }
        )
    return rows


async def fetch_met_office_uk_rainfall(
    client: httpx.AsyncClient,
    cache_path: Path = Path("data/cache/met_office_uk_rainfall.json"),
    from_year: int = 2020,
) -> list[dict[str, Any]]:
    """Fetch Met Office UK annual rainfall (OGL v3) with local JSON cache fallback."""
    try:
        resp = await client.get(MET_OFFICE_UK_RAINFALL_URL, timeout=20.0)
        resp.raise_for_status()
        rows = parse_met_office_uk_rainfall_txt(resp.text, from_year=from_year)
        if rows:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
            return rows
    except Exception:  # noqa: BLE001
        pass

    if cache_path.exists():
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:  # noqa: BLE001
            pass
    return []
