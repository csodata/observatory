"""Keyless UK environmental open-data connectors: EA Rainfall, NTSLF Tides, BWQ, Open-Meteo."""

from __future__ import annotations

import asyncio
import csv
import gzip
import io
import json
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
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


def _flow_station_id(measure_uri: str) -> str:
    """Station notation from an EA measure URI (.../id/measures/{station}-flow-...)."""
    tail = measure_uri.rsplit("/", 1)[-1]
    return tail.split("-flow")[0] if "-flow" in tail else tail.split("-")[0]


def flow_station_coords(
    stations: list[dict[str, Any]],
) -> dict[str, tuple[float | None, float | None]]:
    """Map station notation to (lat, lon) from an EA stations listing."""
    coords: dict[str, tuple[float | None, float | None]] = {}
    for s in stations:
        not_id = s.get("notation") or s.get("stationReference")
        if not not_id:
            continue
        lat = s.get("lat")
        lon = s.get("long")
        coords[str(not_id)] = (
            float(lat) if lat is not None else None,
            float(lon) if lon is not None else None,
        )
    return coords


async def fetch_ea_latest_river_flows(
    client: httpx.AsyncClient,
    stations: list[dict[str, Any]] | None = None,
) -> list[EnvMeasurement]:
    """Fetch latest 15-min river flow readings (m3/s) across England from EA Flood Monitoring."""
    try:
        if stations is None:
            stations = await fetch_ea_river_flow_stations(client, limit=1500)
        station_coords = flow_station_coords(stations)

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
        station_id = _flow_station_id(measure_uri)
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


# Hourly river flow history. The readings API caps one request at 10,000 rows and
# allows `since` only per measure, so whole days are fetched in pages across all
# flow measures, averaged to hourly values per station and cached one file per day.
EA_FLOW_PAGE_ROWS = 10_000
EA_FLOW_MAX_PAGES = 40
EA_FLOW_ATTEMPTS = 3
# A day is treated as final once fetched this long after it ended (EA backfills batches).
EA_FLOW_FINAL_AFTER = timedelta(hours=6)
# A day that is not yet final is fetched again when its cache is older than this.
EA_FLOW_REFRESH_AFTER = timedelta(minutes=60)


def parse_ea_flow_csv_hourly(
    text: str,
    acc: dict[str, dict[str, list[float]]] | None = None,
) -> tuple[dict[str, dict[str, list[float]]], int]:
    """Add one readings CSV page to per-measure hourly [sum, count] totals.

    Returns the accumulator, keyed by measure URI then hour (ISO, UTC), and the
    number of data rows in the page.
    """
    acc = acc if acc is not None else defaultdict(dict)
    rows = 0
    for rec in csv.DictReader(io.StringIO(text)):
        rows += 1
        measure = (rec.get("measure") or "").strip()
        dt_str = (rec.get("dateTime") or "").strip()
        raw = (rec.get("value") or "").strip()
        if not measure or not dt_str or not raw:
            continue
        # A few measures report "a|b" when two values share a timestamp: take the first.
        try:
            val = float(raw.split("|")[0])
        except ValueError:
            continue
        if val < 0.0:
            continue
        try:
            hour = _parse_iso_utc(dt_str).replace(minute=0, second=0, microsecond=0)
        except ValueError:
            continue
        cell = acc[measure].setdefault(hour.isoformat(), [0.0, 0.0])
        cell[0] += val
        cell[1] += 1.0
    return acc, rows


def hourly_flow_by_station(
    acc: dict[str, dict[str, list[float]]],
) -> dict[str, list[list[Any]]]:
    """Collapse per-measure hourly totals to one hourly mean series per station.

    Where a station has several flow measures, the one with the most hours is kept.
    """
    best: dict[str, tuple[int, str]] = {}
    for measure, hours in acc.items():
        sid = _flow_station_id(measure)
        if sid not in best or len(hours) > best[sid][0]:
            best[sid] = (len(hours), measure)
    out: dict[str, list[list[Any]]] = {}
    for sid, (_n, measure) in best.items():
        hours = acc[measure]
        out[sid] = [
            [h, round(tot / cnt, 4)] for h, (tot, cnt) in sorted(hours.items()) if cnt > 0
        ]
    return out


