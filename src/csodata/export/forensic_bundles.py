"""Phase 2 forensic web bundle builders: history shards, rainfall timeline, notable events, ECDF, monitor activity."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from csodata.schema import ensure_utc
from csodata.storage import LakehouseStore

# Quantile grid (21 points) for cross-company asset duration ECDF
ECDF_PCTS = (0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 99, 100)


def _iso_or_none(dt: Any) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt.astimezone(UTC).isoformat()
    return str(dt)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if pct <= 0:
        return round(sorted_vals[0], 1)
    if pct >= 100:
        return round(sorted_vals[-1], 1)
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return round(sorted_vals[lo], 1)
    v = sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)
    return round(v, 1)


def build_duration_ecdf_latest(store: LakehouseStore) -> list[dict[str, Any]]:
    """Compute per-company asset annual duration ECDF for each company's latest return year."""
    rows = store.query_df(
        """
        WITH latest_yr AS (
            SELECT water_company_name AS company, MAX(annual_return_year) AS max_year
            FROM ea_annual_returns
            WHERE water_company_name IS NOT NULL AND total_duration_hrs IS NOT NULL
            GROUP BY water_company_name
        )
        SELECT r.water_company_name AS company, r.annual_return_year AS year, r.total_duration_hrs AS hours
        FROM ea_annual_returns r
        JOIN latest_yr l
          ON r.water_company_name = l.company
         AND r.annual_return_year = l.max_year
        WHERE r.total_duration_hrs IS NOT NULL
        ORDER BY r.water_company_name, r.total_duration_hrs
        """
    ).to_dicts()

    by_co: dict[str, tuple[int, list[float]]] = {}
    for r in rows:
        co = r["company"]
        yr = int(r["year"])
        hrs = max(0.0, float(r["hours"]))
        if co not in by_co:
            by_co[co] = (yr, [])
        by_co[co][1].append(hrs)

    out: list[dict[str, Any]] = []
    for co, (yr, vals) in sorted(by_co.items()):
        vals.sort()
        n = len(vals)
        total_h = sum(vals)
        top10_n = max(1, math.ceil(n * 0.10))
        top10_h = sum(vals[-top10_n:])
        top10_share = round((top10_h / total_h) * 100.0, 1) if total_h > 0 else 0.0
        out.append(
            {
                "company": co,
                "year": yr,
                "asset_count": n,
                "total_hours": round(total_h, 1),
                "median_hours": _percentile(vals, 50),
                "p90_hours": _percentile(vals, 90),
                "top_10_pct_share_of_hours": top10_share,
                "points": [[p, _percentile(vals, p)] for p in ECDF_PCTS],
            }
        )
    return out


