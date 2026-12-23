"""Met Office 1 km rain radar, averaged to an hourly grid of about 5 km for the map.

Source: Met Office UK radar composite (surface rain rate, ODIM HDF5) on the AWS open
data bucket, one scan every 15 minutes, British Crown copyright, CC BY-SA 4.0.

The rain for an hour is the mean of the scans in the hour ending at that time
(:15, :30, :45 and :00), which is the rain depth in mm. A scan is an instant, so a fast
shower can pass between two of them. Cells the radar cannot see and hours without
enough scans are stored as "no data", never as dry.

Radar files are about 0.6 MB each, so only the hourly grids are cached.
"""

from __future__ import annotations

import asyncio
import io
import json
import math
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import h5py
import httpx
import numpy as np
from pyproj import Transformer

RADAR_BUCKET = "https://met-office-radar-obs-data.s3.eu-west-2.amazonaws.com"
RAIN_RADAR_FILE = "rain_radar.bin"
EARLIER_RAIN_FILE = "rain_radar_earlier.bin"  # the timeline's hours before the first file
SCANS_PER_HOUR = 4
MIN_SCANS = 3
# An hour with a late scan is fetched again until it is this old.
RETRY_WINDOW = timedelta(hours=3)
# Hours processed at once. Each holds four scans in memory.
HOURS_AT_ONCE = 3

# Map grid: degrees, so the browser can place it without a projection library.
# A cell is 5.0 km north to south, and 5.4 km (south coast) to 4.0 km (Shetland) across.
# It reaches at least 25 km past the UK coast, because the map fades the outer cells.
LON0, LAT1 = -8.7, 61.25
DLON, DLAT = 0.075, 0.045
GRID_W, GRID_H = 148, 261

# Packed values: 0 is dry, 1 to levels - 1 are log-spaced from MM_MIN to MM_MAX.
MM_MIN, MM_MAX = 0.05, 100.0
NODATA_CODE = 255
LEVEL_CHOICES = (128, 64, 32)
# Limit for a file of 73 hours, and in proportion for a longer one
MAX_MAP_BYTES = 1_000_000
MAX_MAP_HOURS = 73

_CACHE_NODATA = np.iinfo(np.uint16).max


@dataclass(frozen=True)
class RadarGeometry:
    """Placement of a radar composite on the British National Grid."""

    x0: float  # west edge, m
    y1: float  # north edge, m
    cell_m: float
    w: int
    h: int


@dataclass
class RainHour:
    mm: np.ndarray  # GRID_H x GRID_W, NaN where the radar has no data
    scans: int


def scan_key(t: datetime) -> str:
    return (
        f"radar/{t:%Y/%m/%d}/{t:%Y%m%d%H%M}_ODIM_ng_radar_rainrate_composite_1km_UK.h5"
    )


def scan_times(hour_end: datetime) -> list[datetime]:
    return [hour_end - timedelta(minutes=m) for m in (45, 30, 15, 0)]


@lru_cache(maxsize=1)
def _to_osgb() -> Transformer:
    return Transformer.from_crs(4326, 27700, always_xy=True)


def read_scan(raw: bytes) -> tuple[np.ndarray, RadarGeometry]:
    """Rain rate in mm/h (NaN where there is no data) and where the grid sits."""
    with h5py.File(io.BytesIO(raw), "r") as f:
        data = f["dataset1/data1/data"][:].astype(np.float32)
        what = f["dataset1/data1/what"].attrs
        if bytes(what["quantity"]) != b"RATE":
            raise ValueError(f"unexpected radar quantity {what['quantity']!r}")
        where = f["where"].attrs
        x, y = _to_osgb().transform(float(where["UL_lon"]), float(where["UL_lat"]))
        cell_m = float(where["xscale"])
        # The corner is given in degrees, so it lands a few metres off a whole 100 m.
        geom = RadarGeometry(round(x, -2), round(y, -2), cell_m, data.shape[1], data.shape[0])
        nodata, undetect = float(what["nodata"]), float(what["undetect"])
        rate = data * float(what["gain"]) + float(what["offset"])
        rate[data == undetect] = 0.0
        rate[data == nodata] = np.nan
        rate[rate < 0] = np.nan
    return rate, geom