async def fetch_ea_flow_day_hourly(
    client: httpx.AsyncClient, day: date
) -> dict[str, list[list[Any]]]:
    """Fetch every flow reading for one UTC day and return hourly means per station."""
    acc: dict[str, dict[str, list[float]]] = defaultdict(dict)
    for page in range(EA_FLOW_MAX_PAGES):
        params = {
            "parameter": "flow",
            "date": day.isoformat(),
            "_limit": EA_FLOW_PAGE_ROWS,
            "_offset": page * EA_FLOW_PAGE_ROWS,
        }
        for attempt in range(EA_FLOW_ATTEMPTS):
            try:
                resp = await client.get(f"{EA_FLOOD_ROOT}/data/readings.csv", params=params)
                resp.raise_for_status()
                break
            except httpx.HTTPError:
                if attempt == EA_FLOW_ATTEMPTS - 1:
                    raise
                await asyncio.sleep(2.0 * (attempt + 1))
        acc, rows = parse_ea_flow_csv_hourly(resp.text, acc)
        # Pages can come back a few rows short of the limit mid-sequence, so only an
        # empty page marks the end.
        if rows == 0:
            break
    return hourly_flow_by_station(acc)


def _flow_cache_path(cache_dir: Path, day: date) -> Path:
    return cache_dir / f"flow_hourly_{day.isoformat()}.json.gz"


def _read_flow_cache(path: Path) -> dict[str, Any] | None:
    try:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _flow_cache_usable(cached: dict[str, Any], day: date, now: datetime) -> bool:
    fetched_at = _parse_iso_utc(str(cached.get("fetched_at") or "1970-01-01T00:00:00Z"))
    day_end = datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(days=1)
    if fetched_at >= day_end + EA_FLOW_FINAL_AFTER:
        return True
    return now - fetched_at < EA_FLOW_REFRESH_AFTER


async def fetch_ea_flow_history(
    client: httpx.AsyncClient,
    start_utc: datetime,
    end_utc: datetime,
    cache_dir: Path,
    station_coords: dict[str, tuple[float | None, float | None]] | None = None,
    now: datetime | None = None,
    max_concurrent_days: int = 3,
) -> list[EnvMeasurement]:
    """Hourly mean river flow (m3/s) per EA station between two times, stamped mid-hour.

    Each UTC day is cached as ``flow_hourly_YYYY-MM-DD.json.gz``. A day fetched at
    least 6 h after it ended is final and never fetched again; a more recent day is
    fetched again once its cache is an hour old. A day that fails to download is
    skipped, so the model falls back to whatever flow data it has.
    """
    now = now or datetime.now(UTC)
    cache_dir.mkdir(parents=True, exist_ok=True)
    first = start_utc.astimezone(UTC).date()
    last = end_utc.astimezone(UTC).date()
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    sem = asyncio.Semaphore(max_concurrent_days)

    async def _one(day: date) -> dict[str, list[list[Any]]]:
        path = _flow_cache_path(cache_dir, day)
        cached = _read_flow_cache(path) if path.exists() else None
        if cached is not None and _flow_cache_usable(cached, day, now):
            return cached.get("stations") or {}
        async with sem:
            try:
                stations = await fetch_ea_flow_day_hourly(client, day)
            except (httpx.HTTPError, ValueError):
                return (cached or {}).get("stations") or {}
        payload = {"day": day.isoformat(), "fetched_at": now.isoformat(), "stations": stations}
        tmp = path.with_suffix(".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as fh:
            json.dump(payload, fh, separators=(",", ":"))
        tmp.replace(path)
        return stations

    per_day = await asyncio.gather(*(_one(d) for d in days))
    coords = station_coords or {}
    out: list[EnvMeasurement] = []
    lo = start_utc.astimezone(UTC)
    hi = end_utc.astimezone(UTC)
    for stations in per_day:
        for sid, series in stations.items():
            lat, lon = coords.get(sid, (None, None))
            for hour_iso, val in series:
                # Label each hourly mean at the middle of its hour.
                ts = _parse_iso_utc(str(hour_iso)) + timedelta(minutes=30)
                if ts < lo or ts > hi:
                    continue
                out.append(
                    EnvMeasurement(
                        station_id=sid,
                        provider="ea_flow",
                        timestamp_utc=ts,
                        parameter="river_flow_m3s",
                        value=float(val),
                        unit="m3/s",
                        qa_flag="ea_hourly_mean",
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
