"""Geospatial helpers: OSGB36 <-> WGS84 transforms and Haversine nearest-station lookup."""

from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache
from math import asin, cos, radians, sin, sqrt

import numpy as np
from pyproj import Transformer

# UK bounding box (including Northern Isles & Scilly)
UK_LAT_MIN, UK_LAT_MAX = 49.0, 61.5
UK_LON_MIN, UK_LON_MAX = -9.5, 2.5
UK_EASTING_MIN, UK_EASTING_MAX = 0.0, 700_000.0
UK_NORTHING_MIN, UK_NORTHING_MAX = 0.0, 1_300_000.0


@lru_cache(maxsize=1)
def _osgb_to_wgs84_transformer() -> Transformer:
    return Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)


@lru_cache(maxsize=1)
def _wgs84_to_osgb_transformer() -> Transformer:
    return Transformer.from_crs("EPSG:4326", "EPSG:27700", always_xy=True)


def is_valid_uk_latlon(lat: float | None, lon: float | None) -> bool:
    """Return True if lat/lon are finite and lie within the UK bounding box."""
    if lat is None or lon is None:
        return False
    if not (np.isfinite(lat) and np.isfinite(lon)):
        return False
    return UK_LAT_MIN <= lat <= UK_LAT_MAX and UK_LON_MIN <= lon <= UK_LON_MAX


def is_valid_osgb(easting: float | None, northing: float | None) -> bool:
    """Return True if OSGB36 coordinates are finite, non-zero, and within Great Britain."""
    if easting is None or northing is None:
        return False
    if not (np.isfinite(easting) and np.isfinite(northing)):
        return False
    if easting == 0.0 and northing == 0.0:
        return False
    return UK_EASTING_MIN < easting <= UK_EASTING_MAX and UK_NORTHING_MIN < northing <= UK_NORTHING_MAX


def osgb_to_wgs84(
    easting: float | None, northing: float | None
) -> tuple[float | None, float | None]:
    """Convert OSGB36 (EPSG:27700) easting/northing in meters to WGS84 (lat, lon)."""
    if not is_valid_osgb(easting, northing):
        return None, None
    lon, lat = _osgb_to_wgs84_transformer().transform(float(easting), float(northing))
    if not is_valid_uk_latlon(lat, lon):
        return None, None
    return round(float(lat), 6), round(float(lon), 6)


def wgs84_to_osgb(
    lat: float | None, lon: float | None
) -> tuple[float | None, float | None]:
    """Convert WGS84 (lat, lon) to OSGB36 (EPSG:27700) easting/northing in meters."""
    if not is_valid_uk_latlon(lat, lon):
        return None, None
    easting, northing = _wgs84_to_osgb_transformer().transform(float(lon), float(lat))
    return round(float(easting), 1), round(float(northing), 1)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two WGS84 points."""
    r = 6371.0088
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2.0) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2.0) ** 2
    return 2.0 * r * asin(sqrt(a))


def find_nearest_station(
    lat: float,
    lon: float,
    stations: Iterable[tuple[str, float, float]],
    max_km: float = 100.0,
) -> tuple[str | None, float | None]:
    """Return (station_id, distance_km) for the nearest station within max_km."""
    station_list = list(stations)
    if not station_list or not is_valid_uk_latlon(lat, lon):
        return None, None

    s_ids = [s[0] for s in station_list]
    s_lats = np.radians(np.array([s[1] for s in station_list], dtype=float))
    s_lons = np.radians(np.array([s[2] for s in station_list], dtype=float))

    rlat = np.radians(lat)
    rlon = np.radians(lon)
    dlat = s_lats - rlat
    dlon = s_lons - rlon
    a = np.sin(dlat / 2.0) ** 2 + np.cos(rlat) * np.cos(s_lats) * np.sin(dlon / 2.0) ** 2
    dists = 6371.0088 * 2.0 * np.arcsin(np.sqrt(a))
    idx = int(np.argmin(dists))
    best_dist = float(dists[idx])
    if best_dist > max_km:
        return None, None
    return s_ids[idx], round(best_dist, 3)