def export_outfall_history_shards(
    store: LakehouseStore,
    out_dir: Path,
    offline_stats: dict[str, dict[str, Any]],
) -> dict[str, str]:
    """Write lazy-loaded per-company outfall history shards under out_dir/history/<company>.json."""
    hist_dir = out_dir / "history"
    hist_dir.mkdir(parents=True, exist_ok=True)
    now_utc = datetime.now(UTC)

    # Ledger time span
    span_rows = store.conn.sql(
        "SELECT MIN(observed_at_utc), MAX(observed_at_utc) FROM monitor_observations"
    ).limit(1).fetchall()
    span_row = span_rows[0] if span_rows else None
    ledger_start = _iso_or_none(span_row[0]) if span_row else None
    ledger_end = _iso_or_none(span_row[1]) if span_row else None

    # All live assets
    assets_df = store.query_df(
        """
        SELECT asset_uid, company, source_asset_id, ea_permit_id, lat, lon, nearest_rain_gauge_id
        FROM assets
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
          AND lat IS NOT NULL AND lon IS NOT NULL
        """
    )
    assets_by_co: dict[str, list[dict[str, Any]]] = defaultdict(list)
    uid_to_asset: dict[str, dict[str, Any]] = {}
    for a in assets_df.to_dicts():
        assets_by_co[a["company"]].append(a)
        uid_to_asset[a["asset_uid"]] = a

    # Annual returns per unique_id and permit_ref
    ea_rows = store.query_df(
        """
        SELECT unique_id, permit_ref, annual_return_year, counted_spills_12_24hr, total_duration_hrs, edm_operation_pct
        FROM ea_annual_returns
        ORDER BY annual_return_year
        """
    ).to_dicts()
    ea_by_uid: dict[str, list[list[Any]]] = defaultdict(list)
    ea_by_permit: dict[str, list[list[Any]]] = defaultdict(list)
    for r in ea_rows:
        rec = [
            int(r["annual_return_year"]),
            int(r["counted_spills_12_24hr"]) if r["counted_spills_12_24hr"] is not None else None,
            round(float(r["total_duration_hrs"]), 1) if r["total_duration_hrs"] is not None else None,
            round(float(r["edm_operation_pct"]), 1) if r["edm_operation_pct"] is not None else None,
        ]
        if r.get("unique_id"):
            ea_by_uid[str(r["unique_id"])].append(rec)
        if r.get("permit_ref"):
            ea_by_permit[str(r["permit_ref"])].append(rec)

    # Recent reconstructed/backfilled events (last 365 days)
    cutoff_365 = now_utc - timedelta(days=365)
    ev_rows = store.query_df(
        """
        SELECT asset_uid, start_utc, end_utc, duration_mins, weather_class, interrupted_by_offline
        FROM spill_events
        WHERE event_uid NOT LIKE 'legacy_beachbuoy:%'
          AND start_utc >= ?
        ORDER BY start_utc DESC
        """,
        [cutoff_365],
    ).to_dicts()
    events_by_asset: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ev in ev_rows:
        lst = events_by_asset[ev["asset_uid"]]
        if len(lst) < 200:
            lst.append(ev)

    # Daily rainfall by station_id from env_timeseries
    rain_daily_rows = store.query_df(
        """
        SELECT
            station_id,
            provider,
            STRFTIME(CAST(timestamp_utc AS TIMESTAMP), '%Y-%m-%d') AS day,
            ROUND(SUM(value), 1) AS rain_mm,
            ANY_VALUE(lat) AS lat,
            ANY_VALUE(lon) AS lon
        FROM env_timeseries
        WHERE parameter = 'rainfall_mm'
        GROUP BY station_id, provider, day
        """
    ).to_dicts()
    rain_by_station_day: dict[str, dict[str, float]] = defaultdict(dict)
    station_meta: dict[str, dict[str, Any]] = {}
    for r in rain_daily_rows:
        sid = str(r["station_id"])
        rain_by_station_day[sid][str(r["day"])] = float(r["rain_mm"] or 0.0)
        if sid not in station_meta and r.get("lat") is not None and r.get("lon") is not None:
            station_meta[sid] = {
                "id": sid,
                "lat": round(float(r["lat"]), 4),
                "lon": round(float(r["lon"]), 4),
                "provider": str(r["provider"]),
            }

    outputs: dict[str, str] = {}
    for comp, comp_assets in sorted(assets_by_co.items()):
        shard_assets: dict[str, Any] = {}
        for a in comp_assets:
            uid = a["asset_uid"]
            src_id = str(a["source_asset_id"])
            permit = str(a["ea_permit_id"]) if a.get("ea_permit_id") else None

            ea_yrs = ea_by_uid.get(src_id)
            if not ea_yrs and permit:
                # Deduplicate by year when matching by permit_ref
                seen_y: set[int] = set()
                ea_yrs = []
                for rec in ea_by_permit.get(permit, []):
                    if rec[0] not in seen_y:
                        seen_y.add(rec[0])
                        ea_yrs.append(rec)

            evs = events_by_asset.get(uid, [])
            compact_evs: list[list[Any]] = []
            daily_spill_h: dict[str, float] = defaultdict(float)
            for ev in evs:
                s_dt = ensure_utc(ev["start_utc"])
                e_dt = ensure_utc(ev.get("end_utc"))
                dur_m = round(float(ev["duration_mins"]), 1) if ev.get("duration_mins") is not None else None
                wc = ev.get("weather_class") if ev.get("weather_class") not in (None, "unknown") else None
                intr = bool(ev.get("interrupted_by_offline"))
                compact_evs.append([_iso_or_none(s_dt), _iso_or_none(e_dt), dur_m, wc, 1 if intr else 0])
                if s_dt is not None:
                    day_key = s_dt.strftime("%Y-%m-%d")
                    daily_spill_h[day_key] += (dur_m or 0.0) / 60.0

            off_info = offline_stats.get(uid)
            compact_off: list[list[Any]] = []
            if off_info:
                for p in off_info.get("offline_periods", [])[:100]:
                    compact_off.append(
                        [
                            _iso_or_none(p["start_utc"]),
                            _iso_or_none(p["end_utc"]),
                            p["duration_mins"],
                            1 if p.get("was_discharging_before") else 0,
                        ]
                    )

            # Pair nearest rain station (prefer exact gauge if in env_timeseries, else 1-deg grid cell)
            rg_id = a.get("nearest_rain_gauge_id")
            grid_key = f"grid_{int(round(float(a['lat'])))}_{int(round(float(a['lon'])))}"
            chosen_sid = (
                str(rg_id)
                if rg_id and str(rg_id) in rain_by_station_day
                else (grid_key if grid_key in rain_by_station_day else None)
            )
            rain_days = rain_by_station_day.get(chosen_sid, {}) if chosen_sid else {}
            all_days = sorted(set(daily_spill_h.keys()) | set(rain_days.keys()))[-90:]
            daily_rollup = [
                [
                    d,
                    round(daily_spill_h.get(d, 0.0), 2),
                    rain_days.get(d) if d in rain_days else None,
                ]
                for d in all_days
                if daily_spill_h.get(d, 0.0) > 0 or (d in rain_days and rain_days[d] > 0)
            ]

            entry: dict[str, Any] = {}
            if ea_yrs:
                entry["ea"] = ea_yrs
            if compact_evs:
                entry["ev"] = compact_evs
            if compact_off:
                entry["off"] = compact_off
            if daily_rollup:
                entry["dy"] = daily_rollup
            if chosen_sid and chosen_sid in station_meta:
                entry["rs"] = station_meta[chosen_sid]

            if entry:
                shard_assets[uid] = entry

        shard_payload = {
            "company": comp,
            "generated_at_utc": now_utc.isoformat(),
            "ledger_start_utc": ledger_start,
            "ledger_end_utc": ledger_end,
            "has_historical_api": comp == "thames_water",
            "assets": shard_assets,
        }
        shard_path = hist_dir / f"{comp}.json"
        shard_path.write_text(json.dumps(shard_payload, separators=(",", ":")), encoding="utf-8")
        outputs[f"history_{comp}"] = str(shard_path)

    return outputs


