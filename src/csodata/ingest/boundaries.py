"""Protected landscape (AONB / National Landscape) & Welsh Senedd Constituency boundary joiner."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from csodata.storage import LakehouseStore

# Public OGL v3 ArcGIS FeatureServer endpoints (best-effort; also supports local GeoJSON files)
AONB_ENGLAND_URL = (
    "https://services.arcgis.com/JJzESW51TqeY9uat/arcgis/rest/services/"
    "Areas_of_Outstanding_Natural_Beauty_England/FeatureServer/0/query"
    "?where=1%3D1&outFields=NAME&f=geojson&outSR=4326&geometryPrecision=4&maxAllowableOffset=0.001"
)
# Withdrawn by ONS (returns "Invalid URL" as of Dec 2026), and these 2022
# constituencies were replaced in May 2026. Web exports now derive the 2026
# Senedd constituency from the Westminster seat: see
# csodata.export.constituency_names.SENEDD_2026_BY_WESTMINSTER_2024.
SENEDD_WALES_URL = (
    "https://services1.arcgis.com/ESMARspQHYMw9BZ9/arcgis/rest/services/"
    "Senedd_Cymru_Constituencies_December_2022_WA_BGC/FeatureServer/0/query"
    "?where=1%3D1&outFields=SENC22NM&f=geojson&outSR=4326&geometryPrecision=4&maxAllowableOffset=0.001"
)


def _point_in_ring(lon: float, lat: float, ring: list[list[float]]) -> bool:
    """Ray-casting point-in-ring test in WGS84 (lon, lat)."""
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
        ):
            inside = not inside
        j = i
    return inside


def _point_to_segment_m(
    lon: float, lat: float, x1: float, y1: float, x2: float, y2: float
) -> float:
    """Approximate planar distance in metres from (lon, lat) to segment [(x1, y1), (x2, y2)]."""
    cos_lat = math.cos(math.radians(lat))
    m_per_deg_lat = 111_320.0
    m_per_deg_lon = 111_320.0 * cos_lat

    px = 0.0
    py = 0.0
    ax = (x1 - lon) * m_per_deg_lon
    ay = (y1 - lat) * m_per_deg_lat
    bx = (x2 - lon) * m_per_deg_lon
    by = (y2 - lat) * m_per_deg_lat

    dx = bx - ax
    dy = by - ay
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-9:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len_sq))
    cx = ax + t * dx
    cy = ay + t * dy
    return math.hypot(px - cx, py - cy)


def _ring_min_distance_m(lon: float, lat: float, ring: list[list[float]]) -> float:
    best = float("inf")
    for i in range(len(ring) - 1):
        d = _point_to_segment_m(lon, lat, ring[i][0], ring[i][1], ring[i + 1][0], ring[i + 1][1])
        if d < best:
            best = d
    return best


def _extract_polygons(geom: dict[str, Any]) -> list[list[list[list[float]]]]:
    gtype = geom.get("type")
    coords = geom.get("coordinates") or []
    if gtype == "Polygon":
        return [coords]
    if gtype == "MultiPolygon":
        return list(coords)
    return []


def _bbox_of_polygons(polys: list[list[list[list[float]]]]) -> tuple[float, float, float, float]:
    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")
    for poly in polys:
        if not poly:
            continue
        for pt in poly[0]:
            if pt[0] < min_x:
                min_x = pt[0]
            if pt[0] > max_x:
                max_x = pt[0]
            if pt[1] < min_y:
                min_y = pt[1]
            if pt[1] > max_y:
                max_y = pt[1]
    return min_x, min_y, max_x, max_y


def _decimate_ring(ring: list[list[float]], max_pts: int = 350) -> list[list[float]]:
    if len(ring) <= max_pts:
        return ring
    step = max(1, len(ring) // max_pts)
    dec = ring[::step]
    if dec[-1] != ring[-1]:
        dec.append(ring[-1])
    return dec


def _prepare_boundary_index(
    geojson: dict[str, Any], name_keys: tuple[str, ...]
) -> list[tuple[str, tuple[float, float, float, float], list[list[list[list[float]]]]]]:
    indexed: list[tuple[str, tuple[float, float, float, float], list[list[list[list[float]]]]]] = []
    for feat in geojson.get("features") or []:
        props = feat.get("properties") or {}
        name: str | None = None
        for k in name_keys:
            if props.get(k):
                name = str(props[k]).strip()
                break
        if not name:
            continue
        raw_polys = _extract_polygons(feat.get("geometry") or {})
        if not raw_polys:
            continue
        polys = [[_decimate_ring(ring) for ring in poly] for poly in raw_polys]
        indexed.append((name, _bbox_of_polygons(polys), polys))
    return indexed


def match_point_to_boundaries(
    lon: float,
    lat: float,
    index: list[tuple[str, tuple[float, float, float, float], list[list[list[list[float]]]]]],
    buffer_m: float = 0.0,
) -> list[str]:
    """Return sorted list of boundary names containing (lon, lat) or within buffer_m."""
    pad_deg = (buffer_m / 111_000.0) * 1.6 if buffer_m > 0 else 0.0
    matched: list[str] = []
    for name, (min_x, min_y, max_x, max_y), polys in index:
        if lon < min_x - pad_deg or lon > max_x + pad_deg or lat < min_y - pad_deg or lat > max_y + pad_deg:
            continue
        hit = False
        for poly in polys:
            if not poly:
                continue
            outer = poly[0]
            if _point_in_ring(lon, lat, outer):
                in_hole = any(_point_in_ring(lon, lat, hole) for hole in poly[1:])
                if not in_hole:
                    hit = True
                    break
            if buffer_m > 0 and _ring_min_distance_m(lon, lat, outer) <= buffer_m:
                hit = True
                break
        if hit:
            matched.append(name)
    return sorted(set(matched))


async def _fetch_or_load_geojson(url: str, cache_path: Path, local_override: Path | None) -> dict[str, Any] | None:
    if local_override and local_override.exists():
        return json.loads(local_override.read_text(encoding="utf-8"))
    if cache_path.exists():
        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("features"):
                return data
        except Exception:  # noqa: BLE001
            pass
    try:
        headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
        async with httpx.AsyncClient(timeout=30.0, headers=headers, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, dict) and data.get("features"):
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
                return data
    except Exception:  # noqa: BLE001
        return None
    return None


@dataclass(frozen=True)
class BoundarySyncStats:
    aonb_features: int
    aonb_assets_matched: int
    senedd_features: int
    senedd_assets_matched: int


def apply_boundaries_to_store(
    store: LakehouseStore,
    aonb_geojson: dict[str, Any] | None = None,
    senedd_geojson: dict[str, Any] | None = None,
    aonb_buffer_m: float = 200.0,
) -> BoundarySyncStats:
    """Spatially join AONB (with 200 m buffer) and Senedd boundaries onto assets in DuckDB."""
    aonb_idx = (
        _prepare_boundary_index(aonb_geojson, ("NAME", "name", "AONB_NAME", "aonb_name"))
        if aonb_geojson
        else []
    )
    senedd_idx = (
        _prepare_boundary_index(senedd_geojson, ("SENC22NM", "NAME", "name", "constituency"))
        if senedd_geojson
        else []
    )

    if not aonb_idx and not senedd_idx:
        return BoundarySyncStats(0, 0, 0, 0)

    assets_df = store.query_df(
        """
        SELECT asset_uid, lat, lon
        FROM assets
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
          AND lat IS NOT NULL AND lon IS NOT NULL
        """
    )

    aonb_updates: list[tuple[str, str]] = []
    senedd_updates: list[tuple[str, str]] = []

    for row in assets_df.to_dicts():
        lat = float(row["lat"])
        lon = float(row["lon"])
        uid = row["asset_uid"]
        if aonb_idx:
            hits = match_point_to_boundaries(lon, lat, aonb_idx, buffer_m=aonb_buffer_m)
            if hits:
                aonb_updates.append((json.dumps(hits), uid))
        if senedd_idx:
            shits = match_point_to_boundaries(lon, lat, senedd_idx, buffer_m=0.0)
            if shits:
                senedd_updates.append((shits[0], uid))

    if aonb_updates:
        store.conn.executemany(
            "UPDATE assets SET aonb_names_json = ? WHERE asset_uid = ?",
            aonb_updates,
        )
    if senedd_updates:
        store.conn.executemany(
            "UPDATE assets SET senedd_constituency = ? WHERE asset_uid = ?",
            senedd_updates,
        )

    return BoundarySyncStats(
        aonb_features=len(aonb_idx),
        aonb_assets_matched=len(aonb_updates),
        senedd_features=len(senedd_idx),
        senedd_assets_matched=len(senedd_updates),
    )


async def sync_boundaries(
    store: LakehouseStore,
    cache_dir: Path = Path("data/cache"),
    aonb_geojson: Path | None = None,
    senedd_geojson: Path | None = None,
    aonb_buffer_m: float = 200.0,
) -> BoundarySyncStats:
    """Download/load AONB and Welsh Senedd GeoJSON boundaries and join onto assets."""
    aonb_data = await _fetch_or_load_geojson(
        AONB_ENGLAND_URL, cache_dir / "aonb_boundaries.geojson", aonb_geojson
    )
    senedd_data = await _fetch_or_load_geojson(
        SENEDD_WALES_URL, cache_dir / "senedd_constituencies.geojson", senedd_geojson
    )
    return apply_boundaries_to_store(
        store,
        aonb_geojson=aonb_data,
        senedd_geojson=senedd_data,
        aonb_buffer_m=aonb_buffer_m,
    )