@lru_cache(maxsize=2)
def _cell_index(geom: RadarGeometry) -> tuple[np.ndarray, np.ndarray]:
    """Map cell of every radar pixel centre (-1 outside), and radar pixels per map cell."""
    to_lonlat = Transformer.from_crs(27700, 4326, always_xy=True)
    xs = geom.x0 + geom.cell_m * (np.arange(geom.w) + 0.5)
    ys = geom.y1 - geom.cell_m * (np.arange(geom.h) + 0.5)
    lon, lat = to_lonlat.transform(*np.meshgrid(xs, ys))
    col = np.floor((lon - LON0) / DLON)
    row = np.floor((LAT1 - lat) / DLAT)
    inside = (col >= 0) & (col < GRID_W) & (row >= 0) & (row < GRID_H)
    cell = np.where(inside, row * GRID_W + col, -1).astype(np.int64).ravel()
    return cell, np.bincount(cell[cell >= 0], minlength=GRID_W * GRID_H)


def to_map_grid(field: np.ndarray, geom: RadarGeometry) -> np.ndarray:
    """Mean of the radar pixels in each map cell. NaN where under half of them have data."""
    cell, total = _cell_index(geom)
    flat = field.ravel()
    good = (cell >= 0) & ~np.isnan(flat)
    n = np.bincount(cell[good], minlength=total.size)
    s = np.bincount(cell[good], flat[good], minlength=total.size)
    enough = (n > 0) & (2 * n >= total)
    out = np.full(total.size, np.nan, dtype=np.float32)
    out[enough] = s[enough] / n[enough]
    return out.reshape(GRID_H, GRID_W)


def hour_from_scans(raws: list[bytes]) -> RainHour | None:
    """Rain depth for one hour, or None when too few scans can be read."""
    grids = []
    for raw in raws:
        try:
            rate, geom = read_scan(raw)
        except (OSError, KeyError, ValueError):
            continue  # truncated or unexpected file: the scan counts as missing
        grids.append(to_map_grid(rate, geom))
    if len(grids) < MIN_SCANS:
        return None
    stack = np.stack(grids)
    n = (~np.isnan(stack)).sum(axis=0)
    mm = np.where(n >= MIN_SCANS, np.nansum(stack, axis=0) / np.maximum(n, 1), np.nan)
    # Rounded as it is in the cache, so a rebuild gives the same file.
    return RainHour(np.round(mm, 2).astype(np.float32), len(grids))


def _hour_path(cache_dir: Path, hour_end: datetime) -> Path:
    return cache_dir / f"radar_{hour_end:%Y%m%dT%H}.npz"


def _save_hour(path: Path, hour: RainHour) -> None:
    packed = np.full(hour.mm.shape, _CACHE_NODATA, dtype=np.uint16)
    ok = ~np.isnan(hour.mm)
    packed[ok] = np.minimum(np.round(hour.mm[ok] * 100), _CACHE_NODATA - 1).astype(np.uint16)
    np.savez_compressed(path, mm100=packed, scans=hour.scans, grid=[LON0, LAT1, DLON, DLAT])


def _load_hour(path: Path) -> RainHour | None:
    """A cached hour, or None if it is absent, unreadable or on another grid."""
    try:
        with np.load(path) as d:
            packed, scans, grid = d["mm100"], int(d["scans"]), d["grid"]
    except (OSError, KeyError, ValueError):
        return None
    if packed.shape != (GRID_H, GRID_W) or not np.allclose(grid, [LON0, LAT1, DLON, DLAT]):
        return None
    mm = np.where(packed == _CACHE_NODATA, np.nan, packed / 100.0).astype(np.float32)
    return RainHour(mm, scans)


async def _get_scan(client: httpx.AsyncClient, t: datetime) -> bytes | None:
    for _ in range(2):
        try:
            res = await client.get(f"{RADAR_BUCKET}/{scan_key(t)}")
        except httpx.HTTPError:
            continue
        if res.status_code == 200:
            return res.content
        if res.status_code in (403, 404):
            return None  # not published
    return None