def build_rainfall_timeline(
    store: LakehouseStore,
    transport_timeline_path: Path | None,
) -> dict[str, Any]:
    """Build sparse hourly rainfall grid aligned with transport_timeline.json timestamps."""
    timestamps: list[str] = []
    if transport_timeline_path and transport_timeline_path.exists():
        try:
            tl = json.loads(transport_timeline_path.read_text(encoding="utf-8"))
            if isinstance(tl.get("timestamps"), list):
                timestamps = [str(t) for t in tl["timestamps"]]
        except Exception:  # noqa: BLE001
            timestamps = []

    if not timestamps:
        return {"timestamps": [], "cell_size_deg": 1.0, "cells": [], "frames": []}

    ts_to_idx: dict[str, int] = {}
    for i, ts in enumerate(timestamps):
        dt = ensure_utc(datetime.fromisoformat(ts.replace("Z", "+00:00")))
        if dt is not None:
            ts_to_idx[dt.strftime("%Y-%m-%dT%H:00Z")] = i

    t_min = ensure_utc(datetime.fromisoformat(timestamps[0].replace("Z", "+00:00")))
    t_max = ensure_utc(datetime.fromisoformat(timestamps[-1].replace("Z", "+00:00")))
    rows = store.query_df(
        """
        SELECT station_id, provider, timestamp_utc, value, lat, lon
        FROM env_timeseries
        WHERE parameter = 'rainfall_mm'
          AND value >= 0.1
          AND lat IS NOT NULL AND lon IS NOT NULL
          AND timestamp_utc >= ? AND timestamp_utc <= ?
        """,
        [t_min, t_max],
    ).to_dicts()

    cell_idx_map: dict[str, int] = {}
    cells: list[list[Any]] = []
    frames: list[list[list[Any]]] = [[] for _ in timestamps]

    for r in rows:
        dt = ensure_utc(r["timestamp_utc"])
        if dt is None:
            continue
        f_idx = ts_to_idx.get(dt.strftime("%Y-%m-%dT%H:00Z"))
        if f_idx is None:
            continue
        sid = str(r["station_id"])
        c_idx = cell_idx_map.get(sid)
        if c_idx is None:
            c_idx = len(cells)
            cell_idx_map[sid] = c_idx
            cells.append([round(float(r["lat"]), 3), round(float(r["lon"]), 3), sid, str(r["provider"])])
        frames[f_idx].append([c_idx, round(float(r["value"]), 2)])

    return {
        "timestamps": timestamps,
        "cell_size_deg": 1.0,
        "cells": cells,
        "frames": frames,
    }


