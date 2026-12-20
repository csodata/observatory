"""End-to-end forensic enrichment pipeline for live & backfilled SpillEvents."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from csodata.analytics.audit import (
    compute_ea_12_24_spills,
    compute_offline_and_potential_pollution,
    detect_storm_blackouts,
    reconcile_live_vs_annual,
)
from csodata.analytics.dry_day import compute_rain_attribution
from csodata.analytics.tidal import assess_tidal_persistence
from csodata.geo import find_nearest_station
from csodata.ingest.environment import (
    fetch_ea_station_readings,
    fetch_ea_stations,
    fetch_open_meteo_hourly,
)
from csodata.schema import EnvMeasurement, ensure_utc
from csodata.storage import LakehouseStore

# Fallback regional centroids when a company has no geocoded assets yet
DEFAULT_COMPANY_CENTROIDS: dict[str, tuple[float, float]] = {
    "southern_water": (50.85, -0.85),
    "thames_water": (51.50, -0.45),
    "wessex_water": (51.15, -2.35),
    "southwest_water": (50.65, -3.75),
    "anglian_water": (52.35, 0.45),
    "united_utilities": (53.65, -2.55),
    "severn_trent": (52.55, -1.65),
    "yorkshire_water": (53.85, -1.35),
    "northumbrian_water": (54.85, -1.55),
    "welsh_water": (52.05, -3.65),
    "scottish_water": (56.15, -3.85),
}


async def _fetch_national_env_telemetry(
    store: LakehouseStore, days: int
) -> tuple[dict[str, dict[datetime, float]], dict[str, dict[datetime, float]]]:
    """Fetch EA rain/tide station lists, regional Open-Meteo rainfall, and key tide series."""
    now = datetime.now(UTC)
    start_d = (now - timedelta(days=min(days + 5, 30))).strftime("%Y-%m-%d")
    end_d = now.strftime("%Y-%m-%d")
    since_tide = now - timedelta(days=min(days + 1, 14))

    # Compute actual company centroids from DuckDB
    centroids_df = store.query_df(
        """
        SELECT company, AVG(lat) AS mlat, AVG(lon) AS mlon
        FROM assets
        WHERE lat IS NOT NULL AND lon IS NOT NULL
          AND asset_uid NOT LIKE 'southern_water_legacy:%'
        GROUP BY company
        """
    )
    centroids: dict[str, tuple[float, float]] = dict(DEFAULT_COMPANY_CENTROIDS)
    for r in centroids_df.to_dicts():
        centroids[r["company"]] = (float(r["mlat"]), float(r["mlon"]))

    rain_by_company: dict[str, dict[datetime, float]] = {}
    tide_by_station: dict[str, dict[datetime, float]] = {}
    all_measurements: list[EnvMeasurement] = []

    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
    async with httpx.AsyncClient(timeout=35.0, headers=headers, follow_redirects=True) as client:
        # 1. Assign nearest EA rain & tide stations to geocoded assets
        try:
            rain_stations_raw = await fetch_ea_stations(
                client, parameter="rainfall", limit=1500
            )
            tide_stations_raw = await fetch_ea_stations(
                client, parameter=None, station_type="TideGauge", limit=150
            )
        except Exception:  # noqa: BLE001
            rain_stations_raw, tide_stations_raw = [], []

        rain_pts = [
            (s["notation"], float(s["lat"]), float(s["long"]))
            for s in rain_stations_raw
            if s.get("notation") and s.get("lat") is not None and s.get("long") is not None
        ]
        tide_pts = [
            (s["notation"], float(s["lat"]), float(s["long"]))
            for s in tide_stations_raw
            if s.get("notation") and s.get("lat") is not None and s.get("long") is not None
        ]

        if rain_pts or tide_pts:
            assets_df = store.query_df(
                """
                SELECT asset_uid, lat, lon
                FROM assets
                WHERE lat IS NOT NULL AND lon IS NOT NULL
                  AND asset_uid NOT LIKE 'southern_water_legacy:%'
                """
            )
            updates = []
            for row in assets_df.to_dicts():
                rg, _ = find_nearest_station(row["lat"], row["lon"], rain_pts, max_km=50.0)
                tg, _ = find_nearest_station(row["lat"], row["lon"], tide_pts, max_km=80.0)
                if rg or tg:
                    updates.append((rg, tg, row["asset_uid"]))
            if updates:
                store.conn.executemany(
                    "UPDATE assets SET nearest_rain_gauge_id = ?, nearest_tide_station_id = ? WHERE asset_uid = ?",
                    updates,
                )

        # 2. Fetch 1.0-degree UK spatial grid Open-Meteo hourly precipitation concurrently
        grid_df = store.query_df(
            """
            SELECT DISTINCT
                CAST(ROUND(lat) AS INTEGER) AS glat,
                CAST(ROUND(lon) AS INTEGER) AS glon
            FROM assets
            WHERE lat IS NOT NULL AND lon IS NOT NULL
              AND asset_uid NOT LIKE 'southern_water_legacy:%'
            """
        )
        grid_cells: list[tuple[str, float, float]] = [
            (f"grid_{int(r['glat'])}_{int(r['glon'])}", float(r['glat']), float(r['glon']))
            for r in grid_df.to_dicts()
        ]
        if not grid_cells:
            grid_cells = [
                (f"{c}_centroid", lat, lon) for c, (lat, lon) in centroids.items()
            ]

        sem_om = asyncio.Semaphore(4)

        async def _get_rain(key: str, lat: float, lon: float) -> tuple[str, list[EnvMeasurement]]:
            async with sem_om:
                try:
                    ms = await fetch_open_meteo_hourly(
                        client,
                        station_id=key,
                        lat=lat,
                        lon=lon,
                        start_date=start_d,
                        end_date=end_d,
                        archive=True,
                    )
                    return key, ms
                except Exception:  # noqa: BLE001
                    return key, []

        rain_results = await asyncio.gather(
            *[_get_rain(k, lat, lon) for k, lat, lon in grid_cells]
        )
        for key, ms in rain_results:
            all_measurements.extend(ms)
            series = rain_by_company.setdefault(key, {})
            for m in ms:
                if m.parameter == "rainfall_mm":
                    series[m.timestamp_utc] = m.value

        # 3. Fetch real 15-min readings for top 8 coastal tide gauges matched to assets
        top_tides_df = store.query_df(
            """
            SELECT nearest_tide_station_id AS tid, COUNT(*) AS cnt
            FROM assets
            WHERE nearest_tide_station_id IS NOT NULL
              AND (bathing_water_name IS NOT NULL OR shellfish_water_name IS NOT NULL OR water_type = 'coastal')
            GROUP BY nearest_tide_station_id
            ORDER BY cnt DESC
            LIMIT 8
            """
        )
        tide_ids = [r["tid"] for r in top_tides_df.to_dicts()]

        async def _get_tide(tid: str) -> tuple[str, list[EnvMeasurement]]:
            try:
                ms = await fetch_ea_station_readings(
                    client,
                    station_notation=tid,
                    provider="ntslf_tide",
                    parameter="tide_maod",
                    unit="mAOD",
                    since_utc=since_tide,
                    limit=1000,
                )
                return tid, ms
            except Exception:  # noqa: BLE001
                return tid, []

        tide_results = await asyncio.gather(*[_get_tide(t) for t in tide_ids])
        for tid, ms in tide_results:
            all_measurements.extend(ms)
            series = tide_by_station.setdefault(tid, {})
            for m in ms:
                series[m.timestamp_utc] = m.value

    if all_measurements:
        store.upsert_env_timeseries(all_measurements)

    return rain_by_company, tide_by_station


def _load_cached_env_series(
    store: LakehouseStore,
) -> tuple[dict[str, dict[datetime, float]], dict[str, dict[datetime, float]]]:
    """Load existing rainfall & tide series from DuckDB env_timeseries."""
    rain_by_company: dict[str, dict[datetime, float]] = {}
    tide_by_station: dict[str, dict[datetime, float]] = {}

    df = store.query_df(
        "SELECT station_id, provider, timestamp_utc, parameter, value FROM env_timeseries"
    )
    for r in df.to_dicts():
        ts = ensure_utc(r["timestamp_utc"])
        assert ts is not None
        if r["parameter"] == "rainfall_mm" and r["provider"] == "open_meteo":
            sid = str(r["station_id"]).replace("_centroid", "")
            rain_by_company.setdefault(sid, {})[ts] = float(r["value"])
        elif r["parameter"] == "tide_maod":
            tide_by_station.setdefault(str(r["station_id"]), {})[ts] = float(r["value"])

    return rain_by_company, tide_by_station


def run_forensic_analysis(
    store: LakehouseStore,
    days: int = 7,
    fetch_live_env: bool = True,
    out_json: Path | None = Path("data/exports/forensic_audit.json"),
) -> dict[str, Any]:
    """Enrich live/backfilled SpillEvents with 12/24h counts, dry-day attribution, tidal cycles, and blackouts."""
    if fetch_live_env:
        rain_by_company, tide_by_station = asyncio.run(
            _fetch_national_env_telemetry(store, days=days)
        )
    else:
        rain_by_company, tide_by_station = _load_cached_env_series(store)

    events_df = store.query_df(
        """
        SELECT
            e.event_uid,
            e.asset_uid,
            e.start_utc,
            e.end_utc,
            e.duration_mins,
            a.company,
            a.source_asset_id,
            a.lat,
            a.lon,
            a.water_type,
            a.bathing_water_name,
            a.shellfish_water_name,
            a.nearest_tide_station_id
        FROM spill_events e
        JOIN assets a ON e.asset_uid = a.asset_uid
        WHERE e.event_uid NOT LIKE 'legacy_beachbuoy:%'
        """
    )
    events = events_df.to_dicts()
    now_utc = datetime.now(UTC)

    # Group intervals per asset for EA 12/24h block counting
    intervals_by_asset: dict[str, list[tuple[datetime, datetime]]] = {}
    for ev in events:
        s = ensure_utc(ev["start_utc"])
        e = ensure_utc(ev["end_utc"]) or now_utc
        if s is not None:
            intervals_by_asset.setdefault(ev["asset_uid"], []).append((s, max(s, e)))

    ea_counts_by_asset = {
        uid: compute_ea_12_24_spills(ivs) for uid, ivs in intervals_by_asset.items()
    }

    updates: list[tuple[Any, ...]] = []
    weather_counts: Counter[str] = Counter()
    coastal_events = 0
    coastal_multi_cycle = 0

    for ev in events:
        uid = ev["asset_uid"]
        comp = ev["company"]
        s = ensure_utc(ev["start_utc"])
        e = ensure_utc(ev["end_utc"])
        assert s is not None

        ea_count = ea_counts_by_asset.get(uid)
        grid_key = (
            f"grid_{int(round(ev['lat']))}_{int(round(ev['lon']))}"
            if ev.get("lat") is not None and ev.get("lon") is not None
            else comp
        )
        rain_series = rain_by_company.get(grid_key) or rain_by_company.get(comp, {})
        if rain_series:
            min_r = min(rain_series.keys())
            max_r = max(rain_series.keys())
            if min_r <= s <= max_r + timedelta(hours=1):
                attr = compute_rain_attribution(s, rain_series)
                r24, r48, api5, wclass = (
                    attr.rain_24h_mm,
                    attr.rain_48h_mm,
                    attr.api_5,
                    attr.weather_class,
                )
            else:
                r24, r48, api5, wclass = None, None, None, "unknown"
        else:
            r24, r48, api5, wclass = None, None, None, "unknown"
        weather_counts[wclass] += 1

        is_coastal = (
            ev.get("water_type") == "coastal"
            or ev.get("bathing_water_name") is not None
            or ev.get("shellfish_water_name") is not None
        )
        t_cycles: float | None = None
        t_phase: str | None = None
        if is_coastal:
            coastal_events += 1
            t_series = tide_by_station.get(ev.get("nearest_tide_station_id") or "")
            t_res = assess_tidal_persistence(s, e or now_utc, tide_series=t_series)
            t_cycles = t_res.tidal_cycles_spanned
            t_phase = t_res.tide_phase_at_start
            if t_res.spanned_full_cycle:
                coastal_multi_cycle += 1

        updates.append(
            (ea_count, r24, r48, api5, wclass, t_cycles, t_phase, ev["event_uid"])
        )

    if updates:
        store.conn.executemany(
            """
            UPDATE spill_events
            SET ea_12_24_spill_count = ?,
                rainfall_24h_mm = ?,
                rainfall_48h_mm = ?,
                antecedent_precip_idx = ?,
                weather_class = ?,
                tidal_cycles_spanned = ?,
                tide_phase_at_start = ?
            WHERE event_uid = ?
            """,
            updates,
        )

    # Storm blackouts over recent monitor_observations
    obs_df = store.query_df(
        """
        SELECT o.asset_uid, o.observed_at_utc, o.status_code, a.company, a.lat, a.lon
        FROM monitor_observations o
        JOIN assets a ON o.asset_uid = a.asset_uid
        WHERE o.status_code = -1
        """
    )
    blackouts: list[dict[str, Any]] = []
    by_grid_obs: dict[str, list[dict[str, Any]]] = {}
    for r in obs_df.to_dicts():
        gk = (
            f"grid_{int(round(r['lat']))}_{int(round(r['lon']))}"
            if r.get("lat") is not None and r.get("lon") is not None
            else r["company"]
        )
        by_grid_obs.setdefault(gk, []).append(
            {
                "asset_uid": r["asset_uid"],
                "observed_at_utc": ensure_utc(r["observed_at_utc"]),
                "status_code": r["status_code"],
            }
        )
    for gk, g_obs in by_grid_obs.items():
        rain_series = rain_by_company.get(gk) or {}
        if not rain_series:
            # Fallback to any available series
            rain_series = next(iter(rain_by_company.values()), {})
        if g_obs and rain_series:
            blackouts.extend(detect_storm_blackouts(g_obs, rain_series, rain_threshold_mm=2.0))

    # EA Cross-Walk coverage & reconciliation summary
    ea_cov = store.conn.sql(
        """
        SELECT
            COUNT(*) AS total_live_assets,
            SUM(CASE WHEN ea_latest_year IS NOT NULL THEN 1 ELSE 0 END) AS ea_matched,
            SUM(CASE WHEN bathing_water_name IS NOT NULL OR shellfish_water_name IS NOT NULL THEN 1 ELSE 0 END) AS coastal_protected
        FROM assets
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
        """
    ).limit(1).fetchall()[0]

    # Sample reconciliation for assets with both live events & EA annual returns
    live_summary_df = store.query_df(
        """
        SELECT
            e.asset_uid,
            COUNT(*) AS raw_events,
            MAX(e.ea_12_24_spill_count) AS ea_12_24_spills,
            ROUND(SUM(COALESCE(e.duration_mins, 0.0)) / 60.0, 2) AS hours,
            a.ea_latest_spills,
            a.ea_latest_hours
        FROM spill_events e
        JOIN assets a ON e.asset_uid = a.asset_uid
        WHERE e.event_uid NOT LIKE 'legacy_beachbuoy:%'
          AND a.ea_latest_spills IS NOT NULL
        GROUP BY e.asset_uid, a.ea_latest_spills, a.ea_latest_hours
        """
    )
    live_dict = {}
    ann_dict = {}
    for r in live_summary_df.to_dicts():
        live_dict[r["asset_uid"]] = {
            "raw_events": r["raw_events"],
            "ea_12_24_spills": r["ea_12_24_spills"] or 0,
            "hours": r["hours"] or 0.0,
        }
        ann_dict[r["asset_uid"]] = {
            "spills": r["ea_latest_spills"] or 0,
            "hours": r["ea_latest_hours"] or 0.0,
        }
    reconciled = reconcile_live_vs_annual(live_dict, ann_dict)

    # Offline & potential pollution (offline-while-discharging) across all monitor_observations
    all_obs_df = store.query_df(
        """
        SELECT o.asset_uid, o.observed_at_utc, o.status_code, a.company
        FROM monitor_observations o
        JOIN assets a ON o.asset_uid = a.asset_uid
        WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
        ORDER BY o.asset_uid, o.observed_at_utc
        """
    )
    obs_records = [
        {
            "asset_uid": r["asset_uid"],
            "observed_at_utc": ensure_utc(r["observed_at_utc"]),
            "status_code": r["status_code"],
        }
        for r in all_obs_df.to_dicts()
        if r.get("observed_at_utc") is not None
    ]
    uid_to_company = {r["asset_uid"]: r["company"] for r in all_obs_df.to_dicts()}
    offline_stats = compute_offline_and_potential_pollution(obs_records)
    by_company_offline: dict[str, dict[str, Any]] = {}
    total_offline_h = 0.0
    total_pp_h = 0.0
    total_interrupts = 0
    for uid, st_info in offline_stats.items():
        oh = float(st_info["offline_hours"])
        pph = float(st_info["potential_pollution_hours"])
        ic = int(st_info["offline_interrupt_count"])
        if oh == 0.0 and pph == 0.0 and ic == 0:
            continue
        total_offline_h += oh
        total_pp_h += pph
        total_interrupts += ic
        comp = uid_to_company.get(uid, "unknown")
        cb = by_company_offline.setdefault(
            comp,
            {"offline_hours": 0.0, "potential_pollution_hours": 0.0, "offline_interrupts": 0},
        )
        cb["offline_hours"] = round(cb["offline_hours"] + oh, 2)
        cb["potential_pollution_hours"] = round(cb["potential_pollution_hours"] + pph, 2)
        cb["offline_interrupts"] += ic

    summary = {
        "generated_at_utc": now_utc.isoformat(),
        "total_live_assets": int(ea_cov[0] or 0),
        "ea_crosswalk_matched": int(ea_cov[1] or 0),
        "ea_crosswalk_pct": round((float(ea_cov[1] or 0) / max(1, int(ea_cov[0] or 1))) * 100.0, 1),
        "coastal_protected_assets": int(ea_cov[2] or 0),
        "live_events_analyzed": len(events),
        "weather_breakdown": dict(weather_counts),
        "coastal_events_analyzed": coastal_events,
        "coastal_events_spanning_full_tidal_cycle": coastal_multi_cycle,
        "storm_blackouts_detected": len(blackouts),
        "reconciled_assets_count": len(reconciled),
        "total_offline_hours": round(total_offline_h, 2),
        "total_potential_pollution_hours": round(total_pp_h, 2),
        "offline_while_discharging_events": total_interrupts,
        "by_company_offline": by_company_offline,
    }

    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    return summary
