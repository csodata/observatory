"""Hourly rainfall for the six Southern Water coastal sectors, 25 December 2020 to 2 December 2023.

The period is over, so the rainfall was fetched once and is kept in the package. The coastal
study reads that file and asks for nothing. `csodata sync-sector-rain --refresh` renews it.
"""

from __future__ import annotations

import asyncio
import gzip
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from csodata.ingest.environment import OPEN_METEO_ARCHIVE, fetch_open_meteo_hourly

COASTAL_SECTORS: dict[str, tuple[float, float]] = {
    "solent_harbours": (50.79, -1.03),
    "isle_of_wight": (50.67, -1.28),
    "west_sussex": (50.80, -0.55),
    "east_sussex": (50.81, 0.25),
    "east_kent": (51.18, 1.38),
    "north_kent": (51.37, 1.05),
}
START = datetime(2020, 12, 25, tzinfo=UTC)
END = datetime(2023, 12, 2, 23, tzinfo=UTC)
HOURS = int((END - START) / timedelta(hours=1)) + 1
RAIN_ASSET = Path(__file__).parents[1] / "export" / "assets" / "sector_rain_2020_2023.json.gz"

SectorRain = dict[str, dict[datetime, float]]


def _check(series: dict[str, list[float]]) -> None:
    """Every sector and every hour. The study reads a missing hour as no rain."""
    for sector in COASTAL_SECTORS:
        held = len(series.get(sector, []))
        if held != HOURS:
            raise ValueError(f"{sector}: {held:,} hours of rainfall, not {HOURS:,}")


async def fetch_sector_rain(client: httpx.AsyncClient, pause_s: float = 0.4) -> dict[str, list[float]]:
    """Hourly rainfall in mm for each sector, from START. Raises if any hour is missing."""
    out: dict[str, list[float]] = {}
    for sector, (lat, lon) in COASTAL_SECTORS.items():
        found = await fetch_open_meteo_hourly(
            client,
            station_id=f"era5_{sector}",
            lat=lat,
            lon=lon,
            start_date=f"{START:%Y-%m-%d}",
            end_date=f"{END:%Y-%m-%d}",
            archive=True,
        )
        by_hour = {m.timestamp_utc: m.value for m in found if m.parameter == "rainfall_mm"}
        hours = (START + timedelta(hours=h) for h in range(HOURS))
        out[sector] = [by_hour[t] for t in hours if t in by_hour]
        await asyncio.sleep(pause_s)
    _check(out)
    return out


def write_sector_rain(series: dict[str, list[float]], path: Path = RAIN_ASSET) -> None:
    """Write the file with its source and licence. The same rainfall always gives the same bytes."""
    payload = {
        "source": "Open-Meteo Historical Weather API, hourly precipitation",
        "url": OPEN_METEO_ARCHIVE,
        "licence": "CC BY 4.0",
        "credit": "Weather data by Open-Meteo.com (https://open-meteo.com/)",
        "changes": "Precipitation only, as one list per sector",
        "units": "mm per hour",
        "start_utc": START.isoformat(),
        "sectors": series,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(payload, separators=(",", ":")).encode(), mtime=0))
    tmp.replace(path)


def load_sector_rain(path: Path = RAIN_ASSET) -> SectorRain:
    """Rainfall by hour for each sector. Raises ValueError, with the reason, if it cannot be used."""
    try:
        series = json.loads(gzip.decompress(path.read_bytes()))["sectors"]
        _check(series)
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"Rainfall file {path.name} cannot be used: {type(exc).__name__}: {exc}") from exc
    return {
        sector: {START + timedelta(hours=h): float(v) for h, v in enumerate(values)}
        for sector, values in series.items()
    }