def build_notable_events(
    store: LakehouseStore,
    transport_timeline_path: Path | None,
    offline_stats: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Extract deterministic top forensic incidents for one-click map/timeline presets."""
    now_utc = datetime.now(UTC)
    events: list[dict[str, Any]] = []

    # 1. Dry-day spills (longest duration)
    dry_rows = store.query_df(
        """
        SELECT e.event_uid, e.asset_uid, a.site_name, a.company, a.lat, a.lon,
               e.start_utc, e.duration_mins, e.rainfall_24h_mm
        FROM spill_events e
        JOIN assets a ON e.asset_uid = a.asset_uid
        WHERE e.event_uid NOT LIKE 'legacy_beachbuoy:%'
          AND e.weather_class = 'dry_day'
          AND a.lat IS NOT NULL AND a.lon IS NOT NULL
        ORDER BY COALESCE(e.duration_mins, 0) DESC
        LIMIT 8
        """
    ).to_dicts()
    for r in dry_rows:
        dur_h = round(float(r["duration_mins"] or 0.0) / 60.0, 1)
        rain24 = round(float(r["rainfall_24h_mm"]), 2) if r.get("rainfall_24h_mm") is not None else None
        events.append(
            {
                "id": f"dry:{r['event_uid']}",
                "category": "dry_day_spill",
                "title": f"{r['site_name'] or r['asset_uid']} ({dur_h} h dry-day)",
                "asset_uid": r["asset_uid"],
                "site_name": r["site_name"] or r["asset_uid"],
                "company": r["company"],
                "lat": round(float(r["lat"]), 5),
                "lon": round(float(r["lon"]), 5),
                "timestamp_utc": _iso_or_none(r["start_utc"]),
                "duration_h": dur_h,
                "rain_24h_mm": rain24,
                "tidal_cycles": None,
                "summary": f"Discharged for {dur_h} h with {rain24 if rain24 is not None else '<0.25'} mm rain in prior 24 h.",
            }
        )

    # 2. Offline-while-discharging interrupts
    pp_candidates = sorted(
        (
            (uid, st)
            for uid, st in offline_stats.items()
            if st["potential_pollution_hours"] > 0 or st["offline_interrupt_count"] > 0
        ),
        key=lambda x: (-x[1]["potential_pollution_hours"], -x[1]["offline_interrupt_count"]),
    )[:8]
    if pp_candidates:
        uids = [u for u, _ in pp_candidates]
        placeholders = ", ".join("?" for _ in uids)
        meta_rows = store.query_df(
            f"SELECT asset_uid, site_name, company, lat, lon FROM assets WHERE asset_uid IN ({placeholders})",
            uids,
        ).to_dicts()
        meta_by_uid = {r["asset_uid"]: r for r in meta_rows}
        for uid, st in pp_candidates:
            m = meta_by_uid.get(uid)
            if not m or m.get("lat") is None or m.get("lon") is None:
                continue
            pp_periods = [p for p in st.get("offline_periods", []) if p.get("was_discharging_before")]
            ts = _iso_or_none(pp_periods[0]["start_utc"]) if pp_periods else None
            pph = round(float(st["potential_pollution_hours"]), 1)
            events.append(
                {
                    "id": f"pp:{uid}",
                    "category": "offline_while_discharging",
                    "title": f"{m['site_name'] or uid} ({pph} h offline while spilling)",
                    "asset_uid": uid,
                    "site_name": m["site_name"] or uid,
                    "company": m["company"],
                    "lat": round(float(m["lat"]), 5),
                    "lon": round(float(m["lon"]), 5),
                    "timestamp_utc": ts,
                    "duration_h": pph,
                    "rain_24h_mm": None,
                    "tidal_cycles": None,
                    "summary": f"Monitor went offline immediately after an active discharge ({st['offline_interrupt_count']} interrupt(s), {pph} h unobserved).",
                }
            )

    # 3. Prolonged coastal discharges (>= 2 M2 tidal cycles)
    coastal_rows = store.query_df(
        """
        SELECT e.event_uid, e.asset_uid, a.site_name, a.company, a.lat, a.lon,
               e.start_utc, e.duration_mins, e.tidal_cycles_spanned
        FROM spill_events e
        JOIN assets a ON e.asset_uid = a.asset_uid
        WHERE e.event_uid NOT LIKE 'legacy_beachbuoy:%'
          AND e.tidal_cycles_spanned >= 2.0
          AND a.lat IS NOT NULL AND a.lon IS NOT NULL
        ORDER BY e.tidal_cycles_spanned DESC
        LIMIT 8
        """
    ).to_dicts()
    for r in coastal_rows:
        dur_h = round(float(r["duration_mins"] or 0.0) / 60.0, 1)
        tc = round(float(r["tidal_cycles_spanned"]), 1)
        events.append(
            {
                "id": f"tidal:{r['event_uid']}",
                "category": "prolonged_coastal",
                "title": f"{r['site_name'] or r['asset_uid']} ({tc} M2 tidal cycles)",
                "asset_uid": r["asset_uid"],
                "site_name": r["site_name"] or r["asset_uid"],
                "company": r["company"],
                "lat": round(float(r["lat"]), 5),
                "lon": round(float(r["lon"]), 5),
                "timestamp_utc": _iso_or_none(r["start_utc"]),
                "duration_h": dur_h,
                "rain_24h_mm": None,
                "tidal_cycles": tc,
                "summary": f"Coastal/estuarine discharge lasting {dur_h} h ({tc} M2 tidal cycles of 12.42 h).",
            }
        )

    # 4. Peak wet window from transport_timeline.json
    if transport_timeline_path and transport_timeline_path.exists():
        try:
            tl = json.loads(transport_timeline_path.read_text(encoding="utf-8"))
            timestamps = tl.get("timestamps") or []
            reach_frames = tl.get("reach_frames") or []
            if timestamps and reach_frames:
                best_idx = 0
                best_count = -1
                for idx, frame in enumerate(reach_frames):
                    if len(frame) > best_count:
                        best_count = len(frame)
                        best_idx = idx
                top_basin = (tl.get("top_basins") or [None])[0]
                if best_count > 0:
                    events.append(
                        {
                            "id": f"peak:{timestamps[best_idx]}",
                            "category": "peak_wet_window",
                            "title": f"Peak 72 h river load ({best_count:,} impacted reaches)",
                            "asset_uid": None,
                            "site_name": top_basin["basin_name"] if top_basin else "UK river network",
                            "company": "all",
                            "lat": float(top_basin["outlet_lat"]) if top_basin and top_basin.get("outlet_lat") else 53.5,
                            "lon": float(top_basin["outlet_lon"]) if top_basin and top_basin.get("outlet_lon") else -2.2,
                            "timestamp_utc": timestamps[best_idx],
                            "duration_h": None,
                            "rain_24h_mm": None,
                            "tidal_cycles": None,
                            "summary": f"Highest number of simultaneously impacted modelled river reaches ({best_count:,}) in the 72 h timeline.",
                        }
                    )
        except Exception:  # noqa: BLE001
            pass

    return {
        "generated_at_utc": now_utc.isoformat(),
        "events": events,
    }


def build_monitor_activity(store: LakehouseStore) -> dict[str, Any]:
    """Aggregate daily active-discharging and offline monitor counts from monitor_observations."""
    by_co_rows = store.query_df(
        """
        SELECT
            STRFTIME(CAST(o.observed_at_utc AS TIMESTAMP), '%Y-%m-%d') AS date,
            a.company,
            COUNT(DISTINCT CASE WHEN o.status_code = 1 THEN o.asset_uid END) AS discharging_assets,
            COUNT(DISTINCT CASE WHEN o.status_code = -1 THEN o.asset_uid END) AS offline_assets,
            COUNT(DISTINCT o.asset_uid) AS observed_assets
        FROM monitor_observations o
        JOIN assets a ON o.asset_uid = a.asset_uid
        WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
        GROUP BY date, a.company
        ORDER BY date, a.company
        """
    ).to_dicts()

    uk_rows = store.query_df(
        """
        SELECT
            STRFTIME(CAST(o.observed_at_utc AS TIMESTAMP), '%Y-%m-%d') AS date,
            COUNT(DISTINCT CASE WHEN o.status_code = 1 THEN o.asset_uid END) AS discharging_assets,
            COUNT(DISTINCT CASE WHEN o.status_code = -1 THEN o.asset_uid END) AS offline_assets,
            COUNT(DISTINCT o.asset_uid) AS observed_assets
        FROM monitor_observations o
        JOIN assets a ON o.asset_uid = a.asset_uid
        WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
        GROUP BY date
        ORDER BY date
        """
    ).to_dicts()

    return {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "uk_daily": uk_rows,
        "by_company_daily": by_co_rows,
    }