async def sync_radar_hours(
    client: httpx.AsyncClient,
    hour_ends: list[datetime],
    cache_dir: Path,
    now: datetime | None = None,
) -> tuple[dict[datetime, RainHour], int]:
    """Hourly rain for ``hour_ends``, fetching only hours that are not cached.

    Returns the hours that have data and the number of hours fetched. Cached hours older
    than a day before the window are removed.
    """
    now = now or datetime.now(UTC)
    cache_dir.mkdir(parents=True, exist_ok=True)
    out: dict[datetime, RainHour] = {}
    need: list[datetime] = []
    for h in hour_ends:
        cached = _load_hour(_hour_path(cache_dir, h))
        if cached is not None:
            out[h] = cached
        if h <= now and (
            cached is None or (cached.scans < SCANS_PER_HOUR and now - h < RETRY_WINDOW)
        ):
            need.append(h)

    gate = asyncio.Semaphore(HOURS_AT_ONCE)

    async def fetch(h: datetime) -> int:
        async with gate:
            raws = await asyncio.gather(*(_get_scan(client, t) for t in scan_times(h)))
            hour = hour_from_scans([r for r in raws if r is not None])
            if hour is None:
                return 0
            _save_hour(_hour_path(cache_dir, h), hour)
            out[h] = hour
            return 1

    fetched = sum(await asyncio.gather(*(fetch(h) for h in need)))

    if hour_ends:
        cutoff = min(hour_ends) - timedelta(hours=24)
        for old in cache_dir.glob("radar_*.npz"):
            try:
                stamp = datetime.strptime(old.stem, "radar_%Y%m%dT%H").replace(tzinfo=UTC)
            except ValueError:
                continue
            if stamp < cutoff:
                old.unlink(missing_ok=True)
    return out, fetched


def pack_mm(mm: np.ndarray, levels: int) -> np.ndarray:
    """Rain depth as one byte per cell: 0 dry, log-spaced levels, 255 no data."""
    v = np.clip(np.nan_to_num(mm), MM_MIN, MM_MAX)
    step = np.round(np.log(v / MM_MIN) / math.log(MM_MAX / MM_MIN) * (levels - 2))
    codes = np.where(np.nan_to_num(mm) < MM_MIN, 0, 1 + step)
    return np.where(np.isnan(mm), NODATA_CODE, codes).astype(np.uint8)


def unpack_mm(codes: np.ndarray, levels: int) -> np.ndarray:
    """Inverse of ``pack_mm``. The browser does the same in ``rainRadar.ts``."""
    mm = MM_MIN * (MM_MAX / MM_MIN) ** ((codes.astype(np.float64) - 1) / (levels - 2))
    return np.where(codes == NODATA_CODE, np.nan, np.where(codes == 0, 0.0, mm))


def parse_hour(iso: str) -> datetime:
    t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (t if t.tzinfo else t.replace(tzinfo=UTC)).astimezone(UTC)


def max_map_bytes(hours: int) -> int:
    return MAX_MAP_BYTES * max(hours, MAX_MAP_HOURS) // MAX_MAP_HOURS


def encode_rain_radar(timestamps: list[str], hours: dict[datetime, RainHour]) -> bytes:
    """Compressed map layer: header length, JSON header, then one byte per cell per hour.

    Uses fewer levels when a very wet spell would push the file over ``max_map_bytes``.
    """
    blank = np.full((GRID_H, GRID_W), np.nan, dtype=np.float32)
    frames = [hours.get(parse_hour(ts)) for ts in timestamps]
    raw = b""
    for levels in LEVEL_CHOICES:
        header: dict[str, Any] = {
            "version": 1,
            "timestamps": timestamps,
            # 0 means no radar for that hour.
            "scans": [f.scans if f else 0 for f in frames],
            "scans_expected": SCANS_PER_HOUR,
            "lon0": LON0,
            "lat1": LAT1,
            "dlon": DLON,
            "dlat": DLAT,
            "w": GRID_W,
            "h": GRID_H,
            "levels": levels,
            "mm_min": MM_MIN,
            "mm_max": MM_MAX,
            "nodata_code": NODATA_CODE,
            "units": "mm in the hour ending at the timestamp",
            "source": "Met Office UK radar composite, 1 km surface rain rate, averaged to about 5 km",
            "attribution": "British Crown copyright, the Met Office",
            "licence": "CC BY-SA 4.0",
        }
        head = json.dumps(header, separators=(",", ":")).encode()
        body = b"".join(pack_mm(f.mm if f else blank, levels).tobytes() for f in frames)
        raw = zlib.compress(len(head).to_bytes(4, "little") + head + body, 9)
        if len(raw) <= max_map_bytes(len(timestamps)):
            break
    return raw
