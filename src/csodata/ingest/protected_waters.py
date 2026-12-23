"""Protected waters (Bathing & Shellfish Waters) ingestion, proximity retrofit, and GeoJSON export."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from csodata.export.constituency_names import ConstituencyResolver
from csodata.geo import find_nearest_station
from csodata.ingest.bathing_waters import OfficialWaters
from csodata.storage import LakehouseStore


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "unknown"


def _norm_key(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


def split_water_names(raw: object) -> list[str]:
    """Split a "A; B; C" designated-water field into distinct names."""
    if not raw:
        return []
    seen: list[str] = []
    for part in str(raw).split(";"):
        name = part.strip()
        if name and name not in seen:
            seen.append(name)
    return seen


def _infer_country(companies: set[str], lat: float) -> str:
    if companies & {"welsh_water"} and not (companies - {"welsh_water"}):
        return "Wales"
    if companies & {"scottish_water"} and not (companies - {"scottish_water"}):
        return "Scotland"
    if lat > 55.8:
        return "Scotland"
    return "England"


def retrofit_bathing_waters_by_proximity(
    store: LakehouseStore,
    official: OfficialWaters,
    max_km: float = 2.0,
) -> int:
    """Link coastal, estuary and Welsh Water assets that name no listed water to one within max_km."""
    bw_pts: list[tuple[str, float, float]] = []
    for bw in official.rows:
        name = (bw.get("name") or "").strip()
        lat = bw.get("lat")
        lon = bw.get("lon")
        if name and lat is not None and lon is not None:
            bw_pts.append((name, float(lat), float(lon)))

    if not bw_pts:
        return 0

    candidates = store.query_df(
        """
        SELECT asset_uid, lat, lon, bathing_water_name
        FROM assets
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
          AND lat IS NOT NULL AND lon IS NOT NULL
          AND (
            water_type IN ('coastal', 'estuarine')
            OR hydro_receptor_class IN ('coastal_sea', 'estuary_tidal')
            OR company = 'welsh_water'
          )
        """
    )
    if candidates.is_empty():
        return 0

    updates: list[tuple[str, str]] = []
    for row in candidates.to_dicts():
        recorded = official.split(row["bathing_water_name"])
        if not all(official.is_unlisted(name) for name in recorded):
            continue
        bw_name, _dist = find_nearest_station(
            float(row["lat"]), float(row["lon"]), bw_pts, max_km=max_km
        )
        if bw_name:
            updates.append(("; ".join([*recorded, bw_name]), row["asset_uid"]))

    if updates:
        store.conn.executemany(
            """
            UPDATE assets
            SET bathing_water_name = ?,
                water_type = 'coastal'
            WHERE asset_uid = ?
            """,
            updates,
        )
    return len(updates)


def build_protected_waters_geojson(
    store: LakehouseStore,
    official: OfficialWaters | None = None,
) -> dict[str, Any]:
    """Build a GeoJSON FeatureCollection of designated Bathing Waters and Shellfish Waters."""
    if official is None:
        official = OfficialWaters.held(store.root_dir / "cache")

    # Query all live assets with latest observation status and 2025/latest annual stats
    assets_df = store.query_df(
        """
        WITH latest_obs AS (
            SELECT
                asset_uid,
                observed_at_utc,
                status_code,
                latest_event_end_utc,
                ROW_NUMBER() OVER (PARTITION BY asset_uid ORDER BY observed_at_utc DESC) AS rn
            FROM monitor_observations
        )
        SELECT
            a.asset_uid,
            a.company,
            a.lat,
            a.lon,
            a.constituency,
            a.bathing_water_name,
            a.shellfish_water_name,
            a.ea_latest_year,
            a.ea_latest_spills,
            a.ea_latest_hours,
            a.ea_latest_events,
            o.observed_at_utc,
            o.status_code,
            o.latest_event_end_utc
        FROM assets a
        LEFT JOIN latest_obs o ON a.asset_uid = o.asset_uid AND o.rn = 1
        WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
          AND a.lat IS NOT NULL AND a.lon IS NOT NULL
          AND (a.bathing_water_name IS NOT NULL OR a.shellfish_water_name IS NOT NULL)
        """
    )

    now_utc = datetime.now(UTC)
    asset_rows = assets_df.to_dicts()
    resolver = ConstituencyResolver((r["constituency"], r["company"]) for r in asset_rows)

    # Aggregate outfall statistics keyed by (kind, normalized_name)
    agg: dict[tuple[str, str], dict[str, Any]] = {}
    for row in asset_rows:
        st = row.get("status_code")
        ev_end = row.get("latest_event_end_utc")
        obs_dt = (
            row["observed_at_utc"].astimezone(UTC)
            if isinstance(row.get("observed_at_utc"), datetime)
            else now_utc
        )
        cutoff_48h = obs_dt - timedelta(hours=48)
        state_key: str | None = None
        if st is not None:
            st_i = int(st)
            if st_i == 1:
                state_key = "discharging"
            elif st_i == -1:
                state_key = "offline"
            elif isinstance(ev_end, datetime) and ev_end.astimezone(UTC) >= cutoff_48h:
                state_key = "recent_48h"

        is_2025 = row.get("ea_latest_year") == 2025
        spills_val = row["ea_latest_spills"] if is_2025 else None
        events_val = row["ea_latest_events"] if is_2025 else None
        hours_val = float(row["ea_latest_hours"] or 0.0) if row.get("ea_latest_year") == 2025 else 0.0

        # A record can name several waters. Each is its own place, as in entity_index.json.
        for kind, disp_name in (
            *(("bathing", name) for name in official.split(row.get("bathing_water_name"))),
            *(("shellfish", name) for name in split_water_names(row.get("shellfish_water_name"))),
        ):
            # Prefer title-case or mixed-case display name over ALL CAPS
            key = (kind, _norm_key(disp_name))
            bucket = agg.get(key)
            if bucket is None:
                bucket = {
                    "name": disp_name,
                    "outfalls": 0,
                    "discharging": 0,
                    "recent_48h": 0,
                    "offline": 0,
                    "spills_2025": None,
                    "events_2025": None,
                    "hours_2025": 0.0,
                    "lats": [],
                    "lons": [],
                    "companies": set(),
                    "nation": None,
                }
                agg[key] = bucket
            elif bucket["name"].isupper() and not disp_name.isupper():
                bucket["name"] = disp_name

            bucket["outfalls"] += 1
            if state_key:
                bucket[state_key] += 1
            # 12/24 h counts and Scottish event counts are different measures: never add them.
            for count_key, count in (("spills_2025", spills_val), ("events_2025", events_val)):
                if count is not None:
                    bucket[count_key] = (bucket[count_key] or 0) + int(count)
            bucket["hours_2025"] += hours_val
            bucket["lats"].append(float(row["lat"]))
            bucket["lons"].append(float(row["lon"]))
            bucket["companies"].add(row["company"])
            if kind == "bathing" and row["constituency"]:
                bucket["nation"] = resolver.resolve(row["constituency"])[1]

    features: list[dict[str, Any]] = []
    seen_bathing_keys: set[str] = set()

    # 1. Designated bathing waters from cached API
    for bw in official.rows:
        name = (bw.get("name") or "").strip()
        lat = bw.get("lat")
        lon = bw.get("lon")
        if not name or lat is None or lon is None:
            continue
        nk = _norm_key(name)
        seen_bathing_keys.add(nk)
        b = agg.get(("bathing", nk))
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(float(lon), 5), round(float(lat), 5)],
                },
                "properties": {
                    "id": bw.get("id") or f"bw-{_slugify(name)}",
                    "kind": "bathing",
                    "name": name,
                    "classification": bw.get("classification") or "Designated",
                    "country": bw.get("country") or "England",
                    "outfalls": b["outfalls"] if b else 0,
                    "discharging": b["discharging"] if b else 0,
                    "recent_48h": b["recent_48h"] if b else 0,
                    "offline": b["offline"] if b else 0,
                    "spills_2025": b["spills_2025"] if b else None,
                    "events_2025": b["events_2025"] if b else None,
                    "hours_2025": round(b["hours_2025"], 1) if b else 0.0,
                    "source": bw.get("source") or "EA Bathing Water Quality API",
                },
            }
        )

    # 2. Remaining bathing waters & all shellfish waters from outfall centroids
    for (kind, nk), b in sorted(agg.items()):
        if kind == "bathing" and nk in seen_bathing_keys:
            continue
        lat = sum(b["lats"]) / len(b["lats"])
        lon = sum(b["lons"]) / len(b["lons"])
        display_name = b["name"].title() if b["name"].isupper() else b["name"]
        unlisted = kind == "bathing" and official.is_unlisted(display_name)
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(lon, 5), round(lat, 5)],
                },
                "properties": {
                    "id": f"{'bw' if kind == 'bathing' else 'sf'}-{_slugify(display_name)}",
                    "kind": kind,
                    "name": display_name,
                    "classification": (
                        "Shellfish water"
                        if kind == "shellfish"
                        else "Not designated" if unlisted else "Designated"
                    ),
                    "country": b["nation"] or _infer_country(b["companies"], lat),
                    "outfalls": b["outfalls"],
                    "discharging": b["discharging"],
                    "recent_48h": b["recent_48h"],
                    "offline": b["offline"],
                    "spills_2025": b["spills_2025"],
                    "events_2025": b["events_2025"],
                    "hours_2025": round(b["hours_2025"], 1),
                    "source": "EA/NRW/SEPA EDM Annual Returns (centroid)",
                },
            }
        )

    return {"type": "FeatureCollection", "features": features}
